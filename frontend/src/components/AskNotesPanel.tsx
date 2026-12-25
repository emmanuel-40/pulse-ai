import { useMutation, useQuery } from "@tanstack/react-query";
import { Loader2, RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { askNotes, getReindexJob, reindexNotes, runAgent } from "../api/client";

type AnswerResult = {
  answer: string;
  sources: string[];
};

function friendlyAgentSource(source: string): string {
  if (source === "recent_notes") return "Looked at your most recent notes";
  if (source.startsWith("search_notes:")) {
    const query = source.slice("search_notes:".length).trim();
    return query ? `Searched your notes for "${query}"` : "Searched your notes";
  }
  return source;
}

function isRecentIntent(question: string): boolean {
  const q = question.trim().toLowerCase();
  if (!q) return false;
  if (/\b(recent|latest|newest)\s+(?:\d+\s+|one\s+|two\s+|three\s+|four\s+|five\s+|few\s+|couple\s+)?notes?\b/.test(q)) return true;
  if (/\b(last)\s+(?:\d+|one|two|three|four|five|few|couple)\s+notes?\b/.test(q)) return true;
  if (/^(show|list)\s+(me\s+)?(my\s+)?(recent\s+|latest\s+|newest\s+)?notes?\b/.test(q)) return true;
  if (/\b(show|list|what)\b.*\b(my\s+)?(notes|everything i saved|what i('ve| have) saved)\b/.test(q) && /\b(all|recent|latest|saved|everything)\b/.test(q)) return true;
  return false;
}

export function AskNotesPanel() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);
  const [sources, setSources] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  const answerMutation = useMutation({
    mutationFn: async (input: string): Promise<AnswerResult> => {
      if (isRecentIntent(input)) {
        const data = await runAgent(input);
        return { answer: data.answer, sources: data.sources.map(friendlyAgentSource) };
      }
      const data = await askNotes(input);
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
      setNotice("Refreshing your notes...");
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
      setNotice("Search is up to date.");
    } else if (status === "failed") {
      setNotice("Refresh failed. Please try again.");
    }
  }, [jobQuery.data]);

  const onAsk = (event: React.FormEvent) => {
    event.preventDefault();
    const value = question.trim();
    if (!value) return;
    answerMutation.mutate(value);
  };

  const error =
    (answerMutation.error instanceof Error && answerMutation.error.message) ||
    (reindexMutation.error instanceof Error && reindexMutation.error.message) ||
    (jobQuery.error instanceof Error && jobQuery.error.message) ||
    null;

  return (
    <section className="panel">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10">
            <Sparkles className="h-4 w-4 text-violet-300" />
          </span>
          <div>
            <h2 className="section-title">Ask your notes</h2>
            <p className="muted mt-1 text-xs">Answers come only from what you have saved.</p>
          </div>
        </div>
        <button
          className="btn-ghost shrink-0"
          type="button"
          onClick={() => reindexMutation.mutate()}
          disabled={reindexMutation.isPending}
          title="Refresh the note index"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${reindexMutation.isPending ? "animate-spin" : ""}`} />
          <span className="hidden sm:inline">Refresh</span>
        </button>
      </div>

      <p className="mt-4 text-[11px] leading-5 text-slate-500">
        Ask a question, or ask to see your recent notes.
      </p>

      <form className="mt-3 flex flex-col gap-3" onSubmit={onAsk}>
        <textarea
          className="field min-h-[92px] resize-y"
          placeholder="e.g. What action items came up in my meetings?"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          maxLength={1000}
        />
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn-primary" type="submit" disabled={answerMutation.isPending || !question.trim()}>
            {answerMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Thinking...
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" /> Ask
              </>
            )}
          </button>
          {notice && <p className="text-xs text-emerald-300">{notice}</p>}
        </div>
      </form>

      {error && <p className="error-box mt-4">{error}</p>}

      {answer && (
        <div className="mt-4 rounded-xl border border-violet-400/15 bg-violet-500/[0.06] p-4">
          <p className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-violet-300/90">
            <Sparkles className="h-3 w-3" /> Answer
          </p>
          <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-slate-200">{answer}</p>
          {sources.length > 0 && (
            <div className="mt-4 border-t border-white/[0.07] pt-3">
              <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Sources</p>
              <ul className="mt-2 flex flex-col gap-2">
                {sources.slice(0, 3).map((source, index) => (
                  <li key={`${index}-${source.slice(0, 24)}`} className="flex gap-2 text-xs leading-5 text-slate-400">
                    <span className="mt-0.5 text-violet-300/70">•</span>
                    <span>{source.length > 160 ? `${source.slice(0, 157)}…` : source}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
