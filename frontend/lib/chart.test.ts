import { describe, expect, it } from "vitest";

import { NO_CHART, type ChartSpec } from "./api";
import { buildChart } from "./chart";

const COLUMNS = ["product", "total_vendas"];
const ROWS = [
  ["Notebook", 1500.5],
  ["Mouse", 320],
];

describe("buildChart", () => {
  it.each([
    ["bar", "Gráfico de barras: total_vendas por product"],
    ["line", "Gráfico de linha: total_vendas por product"],
    ["pie", "Gráfico de pizza: total_vendas por product"],
  ] as const)("monta o gráfico %s com dados e rótulo acessível", (chartType, label) => {
    const spec: ChartSpec = { chart_type: chartType, x: "product", y: "total_vendas" };

    expect(buildChart(spec, COLUMNS, ROWS)).toEqual({
      type: chartType,
      x: "product",
      y: "total_vendas",
      label,
      data: [
        { x: "Notebook", y: 1500.5 },
        { x: "Mouse", y: 320 },
      ],
    });
  });

  it("não monta gráfico para none", () => {
    expect(buildChart(NO_CHART, COLUMNS, ROWS)).toBeNull();
  });

  it.each([
    ["x", { chart_type: "bar", x: "produto", y: "total_vendas" }],
    ["y", { chart_type: "bar", x: "product", y: "total" }],
  ] as const)("não monta gráfico quando a coluna %s não existe", (_eixo, spec) => {
    expect(buildChart(spec, COLUMNS, ROWS)).toBeNull();
  });

  it("não monta gráfico sem linhas", () => {
    const spec: ChartSpec = { chart_type: "bar", x: "product", y: "total_vendas" };

    expect(buildChart(spec, COLUMNS, [])).toBeNull();
  });

  it("não monta gráfico quando y não tem nenhum número", () => {
    const spec: ChartSpec = { chart_type: "bar", x: "product", y: "total_vendas" };

    expect(buildChart(spec, COLUMNS, [["Notebook", null], ["Mouse", "muito"]])).toBeNull();
  });

  it("mantém y nulo como lacuna em barra e linha", () => {
    const spec: ChartSpec = { chart_type: "line", x: "mes", y: "total" };

    const chart = buildChart(spec, ["mes", "total"], [["2025-01", null], ["2025-02", 10]]);

    expect(chart?.data).toEqual([
      { x: "2025-01", y: null },
      { x: "2025-02", y: 10 },
    ]);
  });

  it("tira da pizza as fatias com y nulo", () => {
    const spec: ChartSpec = { chart_type: "pie", x: "state", y: "total" };

    const chart = buildChart(spec, ["state", "total"], [["SP", null], ["RJ", 5]]);

    expect(chart?.data).toEqual([{ x: "RJ", y: 5 }]);
  });

  it("converte x nulo ou booleano em texto", () => {
    const spec: ChartSpec = { chart_type: "bar", x: "ativo", y: "total" };

    const chart = buildChart(spec, ["ativo", "total"], [[true, 3], [null, 1]]);

    expect(chart?.data.map((point) => point.x)).toEqual(["true", "NULL"]);
  });
});
