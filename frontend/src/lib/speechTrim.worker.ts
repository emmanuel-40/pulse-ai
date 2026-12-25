/*
 * Voice-activity trimming runs here so the tab stays responsive: Silero VAD
 * blocks the thread it runs on for a couple of seconds per minute of audio,
 * which would freeze the "Transcribing…" spinner if it ran on the main thread.
 *
 * The main thread decodes the recording (OfflineAudioContext does not exist
 * in workers), hands the samples over, and this worker does the rest.
 */
import { NonRealTimeVAD } from "@ricky0123/vad-web";
import modelUrl from "@ricky0123/vad-web/dist/silero_vad_legacy.onnx?url";
import ortLoaderUrl from "onnxruntime-web/ort-wasm-simd-threaded.mjs?url";
import ortWasmUrl from "onnxruntime-web/ort-wasm-simd-threaded.wasm?url";
import { Mp3Encoder } from "@breezystack/lamejs";

export type WorkerRequest = { type: "trim"; id: number; samples: Float32Array; sampleRate: number };
export type WorkerResponse =
  | { type: "ready" }
  | { type: "trimmed"; id: number; mp3: ArrayBuffer; removedRatio: number }
  | { type: "skip"; id: number; reason: string }
  | { type: "failed"; id?: number; reason: string };

/** Silero always analyses at 16kHz, whatever the recording's own rate is. */
const TARGET_SAMPLE_RATE = 16000;
const MP3_KBPS = 48;
const MP3_BLOCK_SIZE = 1152;

const scope = self as unknown as {
  postMessage(message: WorkerResponse, transfer?: Transferable[]): void;
  onmessage: ((event: MessageEvent<WorkerRequest>) => void) | null;
};

/*
 * Start loading the model as soon as the worker is created (it is created
 * when the note form switches to voice mode, i.e. well before recording ends).
 */
const vadReady: Promise<NonRealTimeVAD> = NonRealTimeVAD.new({
  modelURL: modelUrl,
  /*
   * Silero's recommended thresholds: 0.5 keeps beats and music out, while
   * 1.4s of redemption plus 800ms of pre-speech padding keeps the first and
   * last syllable of every real sentence.
   */
  positiveSpeechThreshold: 0.5,
  negativeSpeechThreshold: 0.35,
  redemptionMs: 1400,
  preSpeechPadMs: 800,
  minSpeechMs: 400,
  ortConfig: (ort) => {
    /*
     * The runtime cannot locate its own .mjs/.wasm files on its own, so point
     * it at the copies Vite emitted. Single threaded: the VAD model is ~300k
     * parameters and this needs no cross-origin isolation.
     */
    ort.env.wasm.wasmPaths = { mjs: ortLoaderUrl, wasm: ortWasmUrl };
    ort.env.wasm.numThreads = 1;
  },
})
  .then((vad) => {
    scope.postMessage({ type: "ready" });
    return vad;
  })
  .catch((err) => {
    scope.postMessage({ type: "failed", reason: err instanceof Error ? err.message : "vad-init-failed" });
    throw err;
  });

function encodeMp3(samples: Float32Array): ArrayBuffer {
  const encoder = new Mp3Encoder(1, TARGET_SAMPLE_RATE, MP3_KBPS);

  const pcm = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const value = Math.max(-1, Math.min(1, samples[i]));
    pcm[i] = value < 0 ? value * 0x8000 : value * 0x7fff;
  }

  const blocks: Uint8Array[] = [];
  let totalBytes = 0;
  for (let i = 0; i < pcm.length; i += MP3_BLOCK_SIZE) {
    const encoded = encoder.encodeBuffer(pcm.subarray(i, i + MP3_BLOCK_SIZE));
    if (encoded.length > 0) {
      blocks.push(encoded);
      totalBytes += encoded.length;
    }
  }
  const tail = encoder.flush();
  if (tail.length > 0) {
    blocks.push(tail);
    totalBytes += tail.length;
  }
  if (totalBytes === 0) throw new Error("mp3 encoder produced no audio");

  // One ArrayBuffer-backed buffer: Blob/Transferable need ArrayBuffer, not the
  // SharedArrayBuffer-typed views the encoder hands out.
  const bytes = new Uint8Array(new ArrayBuffer(totalBytes));
  let offset = 0;
  for (const block of blocks) {
    bytes.set(block, offset);
    offset += block.length;
  }
  return bytes.buffer;
}

type TrimOutcome =
  | { type: "trimmed"; mp3: ArrayBuffer; removedRatio: number }
  | { type: "skip"; reason: string };

async function trim(samples: Float32Array, sampleRate: number): Promise<TrimOutcome> {
  const vad = await vadReady;

  const pieces: Float32Array[] = [];
  for await (const segment of vad.run(samples, sampleRate)) {
    if (segment.audio.length > 0) pieces.push(segment.audio);
  }
  if (pieces.length === 0) return { type: "skip", reason: "no-speech" };

  const speechSamples = pieces.reduce((total, piece) => total + piece.length, 0);
  const duration = samples.length / sampleRate;
  const removedRatio = Math.max(0, 1 - speechSamples / TARGET_SAMPLE_RATE / duration);

  const stitched = new Float32Array(speechSamples);
  let offset = 0;
  for (const piece of pieces) {
    stitched.set(piece, offset);
    offset += piece.length;
  }

  return { type: "trimmed", mp3: encodeMp3(stitched), removedRatio };
}

scope.onmessage = (event) => {
  const { id, samples, sampleRate } = event.data;
  void trim(samples, sampleRate)
    .then((outcome) => {
      const reply: WorkerResponse =
        outcome.type === "trimmed"
          ? { type: "trimmed", id, mp3: outcome.mp3, removedRatio: outcome.removedRatio }
          : { type: "skip", id, reason: outcome.reason };
      if (reply.type === "trimmed") scope.postMessage(reply, [reply.mp3]);
      else scope.postMessage(reply);
    })
    .catch((err) => {
      scope.postMessage({ type: "failed", id, reason: err instanceof Error ? err.message : "trim-failed" });
    });
};
