import { useQuery } from "@tanstack/react-query";

import { fetchNotes } from "../api/client";
import { NoteCard } from "./NoteCard";

export function NoteList() {
  const { data, isPending, isFetching, error, refetch } = useQuery({
    queryKey: ["notes"],
    queryFn: fetchNotes,
  });

  const message = error instanceof Error ? error.message : "Could not load notes";

  return (
    <section className="panel">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-xl font-semibold text-slate-100">Notes</h2>
        <button
          className="btn-secondary"
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
        >
          {isFetching ? "Loading..." : "Refresh"}
        </button>
      </div>

      {error && <p className="error-box mt-4">{message}</p>}

      {isPending && !error && <p className="mt-4 text-sm text-slate-400">Loading notes...</p>}

      {!isPending && !error && data?.length === 0 && (
        <p className="mt-4 text-sm text-slate-400">No notes yet. Create your first note to get started.</p>
      )}

      {!error && data && data.length > 0 && (
        <div className="mt-4 flex flex-col gap-3">
          {data.map((note) => (
            <NoteCard key={note.id} note={note} />
          ))}
        </div>
      )}
    </section>
  );
}
