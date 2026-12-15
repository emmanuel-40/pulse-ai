import type { z } from "zod";

import {
  healthSchema,
  noteSchema,
  notesSchema,
  type CreateNoteInput,
  type Health,
  type Note,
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

export async function fetchNotes(): Promise<Note[]> {
  const response = await fetch(`${API_URL}/api/notes?limit=20`);
  return parseResponse(response, notesSchema);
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
