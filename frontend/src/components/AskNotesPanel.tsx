import { useMutation, useQuery } from "@tanstack/react-query";
import { Bot, Loader2, RefreshCw, Search, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { askNotes, getReindexJob, reindexNotes, runAgent } from "../api/client";

type Mode = "notes" | "agent";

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

const modeInfo: Record<Mode, { label: string; hint: string; placeholder: string; Icon: typeof Search }> = {
  notes: {
    label: "Find in notes",
    hint: "Looks through what you wrote and pulls the closest passages. To list your newest notes, use the Assistant tab.",
    placeholder: "e.g. What action items came up in my meetings?",
    Icon: Search,
  },
  agent: {
    label: "Assistant",
    hint: "Understands requests like ‘show my recent notes’, then looks in the right place.",
    placeholder: "e.g. Show my recent notes and their action items",
    Icon: Bot,
  },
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
        return { answer: data.answer, sources: data.sources.map(friendlyAgentSource) };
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
    answerMutation.mutate({ mode, question: value });
  };

  const error =
    (answerMutation.error instanceof Error && answerMutation.error.message) ||
    (reindexMutation.error instanceof Error && reindexMutation.error.message) ||
    (jobQuery.error instanceof Error && jobQuery.error.message) ||
    null;

  const info = modeInfo[mode];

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

      <div className="mt-5 flex gap-1 rounded-xl border border-white/[0.06] bg-black/20 p-1">
        {(Object.keys(modeInfo) as Mode[]).map((key) => {
          const item = modeInfo[key];
          const Icon = item.Icon;
          return (
            <button
              key={key}
              className={`tab ${mode === key ? "tab-active" : ""}`}
              type="button"
              onClick={() => {
                setMode(key);
                setAnswer(null);
                setSources([]);
              }}
            >
              <span className="inline-flex items-center justify-center gap-1.5">
                <Icon className="h-3.5 w-3.5" /> {item.label}
              </span>
            </button>
          );
        })}
      </div>

      <p className="mt-2.5 text-[11px] leading-5 text-slate-500">{info.hint}</p>

      <form className="mt-4 flex flex-col gap-3" onSubmit={onAsk}>
        <textarea
          className="field min-h-[92px] resize-y"
          placeholder={info.placeholder}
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
              <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">From your notes</p>
              <ul className="mt-2 flex flex-col gap-1.5">
                {sources.slice(0, 3).map((source, index) => (
                  <li key={`${index}-${source.slice(0, 24)}`} className="text-xs leading-5 text-slate-400">
                    <span className="mr-1.5 text-violet-300/70">{mode === "notes" ? `${index + 1}.` : "•"}</span>
                    {source.length > 180 ? `${source.slice(0, 177)}…` : source}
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
