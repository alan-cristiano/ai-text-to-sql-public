import type { SessionCosts } from "@/lib/api";

const spentFormat = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 4,
  maximumFractionDigits: 4,
});
const limitFormat = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "USD",
});

export function costLabel(costs: SessionCosts): string {
  const label = `Gasto: ${spentFormat.format(costs.totalCost)} de ${limitFormat.format(costs.limit)}`;
  return isLimitReached(costs)
    ? `${label} · limite da sessão atingido`
    : label;
}

export function isLimitReached({ totalCost, limit }: SessionCosts): boolean {
  return totalCost >= limit;
}
