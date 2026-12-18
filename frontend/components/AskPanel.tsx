"use client";

import { useReducer } from "react";

import { useSessionCosts } from "@/components/CostBadge";
import { Explanation } from "@/components/Explanation";
import { QuestionForm } from "@/components/QuestionForm";
import { ResultChart } from "@/components/ResultChart";
import { ResultTable } from "@/components/ResultTable";
import { SqlView } from "@/components/SqlView";
import { AskError, askStream, errorMessage } from "@/lib/api";
import { askReducer, INITIAL_ASK_STATE } from "@/lib/askState";
import { isLimitReached } from "@/lib/costs";
import { getSessionId } from "@/lib/session";

export function AskPanel() {
  const [state, dispatch] = useReducer(askReducer, INITIAL_ASK_STATE);
  const pending = state.status === "streaming";
  const { data: costs, mutate: refreshCosts } = useSessionCosts();
  const locked =
    state.error === "session_limit" ||
    (costs !== undefined && isLimitReached(costs));

  async function ask(question: string) {
    dispatch({ type: "start" });
    try {
      for await (const event of askStream(
        question,
        getSessionId(window.localStorage),
      )) {
        dispatch(event);
        if (event.type === "usage") void refreshCosts();
      }
    } catch (error) {
      const code = error instanceof AskError ? error.code : "internal";
      dispatch({ type: "error", code, message: String(error) });
      if (code === "session_limit") void refreshCosts();
    } finally {
      dispatch({ type: "done" });
    }
  }

  return (
    <div className="flex w-full flex-col gap-6">
      <QuestionForm
        pending={pending}
        locked={locked}
        onSubmit={(question) => void ask(question)}
      />

      <div aria-live="polite">
        {pending && state.sql === null && (
          <p
            role="status"
            className="text-sm text-zinc-600 dark:text-zinc-400"
          >
            Gerando e executando o SQL…
          </p>
        )}
        {state.error && (
          <p
            role="alert"
            className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-200"
          >
            {errorMessage(state.error)}
          </p>
        )}
      </div>

      {state.sql !== null && (
        <div className="flex flex-col gap-6">
          <SqlView sql={state.sql} />
          {(state.explanation || (pending && state.result)) && (
            <Explanation text={state.explanation} streaming={pending} />
          )}
          {state.result && (
            <>
              <ResultChart
                chart={state.chart}
                columns={state.result.columns}
                rows={state.result.rows}
              />
              <ResultTable
                columns={state.result.columns}
                rows={state.result.rows}
                truncated={state.result.truncated}
              />
            </>
          )}
        </div>
      )}
    </div>
  );
}
