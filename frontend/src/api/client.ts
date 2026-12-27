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
  transcribeJobResponseSchema,
  transcribeStatusResponseSchema,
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

/*
 * An empty VITE_API_URL means same-origin (nginx proxies /api in the kind setup).
 * Set VITE_API_URL in the environment to override the hosted demo API.
 */
const DEFAULT_HOSTED_API_URL = "https://pulse-ai-3c4l.onrender.com";
const API_URL =
  import.meta.env.VITE_API_URL ??
  (import.meta.env.DEV ? "http://127.0.0.1:8000" : DEFAULT_HOSTED_API_URL);

function friendlyStatus(status: number): string {
  if (status === 400) return "That request could not be processed. Please check what you entered.";
  if (status === 401) return "Please sign in again to continue.";
  if (status === 403) return "You do not have access to this.";
  if (status === 404) return "We could not find what you were looking for.";
  if (status === 408 || status === 504) return "That took too long. Please try again.";
  if (status === 413) return "That file is too large. Please upload a smaller file.";
  if (status === 429) return "You are sending requests too quickly. Please try again shortly.";
  if (status === 502 || status === 503) {
    return "PulseAI is temporarily unavailable. Please try again in a moment.";
  }
  if (status >= 500) return "Something went wrong on our side. Please try again in a moment.";
  return `HTTP ${status}`;
}

function friendlyValidationMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;

  const first = detail[0] as { loc?: unknown; msg?: unknown; type?: unknown } | undefined;
  const loc = Array.isArray(first?.loc) ? first.loc.map(String) : [];
  const field = loc[loc.length - 1] ?? "";
  const type = typeof first?.type === "string" ? first.type : "";
  const msg = typeof first?.msg === "string" ? first.msg.toLowerCase() : "";

  if (type === "string_too_short" || msg.includes("at least 1 character")) {
    if (field === "question" || field === "request") return "Please type a question first.";
    if (field === "content") return "Please write a note before saving.";
    if (field === "password" || field === "new_password") return "Please enter a longer password.";
    if (field === "code") return "Please enter the full 6-digit code.";
    return "Please fill in the required field.";
  }
  if (type === "string_too_long" || msg.includes("at most")) {
    if (field === "question" || field === "request") return "That question is too long. Please make it shorter.";
    if (field === "content") return "This note is too long. Please shorten it.";
    if (field === "title") return "The title is too long. Please use a shorter title.";
    return "That text is too long. Please shorten it.";
  }
  if (field === "email" || msg.includes("valid email")) return "Please enter a valid email address.";
  return null;
}

async function errorDetail(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  const friendly = friendlyValidationMessage(body?.detail);
  if (friendly) return friendly;
  return typeof body?.detail === "string" ? body.detail : friendlyStatus(response.status);
}

async function parseResponse<T>(response: Response, schema: z.ZodType<T>): Promise<T> {
  if (!response.ok) {
    throw new Error(await errorDetail(response));
  }
  try {
    return schema.parse(await response.json());
  } catch {
    throw new Error("PulseAI returned an unexpected response. Please try again.");
  }
}

const UNREACHABLE_MESSAGE =
  "Could not reach PulseAI. Please check your connection and try again.";

async function rawRequest(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<Response> {
  const { timeoutMs = 90000, ...rest } = init || {};
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${API_URL}${path}`, {
      credentials: "include",
      ...rest,
      signal: rest.signal ?? controller.signal,
      headers: {
        ...(rest?.headers || {}),
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error("That took too long. Please try again.");
    }
    throw new Error(UNREACHABLE_MESSAGE);
  } finally {
    window.clearTimeout(timer);
  }
}

let refreshPromise: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const res = await rawRequest("/api/auth/refresh", { method: "POST" });
      if (res.ok) return true;
      /*
       * Another tab may have rotated this same refresh token a moment ago:
       * its response already installed the replacement cookie, so one retry
       * picks that cookie up instead of bouncing the user to the login screen.
       */
      if (res.status !== 401) return false;
      await new Promise((resolve) => setTimeout(resolve, 300));
      const retry = await rawRequest("/api/auth/refresh", { method: "POST" });
      return retry.ok;
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

async function request(path: string, init?: RequestInit & { timeoutMs?: number }, retry = true): Promise<Response> {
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
    throw new Error(await errorDetail(response));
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

export async function transcribeAudio(file: Blob, language?: string): Promise<TranscribeResponse> {
  const formData = new FormData();
  const name = file instanceof File && file.name ? file.name : "voice-note.webm";
  formData.append("file", file, name);
  if (language) formData.append("language", language);
  const response = await request("/api/notes/transcribe", { method: "POST", body: formData, timeoutMs: 300000 });
  const job = await parseResponse(response, transcribeJobResponseSchema);

  const started = Date.now();
  while (Date.now() - started < 300000) {
    const statusRes = await request(`/api/notes/transcribe/${encodeURIComponent(job.job_id)}`, { timeoutMs: 30000 });
    const status = await parseResponse(statusRes, transcribeStatusResponseSchema);
    if (status.status === "completed" && status.text) {
      return { text: status.text, filename: status.filename };
    }
    if (status.status === "failed") {
      throw new Error(status.error || "Could not transcribe that audio. Please try again.");
    }
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }

  throw new Error("Transcription is taking longer than expected. Please try again with a shorter audio file.");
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
    throw new Error(await errorDetail(response));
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