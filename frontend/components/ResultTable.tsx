import type { CellValue } from "@/lib/api";

type ResultTableProps = {
  columns: string[];
  rows: CellValue[][];
  truncated: boolean;
};

export function ResultTable({ columns, rows, truncated }: ResultTableProps) {
  return (
    <section aria-labelledby="result-heading" className="flex flex-col gap-2">
      <h2
        id="result-heading"
        className="text-sm font-medium text-zinc-600 dark:text-zinc-400"
      >
        Resultado ({rows.length} {rows.length === 1 ? "linha" : "linhas"})
      </h2>
      {truncated && (
        <p className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200">
          Resultado limitado às primeiras {rows.length} linhas. Refine a
          pergunta para ver dados mais específicos.
        </p>
      )}
      {rows.length === 0 ? (
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          A consulta não retornou nenhuma linha.
        </p>
      ) : (
        <div className="max-h-[32rem] overflow-auto rounded border border-zinc-200 dark:border-zinc-800">
          <table className="w-full border-collapse text-left text-sm">
            <thead className="sticky top-0 bg-zinc-100 dark:bg-zinc-900">
              <tr>
                {columns.map((column, index) => (
                  <th
                    key={`${index}-${column}`}
                    scope="col"
                    className="px-3 py-2 font-medium"
                  >
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rowIndex) => (
                <tr
                  key={rowIndex}
                  className="border-t border-zinc-200 dark:border-zinc-800"
                >
                  {row.map((value, cellIndex) => (
                    <td
                      key={cellIndex}
                      className={`px-3 py-2 ${typeof value === "number" ? "text-right tabular-nums" : ""}`}
                    >
                      {value === null ? (
                        <span className="text-zinc-400">NULL</span>
                      ) : (
                        String(value)
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
