import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, FileUp, Loader2, Mic, Sparkles, Square, UploadCloud, X } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";

import { createNote, extractAttachment, transcribeAudio } from "../api/client";
import { useToast } from "./Toast";
import { trimVoiceActivity, warmUpVoiceTrim } from "../lib/speechTrim";
import { createNoteInputSchema, type CreateNoteInput } from "../types";
import { newRequestKey } from "../utils/requestKey";

interface MutationInput {
  input: CreateNoteInput;
  key: string;
}

type Mode = "write" | "upload" | "voice";

export function NoteForm() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  const [mode, setMode] = useState<Mode>("write");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [sourceType, setSourceType] = useState<"text" | "file" | "audio">("text");
  const [fileName, setFileName] = useState<string | null>(null);
  const [charCount, setCharCount] = useState<number | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [transcribePhase, setTranscribePhase] = useState<"preparing" | "transcribing" | "">("");
  const [transcribeSeconds, setTranscribeSeconds] = useState(0);
  const [recording, setRecording] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [requestKey, setRequestKey] = useState(() => newRequestKey());
  const [audioLanguage, setAudioLanguage] = useState("");

  useEffect(() => {
    if (mode === "voice") warmUpVoiceTrim();
  }, [mode]);

  useEffect(() => {
    if (!transcribing) {
      setTranscribeSeconds(0);
      setTranscribePhase("");
      return;
    }
    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      setTranscribeSeconds(Math.round((Date.now() - startedAt) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [transcribing]);

  useEffect(() => {
  }, [mode]);

  useEffect(() => {
    return () => {
      mediaRecorderRef.current?.stream.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const mutation = useMutation({
    mutationFn: ({ input, key }: MutationInput) => createNote(input, key),
    onSuccess: async () => {
      setTitle("");
      setContent("");
      setFileName(null);
      setCharCount(null);
      setSourceType("text");
      setRequestKey(newRequestKey());
      
      await queryClient.invalidateQueries({ queryKey: ["notes"] });
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Could not save that note");
    },
  });

  async function handleFile(file: File) {
    const allowed = [".txt", ".md", ".markdown", ".csv", ".log", ".json", ".pdf", ".docx"];
    const name = file.name.toLowerCase();
    const ok = allowed.some((ext) => name.endsWith(ext));
    if (!ok) {
      toast.error("Unsupported file type. Please upload TXT, MD, CSV, JSON, PDF, or DOCX.");
      return;
    }
    
    setExtracting(true);
    setContent("");
    setFileName(file.name);
    setCharCount(null);
    try {
      const result = await extractAttachment(file);
      setContent(result.text);
      setTitle(result.filename.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ").trim());
      setFileName(result.filename);
      setCharCount(result.char_count);
      setSourceType("file");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not read that file");
    } finally {
      setExtracting(false);
    }
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) void handleFile(file);
    event.target.value = "";
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files[0];
    if (file) void handleFile(file);
  }

  function clearAttachment() {
    setFileName(null);
    setCharCount(null);
    if (mode !== "voice") setContent("");
    setSourceType("text");
  }

  async function transcribeBlob(blob: Blob, name: string) {
    const maxBytes = 5 * 1024 * 1024;
    if (blob.size > maxBytes) {
      toast.error("Audio file is too large. Max size is 5 MB.");
      return;
    }
    setTranscribing(true);
    
    setContent("");
    setFileName(name);
    setCharCount(null);
    try {
      const source =
        blob instanceof File ? blob : new File([blob], name, { type: blob.type || "audio/webm" });
      const trim = await trimVoiceActivity(source);
      console.info(
        trim.trimmed
          ? `[voice] dropped ${Math.round(trim.removedRatio * 100)}% non-speech audio`
          : `[voice] uploaded original (${trim.reason})`,
      );
      const result = await transcribeAudio(trim.file, audioLanguage || undefined);
      setContent(result.text);
      setSourceType("audio");
      setFileName(result.filename || name);
      setCharCount(result.text.length);
      if (!title.trim()) setTitle("Voice note");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not transcribe that recording");
    } finally {
      setTranscribing(false);
    }
  }

  async function startRecording() {
    
    if (!navigator.mediaDevices?.getUserMedia) {
      toast.error("Voice recording is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      const preferred = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
          ? "audio/webm"
          : "";
      const recorder = preferred ? new MediaRecorder(stream, { mimeType: preferred }) : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      recorder.onerror = () => { toast.error("Recording failed. Please try again."); setRecording(false); };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        mediaStreamRef.current = null;
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        chunksRef.current = [];
        if (blob.size > 0) await transcribeBlob(blob, "voice-note.webm");
      };
      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      toast.error("Microphone access was blocked. Please allow microphone access and try again.");
    }
  }

  function stopRecording() {
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop();
      setRecording(false);
    }
  }

  async function onAudioFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) await transcribeBlob(file, file.name || "voice-note.webm");
    event.target.value = "";
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    

    const parsed = createNoteInputSchema.safeParse({
      title: title.trim() || null,
      content: content.trim(),
      source_type: sourceType,
    });

    if (!parsed.success) {
      const issue = parsed.error.issues[0];
      const field = issue?.path?.[0];
      if (field === "content") {
        toast.error("Please write a note before saving.");
        return;
      }
      if (field === "title") {
        toast.error("The title is too long. Please use a shorter title.");
        return;
      }
      toast.error("Please check your note and try again.");
      return;
    }

    mutation.mutate({ input: parsed.data, key: requestKey });
  }

  return (
    <section className="panel">
      <div className="flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10">
          <FileText className="h-4 w-4 text-violet-300" />
        </span>
        <div>
          <h2 className="section-title">Capture a note</h2>
          <p className="muted mt-1 text-xs">Write it, upload a file, or record a voice note.</p>
        </div>
      </div>

      <div className="mt-5 flex gap-1 rounded-xl border border-white/[0.06] bg-black/20 p-1">
        <button className={`tab ${mode === "write" ? "tab-active" : ""}`} type="button" onClick={() => setMode("write")}>Write</button>
        <button className={`tab ${mode === "upload" ? "tab-active" : ""}`} type="button" onClick={() => setMode("upload")}>
          <span className="inline-flex items-center justify-center gap-1.5"><FileUp className="h-3.5 w-3.5" /> Upload file</span>
        </button>
        <button className={`tab ${mode === "voice" ? "tab-active" : ""}`} type="button" onClick={() => setMode("voice")}>
          <span className="inline-flex items-center justify-center gap-1.5"><Mic className="h-3.5 w-3.5" /> Voice</span>
        </button>
      </div>

      <form className="mt-5 flex flex-col gap-4" onSubmit={handleSubmit}>
        {mode === "upload" && (
          <div>
            <div
              className={`rounded-xl border border-dashed p-5 text-center transition ${dragging ? "border-violet-400/60 bg-violet-500/10" : "border-white/15 bg-white/[0.02]"}`}
              onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <input ref={fileInputRef} type="file" className="hidden" accept=".txt,.md,.markdown,.csv,.log,.json,.pdf,.docx,text/plain,text/markdown,text/csv,application/json,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={onFileChange} />
              <UploadCloud className="mx-auto h-6 w-6 text-violet-300" />
              <p className="mt-2 text-sm text-slate-200">Drop a file here, or{" "}
                <button className="font-semibold text-violet-300 underline-offset-4 hover:underline" type="button" onClick={() => fileInputRef.current?.click()}>browse</button>
              </p>
              <p className="mt-1 text-[11px] text-slate-500">TXT, MD, CSV, JSON, PDF, DOCX. Up to 5 MB.</p>
            </div>
            {extracting && <p className="mt-2 flex items-center gap-2 text-xs text-violet-200"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Reading your file...</p>}
            {fileName && sourceType === "file" && (
              <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-emerald-500/20 bg-emerald-500/[0.07] px-3 py-2">
                <span className="flex min-w-0 items-center gap-2 text-xs text-emerald-200">
                  <FileText className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{fileName}</span>
                  <span className="shrink-0 text-emerald-200/60">{charCount?.toLocaleString()} chars</span>
                </span>
                <button className="btn-ghost !px-1.5 !py-1" type="button" onClick={clearAttachment} aria-label="Remove file"><X className="h-3.5 w-3.5" /></button>
              </div>
            )}
          </div>
        )}

        {mode === "voice" && (
          <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-4">
            <div className="mb-3">
              <label className="label" htmlFor="audio-language">Audio language</label>
              <select id="audio-language" className="field max-w-xs" value={audioLanguage} onChange={(e) => setAudioLanguage(e.target.value)} disabled={transcribing || recording}>
                <option value="">Auto-detect</option>
                <option value="ig">Igbo</option>
                <option value="fr">French</option>
                <option value="pt">Portuguese</option>
                <option value="es">Spanish</option>
              </select>
              <p className="mt-1 text-[11px] text-slate-500">Choose the main language in the audio for better transcription.</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              {!recording ? (
                <button type="button" onClick={() => void startRecording()} disabled={transcribing} className="inline-flex items-center gap-2 rounded-xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white hover:bg-violet-400 disabled:opacity-60">
                  <Mic className="h-4 w-4" /> Start recording
                </button>
              ) : (
                <button type="button" onClick={stopRecording} className="inline-flex items-center gap-2 rounded-xl bg-rose-500 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-400">
                  <Square className="h-4 w-4" /> Stop recording
                </button>
              )}
              <label className={`inline-flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm text-slate-200 hover:bg-white/10 ${transcribing ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}>
                <UploadCloud className="h-4 w-4" /> Upload audio
                <input type="file" className="hidden" accept="audio/*,.webm,.mp3,.wav,.m4a,.ogg" disabled={transcribing} onChange={(e) => void onAudioFileChange(e)} />
              </label>
              {recording && <span className="inline-flex items-center gap-2 text-xs text-rose-300"><span className="h-2 w-2 animate-pulse rounded-full bg-rose-400" />Recording...</span>}
            </div>
            {transcribing && (
              <div className="mt-3 rounded-lg border border-violet-400/20 bg-violet-500/10 px-3 py-2 text-xs text-violet-100">
                <div className="flex items-center gap-2">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>
                    {transcribePhase === "preparing"
                      ? "Preparing audio..."
                      : transcribeSeconds < 8
                        ? "Uploading and starting transcription..."
                        : transcribeSeconds < 25
                          ? "Transcribing audio..."
                          : transcribeSeconds < 60
                            ? "Still transcribing... longer audio can take a bit."
                            : "Still working... almost there."}
                    {transcribeSeconds > 0 ? ` (${transcribeSeconds}s)` : ""}
                  </span>
                </div>
              </div>
            )}
            <p className="mt-3 text-[11px] text-slate-500">Record in your browser or upload an audio file. We transcribe it, then you can edit and save as a note.</p>
            {fileName && sourceType === "audio" && (
              <p className="mt-2 text-xs text-emerald-200">Transcribed from {fileName}. You can edit the text below before saving.</p>
            )}
          </div>
        )}

        <div>
          <label className="label" htmlFor="title">Title <span className="normal-case tracking-normal text-slate-600">(optional)</span></label>
          <input id="title" className="field" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Give this note a name" maxLength={200} />
        </div>

        <div>
          <label className="label" htmlFor="content">
            {mode === "upload" && fileName ? "Extracted text. Edit before saving." : mode === "voice" ? "Transcript. Edit before saving." : "Your note"}
          </label>
          <textarea id="content" className="field min-h-[160px] resize-y" value={content} onChange={(event) => { setContent(event.target.value); if (mode === "write" && sourceType !== "file" && sourceType !== "audio") setSourceType("text"); }} placeholder={mode === "voice" ? "Record or upload audio to generate a transcript..." : "Paste meeting notes, a transcript, or anything worth remembering"} maxLength={20000} />
          <p className="mt-1.5 text-[11px] text-slate-500">{content.length.toLocaleString()} / 20,000 characters</p>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-1.5 text-[11px] text-slate-500"><Sparkles className="h-3.5 w-3.5 text-violet-400/70" /> Processed automatically</p>
          <button className="btn-primary" type="submit" disabled={mutation.isPending || extracting || transcribing || recording}>
            {mutation.isPending ? "Saving..." : "Save note"}
          </button>
        </div>
      </form>
    </section>
  );
}
