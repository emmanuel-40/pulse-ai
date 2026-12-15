import { ApiStatus } from "./components/ApiStatus";
import { NoteForm } from "./components/NoteForm";
import { NoteList } from "./components/NoteList";

export default function App() {
  return (
    <main className="min-h-screen px-4 py-10">
      <div className="mx-auto w-full max-w-6xl">
        <header className="mb-6">
          <p className="eyebrow">PulseAI</p>
          <h1 className="mt-2 text-3xl font-bold text-slate-50 sm:text-4xl">
            AI meeting and voice-note assistant
          </h1>
          <p className="mt-3 max-w-2xl text-sm text-slate-400 sm:text-base">
            Create a note, then watch the API cache and invalidate it safely.
          </p>
          <div className="mt-4">
            <ApiStatus />
          </div>
        </header>

        <div className="grid gap-5 lg:grid-cols-[minmax(280px,0.85fr)_minmax(320px,1.15fr)]">
          <NoteForm />
          <NoteList />
        </div>

        <p className="mt-6 text-xs text-slate-500">
          Next milestones: worker pipeline, Kafka events, classification, RAG, and text-to-speech.
        </p>
      </div>
    </main>
  );
}
