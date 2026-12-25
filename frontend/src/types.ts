import { z } from "zod";

export const healthSchema = z.object({
  status: z.string(),
  service: z.string(),
  env: z.string(),
});
export type Health = z.infer<typeof healthSchema>;

export const authUserSchema = z.object({
  id: z.string().uuid(),
  email: z.string().email(),
  created_at: z.string(),
  is_email_verified: z.boolean().optional().default(true),
});
export type AuthUser = z.infer<typeof authUserSchema>;

export const messageSchema = z.object({ message: z.string() });
export type MessageOut = z.infer<typeof messageSchema>;

export const noteStatusSchema = z.enum(["pending", "processing", "completed", "failed"]);
export type NoteStatus = z.infer<typeof noteStatusSchema>;

export const noteSchema = z.object({
  id: z.string().uuid(),
  title: z.string().nullable(),
  source_type: z.enum(["text", "audio", "file"]),
  content: z.string(),
  status: noteStatusSchema,
  created_at: z.string(),
  updated_at: z.string(),
  summary: z.string().nullable().default(null),
  action_items: z.array(z.string()).default([]),
  keywords: z.array(z.string()).default([]),
  category: z.string().nullable().default(null),
});
export type Note = z.infer<typeof noteSchema>;

export const notesSchema = z.array(noteSchema);

export const createNoteInputSchema = z.object({
  title: z.string().trim().max(200, "Title is too long. Please use 200 characters or less.").nullable(),
  content: z
    .string()
    .trim()
    .min(1, "Please write a note before saving.")
    .max(20000, "This note is too long. Please shorten it."),
  source_type: z.enum(["text", "audio", "file"]),
});
export type CreateNoteInput = z.infer<typeof createNoteInputSchema>;

export const attachmentExtractSchema = z.object({
  filename: z.string(),
  text: z.string(),
  char_count: z.number().int(),
  truncated: z.boolean(),
  kind: z.enum(["text", "pdf", "docx"]),
});
export type AttachmentExtract = z.infer<typeof attachmentExtractSchema>;

export const transcribeResponseSchema = z.object({
  text: z.string(),
  filename: z.string(),
});
export type TranscribeResponse = z.infer<typeof transcribeResponseSchema>;

export const transcribeJobResponseSchema = z.object({
  job_id: z.string(),
  status: z.string(),
  filename: z.string(),
});
export type TranscribeJobResponse = z.infer<typeof transcribeJobResponseSchema>;

export const transcribeStatusResponseSchema = z.object({
  job_id: z.string(),
  status: z.string(),
  filename: z.string(),
  text: z.string().nullable().optional(),
  error: z.string().nullable().optional(),
});
export type TranscribeStatusResponse = z.infer<typeof transcribeStatusResponseSchema>;

export const ragChunkSchema = z.object({
  note_id: z.string().uuid(),
  chunk_index: z.number().int(),
  content: z.string(),
  score: z.number(),
});
export type RagChunk = z.infer<typeof ragChunkSchema>;

export const ragAskResponseSchema = z.object({
  question: z.string(),
  answer: z.string(),
  provider: z.string(),
  model: z.string().nullable().optional(),
  sources: z.array(ragChunkSchema),
});
export type RagAskResponse = z.infer<typeof ragAskResponseSchema>;

export const ragJobStatusSchema = z.enum(["pending", "processing", "completed", "failed"]);
export type RagJobStatus = z.infer<typeof ragJobStatusSchema>;

export const ragReindexResponseSchema = z.object({
  job_id: z.string().uuid(),
  status: ragJobStatusSchema,
  scanned_notes: z.number().int(),
  indexed_notes: z.number().int(),
  chunks_written: z.number().int(),
  rag_enabled: z.boolean(),
});
export type RagReindexResponse = z.infer<typeof ragReindexResponseSchema>;

export const agentRunResponseSchema = z.object({
  request: z.string(),
  answer: z.string(),
  provider: z.string(),
  model: z.string().nullable().optional(),
  tool_used: z.string(),
  tools_used: z.array(z.string()).optional(),
  sources: z.array(z.string()),
});
export type AgentRunResponse = z.infer<typeof agentRunResponseSchema>;
