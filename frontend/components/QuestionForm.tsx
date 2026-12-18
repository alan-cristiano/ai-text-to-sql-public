"use client";

import { useState, type FormEvent } from "react";

import { canSubmit, MAX_QUESTION_LENGTH } from "@/lib/api";

type QuestionFormProps = {
  pending: boolean;
  locked: boolean;
  onSubmit: (question: string) => void;
};

export function QuestionForm({
  pending,
  locked,
  onSubmit,
}: QuestionFormProps) {
  const [question, setQuestion] = useState("");
  const enabled = !locked && canSubmit(question, pending);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (enabled) onSubmit(question);
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-2">
      <label htmlFor="question" className="text-sm font-medium">
        Pergunta sobre os dados de vendas
      </label>
      <div className="flex flex-col gap-2 sm:flex-row">
        <input
          id="question"
          name="question"
          type="text"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          maxLength={MAX_QUESTION_LENGTH}
          placeholder="Ex.: Quais estados têm mais clientes?"
          autoComplete="off"
          className="flex-1 rounded border border-zinc-300 bg-transparent px-3 py-2 focus:outline-2 focus:outline-offset-2 focus:outline-zinc-900 dark:border-zinc-700 dark:focus:outline-zinc-100"
        />
        <button
          type="submit"
          disabled={!enabled}
          className="rounded bg-zinc-900 px-4 py-2 font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-zinc-100 dark:text-zinc-900"
        >
          {pending ? "Gerando…" : "Perguntar"}
        </button>
      </div>
    </form>
  );
}
