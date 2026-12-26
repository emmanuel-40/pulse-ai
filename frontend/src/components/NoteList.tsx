import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ArrowRight, Loader2, RefreshCw } from "lucide-react";
import { useEffect, useRef } from "react";

import { fetchNotes } from "../api/client";
import type { Note } from "../types";
import { NoteCard } from "./NoteCard";

const DASHBOARD_LIMIT = 4;
const PAGE_SIZE = 10;

function refreshIntervalFor(notes: Note[] | undefined) {
  const busy = notes?.some((note) => note.status === "pending" || note.status === "processing");
  return busy ? 4000 : 15000;
}

function EmptyState({ full }: { full: boolean }) {
  return (
    <div className="rounded-xl border border-dashed border-white/10 bg-white/[0.02] px-4 py-10 text-center">
      <p className="text-sm font-medium text-slate-300">No notes yet</p>
      <p className="muted mx-auto mt-1.5 max-w-xs text-xs">
        {full ? "Capture one from the workspace to see it here." : "Write a note or upload a file to get started."}
      </p>
    </div>
  );
}

function DashboardNotes({ onViewAll }: { onViewAll?: () => void }) {
  const { data, isPending, isFetching, error, refetch } = useQuery({
    queryKey: ["notes", "dashboard"],
    queryFn: () => fetchNotes(DASHBOARD_LIMIT, 0),
    refetchInterval: (query) => refreshIntervalFor(query.state.data),
  });

  return (
    <section className="panel h-fit">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="section-title">Recent notes</h2>
          <p className="mt-1 text-xs text-slate-500">Freshly captured, automatically analysed</p>
        </div>
        <button className="btn-secondary" type="button" onClick={() => void refetch()} disabled={isFetching}>
          <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && <p className="error-box mt-4">{error instanceof Error ? error.message : "Could not load notes"}</p>}
      {isPending && !error && <p className="muted mt-6 text-center text-xs">Loading notes...</p>}
      {!isPending && !error && data?.length === 0 && <div className="mt-4"><EmptyState full={false} /></div>}

      {data && data.length > 0 && (
        <div className="mt-5 flex flex-col gap-3">
          {data.map((note) => (
            <NoteCard key={note.id} note={note} />
          ))}
        </div>
      )}

      {data && data.length > 0 && onViewAll && (
        <button className="btn-secondary mt-4 w-full !py-2.5" type="button" onClick={onViewAll}>
          View all notes <ArrowRight className="h-3.5 w-3.5" />
        </button>
      )}
    </section>
  );
}

function FullNotes() {
  const { data, isPending, isFetching, isFetchingNextPage, hasNextPage, error, refetch, fetchNextPage } =
    useInfiniteQuery({
      queryKey: ["notes", "full"],
      queryFn: ({ pageParam }) => fetchNotes(PAGE_SIZE, pageParam),
      initialPageParam: 0,
      getNextPageParam: (lastPage, allPages) =>
        lastPage.length === PAGE_SIZE ? allPages.length * PAGE_SIZE : undefined,
      refetchInterval: (query) => refreshIntervalFor(query.state.data?.pages.flat()),
    });

  const notes = data?.pages.flat() ?? [];
  const loadMoreRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!hasNextPage || isFetchingNextPage) return;
    const node = loadMoreRef.current;
    if (!node) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries[0]?.isIntersecting) void fetchNextPage();
    }, { rootMargin: "200px" });
    observer.observe(node);
    return () => observer.disconnect();
  }, [fetchNextPage, hasNextPage, isFetchingNextPage]);

  return (
    <section className="panel">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="section-title">Your library</h2>
          <p className="mt-1 text-xs text-slate-500">
            {isPending ? "Loading..." : `${notes.length} ${notes.length === 1 ? "note" : "notes"} shown`}
          </p>
        </div>
        <button className="btn-secondary" type="button" onClick={() => void refetch()} disabled={isFetching}>
          <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && <p className="error-box mt-4">{error instanceof Error ? error.message : "Could not load notes"}</p>}
      {isPending && !error && <p className="muted mt-6 text-center text-xs">Loading notes...</p>}
      {!isPending && !error && notes.length === 0 && (
        <div className="mt-4"><EmptyState full /></div>
      )}

      {notes.length > 0 && (
        <div className="mt-5 grid gap-3 xl:grid-cols-2">
          {notes.map((note) => (
            <NoteCard key={note.id} note={note} />
          ))}
        </div>
      )}

      {hasNextPage && (
        <div ref={loadMoreRef} className="mt-6 flex justify-center">
          <button
            className="btn-secondary !px-5 !py-2.5"
            type="button"
            onClick={() => void fetchNextPage()}
            disabled={isFetchingNextPage}
          >
            {isFetchingNextPage && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {isFetchingNextPage ? "Loading more..." : "Load more notes"}
          </button>
        </div>
      )}
    </section>
  );
}

export function NoteList({ variant = "dashboard", onViewAll }: { variant?: "dashboard" | "full"; onViewAll?: () => void }) {
  return variant === "full" ? <FullNotes /> : <DashboardNotes onViewAll={onViewAll} />;
}
