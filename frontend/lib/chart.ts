import type { CellValue, ChartSpec } from "@/lib/api";

export type ChartPoint = { x: string | number; y: number | null };

export type ChartView = {
  type: "bar" | "line" | "pie";
  x: string;
  y: string;
  label: string;
  data: ChartPoint[];
};

const TYPE_NAMES: Record<ChartView["type"], string> = {
  bar: "barras",
  line: "linha",
  pie: "pizza",
};

export function buildChart(
  spec: ChartSpec,
  columns: string[],
  rows: CellValue[][],
): ChartView | null {
  if (spec.chart_type === "none" || spec.x === null || spec.y === null)
    return null;
  const xIndex = columns.indexOf(spec.x);
  const yIndex = columns.indexOf(spec.y);
  if (xIndex === -1 || yIndex === -1) return null;

  const points = rows.map((row) => ({
    x: toLabel(row[xIndex]),
    y: toNumber(row[yIndex]),
  }));
  const data =
    spec.chart_type === "pie"
      ? points.filter((point) => point.y !== null)
      : points;
  if (!data.some((point) => point.y !== null)) return null;

  return {
    type: spec.chart_type,
    x: spec.x,
    y: spec.y,
    label: `Gráfico de ${TYPE_NAMES[spec.chart_type]}: ${spec.y} por ${spec.x}`,
    data,
  };
}

function toLabel(value: CellValue): string | number {
  if (value === null) return "NULL";
  return typeof value === "boolean" ? String(value) : value;
}

function toNumber(value: CellValue): number | null {
  return typeof value === "number" ? value : null;
}
