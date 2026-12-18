type ExplanationProps = {
  text: string;
  streaming: boolean;
};

export function Explanation({ text, streaming }: ExplanationProps) {
  return (
    <section
      aria-labelledby="explanation-heading"
      aria-busy={streaming}
      className="flex flex-col gap-2"
    >
      <h2
        id="explanation-heading"
        className="text-sm font-medium text-zinc-600 dark:text-zinc-400"
      >
        Explicação
      </h2>
      <p className="leading-relaxed">
        {text}
        {streaming && (
          <span
            aria-hidden="true"
            className="ml-0.5 inline-block h-4 w-2 animate-pulse bg-zinc-400 align-middle"
          />
        )}
      </p>
    </section>
  );
}
