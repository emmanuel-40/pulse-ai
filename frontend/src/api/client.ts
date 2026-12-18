import type { z } from "zod";

import {
  agentRunResponseSchema,
  attachmentExtractSchema,
  healthSchema,
  noteSchema,
  notesSchema,
  ragAskResponseSchema,
  ragReindexResponseSchema,
  type AgentRunResponse,
  type AttachmentExtract,
  type CreateNoteInput,
  type Health,
  type Note,
  type RagAskResponse,
  type RagReindexResponse,
} from "../types";

const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

async function parseResponse<T>(response: Response, schema: z.ZodType<T>): Promise<T> {
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `HTTP ${response.status}`);
  }

  return schema.parse(await response.json());
}

export async function fetchHealth(): Promise<Health> {
  const response = await fetch(`${API_URL}/healthz`);
  return parseResponse(response, healthSchema);
}

export async function fetchNotes(limit = 20, offset = 0): Promise<Note[]> {
  const response = await fetch(`${API_URL}/api/notes?limit=${limit}&offset=${offset}`);
  return parseResponse(response, notesSchema);
}

export async function extractAttachment(file: File): Promise<AttachmentExtract> {
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch(`${API_URL}/api/attachments/extract`, {
    method: "POST",
    body: formData,
  });

  return parseResponse(response, attachmentExtractSchema);
}

export async function createNote(input: CreateNoteInput, idempotencyKey: string): Promise<Note> {
  const response = await fetch(`${API_URL}/api/notes`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(input),
  });

  return parseResponse(response, noteSchema);
}

export async function deleteNote(id: string): Promise<void> {
  const response = await fetch(`${API_URL}/api/notes/${id}`, { method: "DELETE" });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `HTTP ${response.status}`);
  }
}

export async function askNotes(question: string): Promise<RagAskResponse> {
  const response = await fetch(`${API_URL}/api/rag/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, limit: 4 }),
  });

  return parseResponse(response, ragAskResponseSchema);
}

export async function reindexNotes(): Promise<RagReindexResponse> {
  const response = await fetch(`${API_URL}/api/rag/reindex`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limit: 200 }),
  });

  return parseResponse(response, ragReindexResponseSchema);
}

export async function getReindexJob(jobId: string): Promise<RagReindexResponse> {
  const response = await fetch(`${API_URL}/api/rag/reindex/${jobId}`);
  return parseResponse(response, ragReindexResponseSchema);
}

export async function runAgent(request: string): Promise<AgentRunResponse> {
  const response = await fetch(`${API_URL}/api/agent/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ request, max_sources: 3 }),
  });

  return parseResponse(response, agentRunResponseSchema);
}
