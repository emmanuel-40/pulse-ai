import { ArrowLeft, ArrowRight, LayoutDashboard, Mic, NotebookPen, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiStatus } from "./components/ApiStatus";
import { AskNotesPanel } from "./components/AskNotesPanel";
import { NoteForm } from "./components/NoteForm";
import { NoteList } from "./components/NoteList";

type View = "workspace" | "notes";

function viewFromHash(): View {
  return window.location.hash === "#/notes" ? "notes" : "workspace";
}

function useView() {
  const [view, setViewState] = useState<View>(viewFromHash);

  useEffect(() => {
    const sync = () => setViewState(viewFromHash());
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  const setView = (next: View) => {
    window.location.hash = next === "notes" ? "#/notes" : "#/workspace";
    setViewState(next);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  return [view, setView] as const;
}

function Workspace({ onViewAll }: { onViewAll: () => void }) {
  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6 sm:py-14">
      <div className="max-w-2xl">
        <div className="flex items-center gap-2">
          <span className="eyebrow">Your thinking space</span>
          <span className="h-px w-8 bg-violet-400/40" />
        </div>
        <h1 className="mt-4 text-3xl font-semibold leading-tight tracking-tight text-white sm:text-[42px]">
          Notes that become <span className="text-violet-300">useful</span> on their own.
        </h1>
        <p className="muted mt-4 max-w-xl text-base">
          Write a note, speak it, or drop in a document. PulseAI turns what you capture into clear summaries,
          action items, and answers from everything you have saved.
        </p>
        <div className="mt-6 flex flex-wrap gap-2">
          <span className="chip flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-violet-300" /> Automatic summaries
          </span>
          <span className="chip">Action item extraction</span>
          <span className="chip">Search across notes</span>
          <span className="chip flex items-center gap-1.5">
            <Mic className="h-3.5 w-3.5 text-violet-300" /> Voice notes
          </span>
        </div>
      </div>

      <div className="mt-10 grid gap-5 lg:grid-cols-[minmax(300px,0.9fr)_minmax(340px,1.1fr)]">
        <div className="flex flex-col gap-5">
          <NoteForm />
          <AskNotesPanel />
        </div>
        <NoteList variant="dashboard" onViewAll={onViewAll} />
      </div>

      <div className="mt-8 flex items-center gap-2 text-xs text-slate-500">
        <ShieldCheck className="h-4 w-4 text-emerald-400/70" />
        Notes are processed in the background. Nothing leaves your local setup unless you add an API key.
      </div>
    </main>
  );
}

function NotesPage({ onBack }: { onBack: () => void }) {
  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6 sm:py-12">
      <button className="btn-ghost mb-6" type="button" onClick={onBack}>
        <ArrowLeft className="h-4 w-4" /> Back to workspace
      </button>

      <div className="mb-8 max-w-2xl">
        <span className="eyebrow">Your library</span>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight text-white sm:text-4xl">All notes</h1>
        <p className="muted mt-3">
          Every note you have saved, newest first. Open any note to read the full text and its analysis.
        </p>
      </div>

      <NoteList variant="full" />
    </main>
  );
}

export default function App() {
  const [view, setView] = useView();

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-white/[0.06] bg-[#080a10]/85 backdrop-blur-xl">
        <div className="mx-auto flex h-16 w-full max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
          <button
            className="flex items-center gap-2.5"
            type="button"
            onClick={() => setView("workspace")}
          >
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-violet-500 to-indigo-600 shadow-lg shadow-violet-950/50">
              <Sparkles className="h-4 w-4 text-white" />
            </span>
            <span className="text-sm font-semibold tracking-tight text-white">
              Pulse<span className="text-violet-300">AI</span>
            </span>
          </button>

          <nav className="flex items-center gap-1 rounded-xl border border-white/[0.06] bg-white/[0.02] p-1">
            <button
              className={`nav-link ${view === "workspace" ? "nav-link-active" : ""}`}
              type="button"
              onClick={() => setView("workspace")}
            >
              <LayoutDashboard className="h-4 w-4" />
              <span className="hidden sm:inline">Workspace</span>
            </button>
            <button
              className={`nav-link ${view === "notes" ? "nav-link-active" : ""}`}
              type="button"
              onClick={() => setView("notes")}
            >
              <NotebookPen className="h-4 w-4" />
              <span className="hidden sm:inline">All notes</span>
            </button>
          </nav>

          <ApiStatus />
        </div>
      </header>

      {view === "workspace" ? (
        <Workspace onViewAll={() => setView("notes")} />
      ) : (
        <NotesPage onBack={() => setView("workspace")} />
      )}

      <footer className="border-t border-white/[0.05] py-8 text-center text-xs text-slate-600">
        PulseAI · built for focused teams
        {view === "workspace" && (
          <button className="btn-ghost ml-2" type="button" onClick={() => setView("notes")}>
            Browse all notes <ArrowRight className="h-3.5 w-3.5" />
          </button>
        )}
      </footer>
    </div>
  );
}
