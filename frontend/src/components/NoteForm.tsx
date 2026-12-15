import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { createNote } from "../api/client";
import { createNoteInputSchema, type CreateNoteInput } from "../types";
import { newRequestKey } from "../utils/requestKey";

interface MutationInput {
  input: CreateNoteInput;
  key: string;
}

export function NoteForm() {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [requestKey, setRequestKey] = useState(() => newRequestKey());
  const [error, setError] = useState("");

  const mutation = useMutation({
    mutationFn: ({ input, key }: MutationInput) => createNote(input, key),
    onSuccess: async () => {
      setTitle("");
      setContent("");
      setRequestKey(newRequestKey());
      setError("");
      await queryClient.invalidateQueries({ queryKey: ["notes"] });
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : "Could not create note");
    },
  });

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    const parsed = createNoteInputSchema.safeParse({
      title: title.trim() || null,
      content: content.trim(),
      source_type: "text",
    });

    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Invalid note");
      return;
    }

    mutation.mutate({ input: parsed.data, key: requestKey });
  }

  return (
    <section className="panel">
      <h2 className="text-xl font-semibold text-slate-100">New note</h2>
      <p className="mt-2 text-sm text-slate-400">
        Paste a meeting note or transcript. PulseAI will summarize it in the background.
      </p>

      <form className="mt-5 flex flex-col gap-4" onSubmit={handleSubmit}>
        <div>
          <label className="label" htmlFor="title">
            Title
          </label>
          <input
            id="title"
            className="field"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Optional title"
            maxLength={200}
          />
        </div>

        <div>
          <label className="label" htmlFor="content">
            Content
          </label>
          <textarea
            id="content"
            className="field min-h-[170px] resize-y"
            value={content}
            onChange={(event) => setContent(event.target.value)}
            placeholder="Paste meeting notes or a transcript"
            maxLength={20000}
          />
        </div>

        {error && <p className="error-box">{error}</p>}

        <button className="btn-primary" type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving..." : "Create note"}
        </button>
      </form>
    </section>
  );
}
