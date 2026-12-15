import { useCallback, useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

function newIdempotencyKey() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function App() {
  const [health, setHealth] = useState(null);
  const [notes, setNotes] = useState([]);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey());
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const loadNotes = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await fetch(`${API_URL}/api/notes?limit=20`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setNotes(await res.json());
    } catch (err) {
      setError(err.message || "Could not load notes");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    async function loadHealth() {
      try {
        const res = await fetch(`${API_URL}/healthz`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        setHealth(await res.json());
      } catch (err) {
        setError(err.message || "Could not reach API");
      }
    }

    loadHealth();
    loadNotes();
  }, [loadNotes]);

  async function submitNote(event) {
    event.preventDefault();
    if (!content.trim()) {
      setError("Content is required");
      return;
    }

    setSubmitting(true);
    setError("");
    try {
      const res = await fetch(`${API_URL}/api/notes`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idemKey,
        },
        body: JSON.stringify({
          title: title.trim() || null,
          content: content.trim(),
          source_type: "text",
        }),
      });

      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }

      setTitle("");
      setContent("");
      setIdemKey(newIdempotencyKey());
      await loadNotes();
    } catch (err) {
      setError(err.message || "Could not create note");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="page">
      <header className="hero">
        <p className="eyebrow">PulseAI</p>
        <h1>AI meeting and voice-note assistant</h1>
        <p className="muted">
          Create a note, then watch the API cache and invalidate it safely.
        </p>
        <span className={`api-chip ${health ? "online" : ""}`}>
          {health ? `API ${health.status} / ${health.env}` : "API offline"}
        </span>
      </header>

      <section className="grid">
        <div className="card">
          <h2>New note</h2>
          <p className="muted small">Each request carries an idempotency key, so retries cannot create duplicates.</p>

          <form onSubmit={submitNote}>
            <label htmlFor="title">Title</label>
            <input
              id="title"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Optional title"
              maxLength={200}
            />

            <label htmlFor="content">Content</label>
            <textarea
              id="content"
              value={content}
              onChange={(event) => setContent(event.target.value)}
              placeholder="Paste meeting notes or a transcript"
              rows={7}
              maxLength={20000}
            />

            <button type="submit" disabled={submitting}>
              {submitting ? "Saving..." : "Create note"}
            </button>
          </form>

          <p className="key-line small">Request key: <code>{idemKey}</code></p>
        </div>

        <div className="card">
          <div className="card-head">
            <h2>Notes</h2>
            <button type="button" className="secondary" onClick={loadNotes} disabled={loading}>
              {loading ? "Loading..." : "Refresh"}
            </button>
          </div>

          {error && <p className="error">{error}</p>}

          {!error && notes.length === 0 && !loading && (
            <p className="muted">No notes yet. Create one on the left.</p>
          )}

          <div className="note-list">
            {notes.map((note) => (
              <article className="note" key={note.id}>
                <div className="note-head">
                  <strong>{note.title || "Untitled note"}</strong>
                  <span className={`badge ${note.status}`}>{note.status}</span>
                </div>
                <p className="note-content">{note.content}</p>
                <p className="muted tiny">
                  {note.source_type} / {new Date(note.created_at).toLocaleString()}
                </p>
                <code className="note-id">{note.id}</code>
              </article>
            ))}
          </div>
        </div>
      </section>

      <p className="muted tiny footer">
        Next milestones: worker pipeline, Kafka events, classification, RAG, and text-to-speech.
      </p>
    </main>
  );
}
