import type { WorkerRequest, WorkerResponse } from "./speechTrim.worker";

/**
 * Voice-activity trimming for recordings and audio uploads.
 *
 * Whisper writes *something* on essentially every clip that contains no
 * speech — on pure-music clips it produces words ~97% of the time and can
 * loop one invented phrase for minutes, swallowing the real speech that
 * follows. So before uploading we run Silero VAD locally, keep only the
 * stretches where a human is actually talking (music beds, long pauses and
 * room tone are dropped), and re-encode the result as a small mono MP3.
 *
 * The heavy lifting happens in a worker (see speechTrim.worker.ts): VAD
 * analysis blocks for a couple of seconds per minute of audio, which would
 * otherwise freeze the "Transcribing…" spinner. Everything here fails open —
 * if the model, the worker, decoding or encoding misbehave, we hand back the
 * original file untouched and transcription carries on as it always did.
 */

/** Above this we upload untouched — decoding huge files would stall the tab. */
const MAX_INPUT_BYTES = 12 * 1024 * 1024;
/** Below this there is nothing worth trimming. */
const MIN_SECONDS = 4;
/** Skip trimming when it would remove almost nothing (keeps the original bitrate). */
const MIN_REMOVED_RATIO = 0.08;
/** Below this the trimmed MP3 is pointless if it is not smaller than the original. */
const PREFER_TRIMMED_RATIO = 0.2;
/** Bail out when virtually everything was rejected — VAD clearly misfired. */
const MAX_REMOVED_RATIO = 0.9;
/** Model + runtime download budget; beyond this we transcribe the original. */
const INIT_TIMEOUT_MS = 30_000;
/** VAD runs at roughly 30x realtime, so this covers ~30 minutes of audio. */
const TRIM_TIMEOUT_MS = 60_000;

export interface TrimResult {
  /** The file to upload — the original when nothing was trimmed. */
  file: File;
  trimmed: boolean;
  /** Fraction of the recording that was dropped as non-speech (0 when untouched). */
  removedRatio: number;
  /** Short machine-readable reason, useful when debugging from the console. */
  reason: string;
}

let worker: Worker | null = null;
let readyPromise: Promise<Worker> | null = null;
/** In-flight requests by id, so overlapping trims cannot steal each other's reply. */
const pending = new Map<number, (message: WorkerResponse) => void>();
let nextRequestId = 0;

function disposeWorker(): void {
  worker?.terminate();
  worker = null;
  readyPromise = null;
  const waiting = [...pending.values()];
  pending.clear();
  for (const settle of waiting) settle({ type: "failed", reason: "worker-disposed" });
}

/** Spawn the worker and wait until its VAD model is loaded (cached afterwards). */
function ensureWorker(): Promise<Worker> {
  if (readyPromise) return readyPromise;
  readyPromise = new Promise<Worker>((resolve, reject) => {
    const spawned = new Worker(new URL("./speechTrim.worker.ts", import.meta.url), { type: "module" });
    worker = spawned;

    const timer = window.setTimeout(() => {
      disposeWorker();
      reject(new Error("voice trim init timed out"));
    }, INIT_TIMEOUT_MS);

    spawned.onmessage = (event: MessageEvent<WorkerResponse>) => {
      const message = event.data;
      if (message.type === "ready") {
        clearTimeout(timer);
        spawned.onmessage = (trimEvent: MessageEvent<WorkerResponse>) => {
          const reply = trimEvent.data;
          if (reply.type === "ready" || reply.id === undefined) return;
          const settle = pending.get(reply.id);
          pending.delete(reply.id);
          settle?.(reply);
        };
        resolve(spawned);
        return;
      }
      if (message.type === "failed") {
        clearTimeout(timer);
        disposeWorker();
        reject(new Error(message.reason));
      }
    };
    spawned.onerror = (event) => {
      clearTimeout(timer);
      console.warn("[voice] trim worker failed:", event.message || event);
      disposeWorker();
      reject(new Error("voice trim worker failed to load"));
    };
  }).catch((err) => {
    readyPromise = null;
    throw err;
  });
  return readyPromise;
}

/** Run VAD + MP3 encoding in the worker, with a watchdog in case it hangs. */
async function trimInWorker(samples: Float32Array, sampleRate: number): Promise<WorkerResponse> {
  try {
    const spawned = await ensureWorker();
    const id = ++nextRequestId;
    return await new Promise<WorkerResponse>((resolve) => {
      const timer = window.setTimeout(() => {
        pending.delete(id);
        disposeWorker(); // a hung worker is only fixed by starting a fresh one
        resolve({ type: "failed", reason: "trim-timeout" });
      }, TRIM_TIMEOUT_MS);
      pending.set(id, (message) => {
        clearTimeout(timer);
        resolve(message);
      });
      const request: WorkerRequest = { type: "trim", id, samples, sampleRate };
      spawned.postMessage(request, [samples.buffer]);
    });
  } catch {
    return { type: "failed", reason: "worker-unavailable" };
  }
}

/** Kick off the worker + model download early (when voice mode opens). */
export function warmUpVoiceTrim(): void {
  void ensureWorker().catch(() => undefined);
}

async function decodeMono(file: Blob): Promise<{ samples: Float32Array; sampleRate: number }> {
  const arrayBuffer = await file.arrayBuffer();
  const context = new OfflineAudioContext(1, 1, 44100);
  const decoded = await context.decodeAudioData(arrayBuffer);
  const channelCount = decoded.numberOfChannels;
  const samples = new Float32Array(decoded.length);
  for (let channel = 0; channel < channelCount; channel++) {
    const data = decoded.getChannelData(channel);
    for (let i = 0; i < data.length; i++) samples[i] += data[i] / channelCount;
  }
  return { samples, sampleRate: decoded.sampleRate };
}

/**
 * Drop the stretches of `file` where nobody is talking, then encode what is
 * left as MP3. Never throws and never returns an empty file.
 */
export async function trimVoiceActivity(file: File): Promise<TrimResult> {
  const keep = (reason: string): TrimResult => ({ file, trimmed: false, removedRatio: 0, reason });

  try {
    if (file.size === 0) return keep("empty");
    if (file.size > MAX_INPUT_BYTES) return keep("too-large");
    if (typeof OfflineAudioContext === "undefined") return keep("unsupported");

    const { samples, sampleRate } = await decodeMono(file);
    const duration = samples.length / sampleRate;
    if (!Number.isFinite(duration) || duration < MIN_SECONDS) return keep("too-short");

    const answer = await trimInWorker(samples, sampleRate);
    if (answer.type !== "trimmed") {
      return keep(answer.type === "skip" ? answer.reason : "unavailable");
    }

    const removedRatio = answer.removedRatio;
    if (!(removedRatio >= MIN_REMOVED_RATIO)) return keep("nothing-to-trim");
    if (removedRatio > MAX_REMOVED_RATIO) return keep("suspicious");

    const mp3 = new Blob([answer.mp3], { type: "audio/mpeg" });
    /*
     * Only worth re-encoding if we removed a meaningful chunk, or if the
     * result is genuinely smaller than what the browser recorded.
     */
    if (mp3.size >= file.size && removedRatio < PREFER_TRIMMED_RATIO) return keep("not-smaller");

    return {
      file: new File([mp3], "voice-note.mp3", { type: "audio/mpeg" }),
      trimmed: true,
      removedRatio,
      reason: "trimmed",
    };
  } catch {
    return keep("error");
  }
}
