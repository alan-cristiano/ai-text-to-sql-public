"use client";

import useSWR from "swr";

import { fetchHealth } from "@/lib/api";

export function ApiStatus() {
  const { error, isLoading } = useSWR("api-health", fetchHealth);

  const label = error ? "API indisponível" : isLoading ? "Verificando API…" : "API ok";

  return (
    <p role="status" className="text-lg font-medium">
      {label}
    </p>
  );
}
