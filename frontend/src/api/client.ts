import type { z } from "zod";

import {
  agentRunResponseSchema,
  attachmentExtractSchema,
  authUserSchema,
  healthSchema,
  messageSchema,
  noteSchema,
  notesSchema,
  ragAskResponseSchema,
  ragReindexResponseSchema,
  transcribeResponseSchema,
  type AgentRunResponse,
  type AttachmentExtract,
  type AuthUser,
  type CreateNoteInput,
  type Health,
  type MessageOut,
  type Note,
  type RagAskResponse,
  type RagReindexResponse,
  type TranscribeResponse,
} from "../types";

// An empty VITE_API_URL means same-origin (nginx proxies /api in the kind setup).
const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

function friendlyStatus(status: number): string {
  if (status === 413) return "That file is too large. Please upload a smaller file.";
  if (status === 429) return "You are sending requests too quickly. Please try again shortly.";
  if (status >= 500) return "Something went wrong on our side. Please try again.";
  return `HTTP ${status}`;
}

async function parseResponse<T>(response: Response, schema: z.ZodType<T>): Promise<T> {
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : friendlyStatus(response.status));
  }
  return schema.parse(await response.json());
}

async function rawRequest(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`${API_URL}${path}`, {
    credentials: "include",
    ...init,
    headers: {
      ...(init?.headers || {}),
    },
  });
}

let refreshPromise: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const res = await rawRequest("/api/auth/refresh", { method: "POST" });
      return res.ok;
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

async function request(path: string, init?: RequestInit, retry = true): Promise<Response> {
  const response = await rawRequest(path, init);
  if (response.status !== 401 || !retry) return response;
  // Don't refresh for auth endpoints themselves.
  if (path.startsWith("/api/auth/login") || path.startsWith("/api/auth/register") || path.startsWith("/api/auth/verify-email") || path.startsWith("/api/auth/resend-verification") || path.startsWith("/api/auth/forgot-password") || path.startsWith("/api/auth/reset-password") || path.startsWith("/api/auth/refresh") || path.startsWith("/api/auth/logout")) {
    return response;
  }
  const refreshed = await tryRefresh();
  if (!refreshed) return response;
  return rawRequest(path, init);
}

export async function fetchHealth(): Promise<Health> {
  const response = await rawRequest("/healthz");
  return parseResponse(response, healthSchema);
}

export async function register(email: string, password: string): Promise<MessageOut> {
  const response = await request("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  }, false);
  return parseResponse(response, messageSchema);
}

export async function verifyEmail(email: string, code: string): Promise<AuthUser> {
  const response = await request("/api/auth/verify-email", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, code }),
  }, false);
  return parseResponse(response, authUserSchema);
}

export async function resendVerification(email: string): Promise<MessageOut> {
  const response = await request("/api/auth/resend-verification", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  }, false);
  return parseResponse(response, messageSchema);
}

export async function login(email: string, password: string): Promise<AuthUser> {
  const response = await request("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  }, false);
  return parseResponse(response, authUserSchema);
}

export async function forgotPassword(email: string): Promise<MessageOut> {
  const response = await request("/api/auth/forgot-password", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  }, false);
  return parseResponse(response, messageSchema);
}

export async function resetPassword(email: string, code: string, newPassword: string): Promise<MessageOut> {
  const response = await request("/api/auth/reset-password", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, code, new_password: newPassword }),
  }, false);
  return parseResponse(response, messageSchema);
}

export async function logout(): Promise<void> {
  const response = await request("/api/auth/logout", { method: "POST" }, false);
  if (!response.ok && response.status !== 204) {
    throw new Error(`HTTP ${response.status}`);
  }
}

export async function me(): Promise<AuthUser | null> {
  const response = await request("/api/auth/me");
  if (response.status === 401) return null;
  return parseResponse(response, authUserSchema);
}

export async function fetchNotes(limit = 20, offset = 0): Promise<Note[]> {
  const response = await request(`/api/notes?limit=${limit}&offset=${offset}`);
  return parseResponse(response, notesSchema);
}

export async function extractAttachment(file: File): Promise<AttachmentExtract> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await request("/api/attachments/extract", { method: "POST", body: formData });
  return parseResponse(response, attachmentExtractSchema);
}

export async function transcribeAudio(file: Blob): Promise<TranscribeResponse> {
  const formData = new FormData();
  const name = file instanceof File && file.name ? file.name : "voice-note.webm";
  formData.append("file", file, name);
  const response = await request("/api/notes/transcribe", { method: "POST", body: formData });
  return parseResponse(response, transcribeResponseSchema);
}

export async function createNote(input: CreateNoteInput, idempotencyKey: string): Promise<Note> {
  const response = await request("/api/notes", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(input),
  });
  return parseResponse(response, noteSchema);
}

export async function deleteNote(id: string): Promise<void> {
  const response = await request(`/api/notes/${id}`, { method: "DELETE" });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `HTTP ${response.status}`);
  }
}

export async function askNotes(question: string): Promise<RagAskResponse> {
  const response = await request("/api/rag/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, limit: 4 }),
  });
  return parseResponse(response, ragAskResponseSchema);
}

export async function reindexNotes(): Promise<RagReindexResponse> {
  const response = await request("/api/rag/reindex", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limit: 200 }),
  });
  return parseResponse(response, ragReindexResponseSchema);
}

export async function getReindexJob(jobId: string): Promise<RagReindexResponse> {
  const response = await request(`/api/rag/reindex/${jobId}`);
  return parseResponse(response, ragReindexResponseSchema);
}

export async function runAgent(requestText: string): Promise<AgentRunResponse> {
  const response = await request("/api/agent/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ request: requestText, max_sources: 3 }),
  });
  return parseResponse(response, agentRunResponseSchema);
}