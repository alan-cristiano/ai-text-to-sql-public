"use client";

import useSWR from "swr";

import { fetchSessionCosts } from "@/lib/api";
import { costLabel, isLimitReached } from "@/lib/costs";
import { getSessionId } from "@/lib/session";

export function useSessionCosts() {
  const key =
    typeof window === "undefined"
      ? null
      : ["session-costs", getSessionId(window.localStorage)];
  return useSWR(key, ([, sessionId]) => fetchSessionCosts(sessionId));
}

export function CostBadge() {
  const { data, error } = useSessionCosts();

  const reached = data !== undefined && isLimitReached(data);
  const label = data
    ? costLabel(data)
    : error
      ? "Gasto indisponível"
      : "Calculando gasto…";

  return (
    <p
      role="status"
      className={`rounded border px-3 py-1 text-sm ${
        reached
          ? "border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-200"
          : "border-zinc-300 text-zinc-700 dark:border-zinc-700 dark:text-zinc-300"
      }`}
    >
      {label}
    </p>
  );
}
