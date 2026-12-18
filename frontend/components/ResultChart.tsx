import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { CellValue, ChartSpec } from "@/lib/api";
import { buildChart, type ChartView } from "@/lib/chart";

type ResultChartProps = {
  chart: ChartSpec;
  columns: string[];
  rows: CellValue[][];
};

const PRIMARY = "#2563eb";
const PIE_COLORS = ["#2563eb", "#16a34a", "#d97706", "#dc2626", "#7c3aed", "#0891b2"];
const AXIS_TICK = { fill: "currentColor", fontSize: 12 };

export function ResultChart({ chart, columns, rows }: ResultChartProps) {
  const view = buildChart(chart, columns, rows);
  if (!view) return null;

  return (
    <section aria-labelledby="chart-heading" className="flex flex-col gap-2">
      <h2 id="chart-heading" className="text-sm font-medium text-zinc-600 dark:text-zinc-400">
        {view.label}
      </h2>
      <div
        role="img"
        aria-label={view.label}
        className="h-80 w-full rounded border border-zinc-200 p-2 text-zinc-600 dark:border-zinc-800 dark:text-zinc-400"
      >
        <ResponsiveContainer width="100%" height="100%">
          {renderChart(view)}
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function renderChart(view: ChartView) {
  if (view.type === "pie") {
    return (
      <PieChart>
        <Pie data={view.data} dataKey="y" nameKey="x" name={view.y} outerRadius="80%">
          {view.data.map((point, index) => (
            <Cell key={`${index}-${point.x}`} fill={PIE_COLORS[index % PIE_COLORS.length]} />
          ))}
        </Pie>
        <Tooltip />
        <Legend />
      </PieChart>
    );
  }

  const axes = [
    <CartesianGrid key="grid" strokeDasharray="3 3" strokeOpacity={0.3} />,
    <XAxis key="x" dataKey="x" tick={AXIS_TICK} />,
    <YAxis key="y" tick={AXIS_TICK} />,
    <Tooltip key="tooltip" />,
  ];

  if (view.type === "line") {
    return (
      <LineChart data={view.data}>
        {axes}
        <Line type="monotone" dataKey="y" name={view.y} stroke={PRIMARY} strokeWidth={2} />
      </LineChart>
    );
  }

  return (
    <BarChart data={view.data}>
      {axes}
      <Bar dataKey="y" name={view.y} fill={PRIMARY} />
    </BarChart>
  );
}
