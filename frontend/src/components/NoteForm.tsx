import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, FileUp, Loader2, Sparkles, UploadCloud, X } from "lucide-react";
import { useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";

import { createNote, extractAttachment } from "../api/client";
import { createNoteInputSchema, type CreateNoteInput } from "../types";
import { newRequestKey } from "../utils/requestKey";

interface MutationInput {
  input: CreateNoteInput;
  key: string;
}

type Mode = "write" | "upload";

export function NoteForm() {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<Mode>("write");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [sourceType, setSourceType] = useState<"text" | "file">("text");
  const [fileName, setFileName] = useState<string | null>(null);
  const [charCount, setCharCount] = useState<number | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [requestKey, setRequestKey] = useState(() => newRequestKey());
  const [error, setError] = useState("");

  const mutation = useMutation({
    mutationFn: ({ input, key }: MutationInput) => createNote(input, key),
    onSuccess: async () => {
      setTitle("");
      setContent("");
      setFileName(null);
      setCharCount(null);
      setSourceType("text");
      setRequestKey(newRequestKey());
      setError("");
      await queryClient.invalidateQueries({ queryKey: ["notes"] });
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : "Could not save that note");
    },
  });

  async function handleFile(file: File) {
    setError("");
    setExtracting(true);
    try {
      const result = await extractAttachment(file);
      setContent(result.text);
      setTitle(result.filename.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ").trim());
      setFileName(result.filename);
      setCharCount(result.char_count);
      setSourceType("file");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read that file");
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

  function clearFile() {
    setFileName(null);
    setCharCount(null);
    setContent("");
    setSourceType("text");
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    const parsed = createNoteInputSchema.safeParse({
      title: title.trim() || null,
      content: content.trim(),
      source_type: sourceType,
    });

    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Invalid note");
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
          <p className="muted mt-1 text-xs">Write it, or drop in a file — we will do the reading.</p>
        </div>
      </div>

      <div className="mt-5 flex gap-1 rounded-xl border border-white/[0.06] bg-black/20 p-1">
        <button
          className={`tab ${mode === "write" ? "tab-active" : ""}`}
          type="button"
          onClick={() => setMode("write")}
        >
          Write
        </button>
        <button
          className={`tab ${mode === "upload" ? "tab-active" : ""}`}
          type="button"
          onClick={() => setMode("upload")}
        >
          <span className="inline-flex items-center justify-center gap-1.5">
            <FileUp className="h-3.5 w-3.5" /> Upload file
          </span>
        </button>
      </div>

      <form className="mt-5 flex flex-col gap-4" onSubmit={handleSubmit}>
        {mode === "upload" && (
          <div>
            <div
              className={`rounded-xl border border-dashed p-5 text-center transition ${
                dragging ? "border-violet-400/60 bg-violet-500/10" : "border-white/15 bg-white/[0.02]"
              }`}
              onDragOver={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <input
                ref={fileInputRef}
                type="file"
                className="hidden"
                accept=".txt,.text,.md,.markdown,.csv,.log,.json,.pdf,.docx"
                onChange={onFileChange}
              />
              <UploadCloud className="mx-auto h-6 w-6 text-violet-300" />
              <p className="mt-2 text-sm text-slate-200">
                Drop a file here, or{" "}
                <button
                  className="font-semibold text-violet-300 underline-offset-4 hover:underline"
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                >
                  browse
                </button>
              </p>
              <p className="mt-1 text-[11px] text-slate-500">TXT · MD · CSV · JSON · PDF · DOCX — up to 5 MB</p>
            </div>

            {extracting && (
              <p className="mt-2 flex items-center gap-2 text-xs text-violet-200">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Reading your file...
              </p>
            )}

            {fileName && (
              <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-emerald-500/20 bg-emerald-500/[0.07] px-3 py-2">
                <span className="flex min-w-0 items-center gap-2 text-xs text-emerald-200">
                  <FileText className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{fileName}</span>
                  <span className="shrink-0 text-emerald-200/60">{charCount?.toLocaleString()} chars</span>
                </span>
                <button className="btn-ghost !px-1.5 !py-1" type="button" onClick={clearFile} aria-label="Remove file">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
        )}

        <div>
          <label className="label" htmlFor="title">
            Title <span className="normal-case tracking-normal text-slate-600">(optional)</span>
          </label>
          <input
            id="title"
            className="field"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Give this note a name"
            maxLength={200}
          />
        </div>

        <div>
          <label className="label" htmlFor="content">
            {mode === "upload" && fileName ? "Extracted text — edit before saving" : "Your note"}
          </label>
          <textarea
            id="content"
            className="field min-h-[160px] resize-y"
            value={content}
            onChange={(event) => setContent(event.target.value)}
            placeholder="Paste meeting notes, a transcript, or anything worth remembering"
            maxLength={20000}
          />
          <p className="mt-1.5 text-[11px] text-slate-500">
            {content.length.toLocaleString()} / 20,000 characters
          </p>
        </div>

        {error && <p className="error-box">{error}</p>}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-1.5 text-[11px] text-slate-500">
            <Sparkles className="h-3.5 w-3.5 text-violet-400/70" /> Processed automatically
          </p>
          <button className="btn-primary" type="submit" disabled={mutation.isPending || extracting}>
            {mutation.isPending ? "Saving..." : "Save note"}
          </button>
        </div>
      </form>
    </section>
  );
}
