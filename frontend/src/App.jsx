import { useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

export default function App() {
  const [health, setHealth] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    async function loadHealth() {
      try {
        const res = await fetch(`${API_URL}/healthz`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setHealth(data);
      } catch (err) {
        setError(err.message || "Could not reach API");
      }
    }
    loadHealth();
  }, []);

  return (
    <main className="page">
      <div className="card">
        <p className="eyebrow">PulseAI</p>
        <h1>AI meeting and voice-note assistant</h1>
        <p className="muted">
          Milestone 1: frontend connected to FastAPI health endpoint.
        </p>

        <div className="status">
          <span className="label">API status</span>
          {health ? (
            <pre>{JSON.stringify(health, null, 2)}</pre>
          ) : error ? (
            <p className="error">Not connected: {error}</p>
          ) : (
            <p>Checking...</p>
          )}
        </div>

        <p className="muted small">
          Next milestones will add upload, transcription, classification, RAG, agent chat, and text-to-speech.
        </p>
      </div>
    </main>
  );
}
