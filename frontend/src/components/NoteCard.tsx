import type { Note, NoteStatus } from "../types";

const statusStyles: Record<NoteStatus, string> = {
  pending: "bg-slate-800 text-blue-200",
  processing: "bg-amber-950 text-amber-200",
  completed: "bg-emerald-950 text-emerald-300",
  failed: "bg-rose-950 text-rose-300",
};

export function NoteCard({ note }: { note: Note }) {
  return (
    <article className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
      <div className="flex items-start justify-between gap-3">
        <strong className="text-slate-100">{note.title || "Untitled note"}</strong>
        <span className={`badge ${statusStyles[note.status]}`}>{note.status}</span>
      </div>

      <p className="mt-3 whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-300">
        {note.content}
      </p>

      {note.summary && (
        <div className="mt-3 rounded-lg border border-sky-900 bg-sky-950/40 p-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-sky-300">Summary</p>
          <p className="mt-1 text-sm text-slate-300">{note.summary}</p>
        </div>
      )}

      {(note.action_items?.length ?? 0) > 0 && (
        <div className="mt-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Action items</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-300">
            {(note.action_items ?? []).map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        {note.category && (
          <span className="rounded-full bg-sky-950 px-2 py-1 text-xs font-semibold text-sky-300">
            {note.category}
          </span>
        )}
        {(note.keywords ?? []).map((keyword) => (
          <span
            key={keyword}
            className="rounded-full bg-slate-800 px-2 py-1 text-xs text-slate-300"
          >
            {keyword}
          </span>
        ))}
      </div>

      <p className="mt-3 text-xs text-slate-500">
        {note.source_type} / {new Date(note.created_at).toLocaleString()}
      </p>
    </article>
  );
}
