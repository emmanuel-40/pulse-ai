import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { askNotes, reindexNotes } from "../api/client";

export function AskNotesPanel() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);
  const [sources, setSources] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  const askMutation = useMutation({
    mutationFn: askNotes,
    onSuccess: (data) => {
      setAnswer(data.answer);
      setSources(data.sources.map((s) => s.content));
      setNotice(null);
    },
  });

  const reindexMutation = useMutation({
    mutationFn: reindexNotes,
    onSuccess: (data) => {
      setNotice(
        data.indexed_notes > 0
          ? "Note search was refreshed."
          : "No notes needed refreshing yet.",
      );
    },
  });

  const onAsk = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    askMutation.mutate(q);
  };

  const error =
    (askMutation.error instanceof Error && askMutation.error.message) ||
    (reindexMutation.error instanceof Error && reindexMutation.error.message) ||
    null;

  return (
    <section className="panel">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-100">Ask your notes</h2>
          <p className="mt-1 text-sm text-slate-400">
            Ask a question and get an answer based on your saved notes.
          </p>
        </div>
        <button
          className="btn-secondary"
          type="button"
          onClick={() => reindexMutation.mutate()}
          disabled={reindexMutation.isPending}
        >
          {reindexMutation.isPending ? "Refreshing..." : "Refresh search"}
        </button>
      </div>

      <form className="mt-4 flex flex-col gap-3" onSubmit={onAsk}>
        <textarea
          className="input min-h-24 resize-y"
          placeholder="e.g. What action items came up in my recent meetings?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={1000}
        />
        <div className="flex items-center gap-3">
          <button className="btn-primary" type="submit" disabled={askMutation.isPending || !question.trim()}>
            {askMutation.isPending ? "Thinking..." : "Ask"}
          </button>
          {notice && <p className="text-sm text-emerald-300">{notice}</p>}
        </div>
      </form>

      {error && <p className="error-box mt-4">{error}</p>}

      {answer && (
        <div className="mt-4 rounded-xl border border-slate-800 bg-slate-950/40 p-4">
          <p className="text-sm font-medium text-slate-200">Answer</p>
          <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-slate-300">{answer}</p>
        </div>
      )}

      {sources.length > 0 && (
        <div className="mt-4">
          <p className="text-sm font-medium text-slate-200">From your notes</p>
          <ul className="mt-2 flex flex-col gap-2">
            {sources.slice(0, 3).map((source, index) => (
              <li
                key={`${index}-${source.slice(0, 24)}`}
                className="rounded-lg border border-slate-800 bg-slate-900/40 px-3 py-2 text-sm text-slate-400"
              >
                {source}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
