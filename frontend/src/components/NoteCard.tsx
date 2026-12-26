import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronUp, Clock3, FileText, Loader2, Mic2, Trash2, Type } from "lucide-react";
import { useState } from "react";

import { deleteNote } from "../api/client";
import type { Note, NoteStatus } from "../types";

const PREVIEW_CHARS = 220;

const statusMeta: Record<NoteStatus, { label: string; className: string; dot: string }> = {
  pending: { label: "Queued", className: "bg-sky-500/10 text-sky-200", dot: "bg-sky-300" },
  processing: { label: "Working", className: "bg-amber-500/10 text-amber-200", dot: "bg-amber-300" },
  completed: { label: "Ready", className: "bg-emerald-500/10 text-emerald-200", dot: "bg-emerald-300" },
  failed: { label: "Needs attention", className: "bg-rose-500/10 text-rose-200", dot: "bg-rose-300" },
};

const sourceMeta = {
  text: { label: "Text", Icon: Type },
  file: { label: "File", Icon: FileText },
  audio: { label: "Voice", Icon: Mic2 },
} as const;

export function NoteCard({ note }: { note: Note }) {
  const [expanded, setExpanded] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const queryClient = useQueryClient();

  const deleteMutation = useMutation({
    mutationFn: () => deleteNote(note.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notes"] });
      setConfirmingDelete(false);
    },
  });

  const status = statusMeta[note.status];
  const source = sourceMeta[note.source_type] ?? sourceMeta.text;
  const SourceIcon = source.Icon;
  const isLong = note.content.length > PREVIEW_CHARS;
  const shownContent =
    isLong && !expanded ? `${note.content.slice(0, PREVIEW_CHARS).trimEnd()}…` : note.content;
  const visibleActions = expanded ? note.action_items : note.action_items.slice(0, 2);
  const hiddenActions = note.action_items.length - visibleActions.length;
  const created = new Date(note.created_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });

  return (
    <article className="group rounded-xl border border-white/[0.07] bg-white/[0.025] p-4 transition hover:border-violet-400/20 hover:bg-white/[0.04]">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2.5">
          <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-white/[0.07] bg-white/[0.04]">
            <SourceIcon className="h-3.5 w-3.5 text-violet-300" />
          </span>
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-white">{note.title || "Untitled note"}</h3>
            <p className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500">
              <Clock3 className="h-3 w-3" /> {created} · {source.label}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <span className={`badge ${status.className}`}>
            {note.status === "completed" ? (
              <CheckCircle2 className="h-3 w-3" />
            ) : note.status === "failed" ? (
              <AlertCircle className="h-3 w-3" />
            ) : (
              <Loader2 className={`h-3 w-3 ${(note.status === "processing" || note.status === "pending") ? "animate-spin" : ""}`} />
            )}
            {status.label}
          </span>
          <button
            className="btn-ghost !px-1.5 !py-1 text-slate-500 hover:!text-rose-300"
            type="button"
            aria-label="Delete note"
            title="Delete note"
            onClick={() => setConfirmingDelete(true)}
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {confirmingDelete && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-400/20 bg-rose-500/[0.06] px-3 py-2">
          <span className="text-xs text-rose-200">Delete this note?</span>
          <div className="flex items-center gap-2">
            <button
              className="btn-ghost !px-2 !py-1 text-[11px]"
              type="button"
              onClick={() => setConfirmingDelete(false)}
              disabled={deleteMutation.isPending}
            >
              Cancel
            </button>
            <button
              className="btn-secondary !px-2 !py-1 text-[11px] !border-rose-400/30 !text-rose-200"
              type="button"
              onClick={() => deleteMutation.mutate()}
              disabled={deleteMutation.isPending}
            >
              {deleteMutation.isPending ? "Deleting..." : "Delete"}
            </button>
          </div>
        </div>
      )}
      {deleteMutation.isError && (
        <p className="error-box mt-2">Could not delete this note. Please try again.</p>
      )}

      {note.summary && (
        <div className="mt-3 rounded-lg border border-violet-400/10 bg-violet-500/[0.06] px-3 py-2.5">
          <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-violet-300/80">Summary</p>
          <p className="mt-1 text-xs leading-5 text-slate-300">{note.summary}</p>
        </div>
      )}

      <div className={expanded && isLong ? "mt-3 max-h-64 overflow-y-auto rounded-lg border border-white/[0.06] bg-white/[0.02] p-3" : "mt-3"}>
        <p className="whitespace-pre-wrap break-words text-xs leading-6 text-slate-400">{shownContent}</p>
      </div>

      {isLong && (
        <button className="btn-ghost mt-1.5 !px-0" type="button" onClick={() => setExpanded((v) => !v)}>
          {expanded ? (
            <>
              <ChevronUp className="h-3.5 w-3.5" /> Show less
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5" /> Read full note
            </>
          )}
        </button>
      )}

      {visibleActions.length > 0 && (
        <div className="mt-3 border-t border-white/[0.06] pt-3">
          <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Action items</p>
          <ul className="mt-1.5 space-y-1">
            {visibleActions.map((item) => (
              <li key={item} className="flex gap-2 text-xs leading-5 text-slate-300">
                <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-violet-300" />
                {item}
              </li>
            ))}
          </ul>
          {hiddenActions > 0 && <p className="mt-1 text-[11px] text-slate-500">+{hiddenActions} more in full note</p>}
        </div>
      )}

      {expanded && (
        <div className="mt-3 flex flex-wrap gap-1.5 border-t border-white/[0.06] pt-3">
          {note.category && <span className="chip border-violet-400/20 text-violet-200">{note.category}</span>}
          {note.keywords.map((keyword) => (
            <span key={keyword} className="chip">{keyword}</span>
          ))}
        </div>
      )}
    </article>
  );
}
