import { z } from "zod";

export const healthSchema = z.object({
  status: z.string(),
  service: z.string(),
  env: z.string(),
});
export type Health = z.infer<typeof healthSchema>;

export const noteStatusSchema = z.enum(["pending", "processing", "completed", "failed"]);
export type NoteStatus = z.infer<typeof noteStatusSchema>;

export const noteSchema = z.object({
  id: z.string().uuid(),
  title: z.string().nullable(),
  source_type: z.enum(["text", "audio"]),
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
  title: z.string().trim().max(200).nullable(),
  content: z.string().trim().min(1).max(20000),
  source_type: z.enum(["text", "audio"]),
});
export type CreateNoteInput = z.infer<typeof createNoteInputSchema>;
