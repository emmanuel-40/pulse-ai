import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { askNotes, getReindexJob, reindexNotes, runAgent } from "../api/client";

type Mode = "notes" | "agent";

type AnswerResult = {
  answer: string;
  sources: string[];
};

export function AskNotesPanel() {
  const [mode, setMode] = useState<Mode>("notes");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);
  const [sources, setSources] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  const answerMutation = useMutation({
    mutationFn: async (input: { mode: Mode; question: string }): Promise<AnswerResult> => {
      if (input.mode === "agent") {
        const data = await runAgent(input.question);
        return { answer: data.answer, sources: data.sources };
      }
      const data = await askNotes(input.question);
      return { answer: data.answer, sources: data.sources.map((source) => source.content) };
    },
    onSuccess: (data) => {
      setAnswer(data.answer);
      setSources(data.sources);
      setNotice(null);
    },
  });

  const reindexMutation = useMutation({
    mutationFn: reindexNotes,
    onSuccess: (data) => {
      setJobId(data.job_id);
      setNotice("Refreshing notes...");
    },
  });

  const jobQuery = useQuery({
    queryKey: ["ragReindexJob", jobId],
    queryFn: () => getReindexJob(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const current = query.state.data?.status;
      return current === "pending" || current === "processing" ? 1000 : false;
    },
  });

  useEffect(() => {
    const status = jobQuery.data?.status;
    if (status === "completed") {
      setNotice("Note search was refreshed.");
    } else if (status === "failed") {
      setNotice("Refresh failed. Please try again.");
    }
  }, [jobQuery.data]);

  const onAsk = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    answerMutation.mutate({ mode, question: q });
  };

  const error =
    (answerMutation.error instanceof Error && answerMutation.error.message) ||
    (reindexMutation.error instanceof Error && reindexMutation.error.message) ||
    (jobQuery.error instanceof Error && jobQuery.error.message) ||
    null;

  const placeholder =
    mode === "agent"
      ? "e.g. Show my recent notes and their action items"
      : "e.g. What action items came up in my recent meetings?";

  return (
    <section className="panel">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-100">Ask your notes</h2>
          <p className="mt-1 text-sm text-slate-400">
            Get answers grounded in your saved notes.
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

      <div className="mt-4 inline-flex rounded-lg border border-slate-800 bg-slate-900/60 p-1">
        <button
          className={`rounded-md px-3 py-1.5 text-sm transition ${
            mode === "notes" ? "bg-slate-700 text-slate-100" : "text-slate-400 hover:text-slate-200"
          }`}
          type="button"
          onClick={() => setMode("notes")}
        >
          Search notes
        </button>
        <button
          className={`rounded-md px-3 py-1.5 text-sm transition ${
            mode === "agent" ? "bg-slate-700 text-slate-100" : "text-slate-400 hover:text-slate-200"
          }`}
          type="button"
          onClick={() => setMode("agent")}
        >
          Assistant
        </button>
      </div>

      <form className="mt-4 flex flex-col gap-3" onSubmit={onAsk}>
        <textarea
          className="input min-h-24 resize-y"
          placeholder={placeholder}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={1000}
        />
        <div className="flex items-center gap-3">
          <button
            className="btn-primary"
            type="submit"
            disabled={answerMutation.isPending || !question.trim()}
          >
            {answerMutation.isPending ? "Thinking..." : "Ask"}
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
