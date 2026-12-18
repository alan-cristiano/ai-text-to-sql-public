type SqlViewProps = { sql: string };

export function SqlView({ sql }: SqlViewProps) {
  return (
    <section aria-labelledby="sql-heading" className="flex flex-col gap-2">
      <h2 id="sql-heading" className="text-sm font-medium text-zinc-600 dark:text-zinc-400">
        SQL gerado
      </h2>
      <pre className="overflow-x-auto rounded bg-zinc-900 p-4 font-mono text-sm text-zinc-100">
        <code>{sql}</code>
      </pre>
    </section>
  );
}
