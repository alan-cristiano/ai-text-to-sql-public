import { describe, expect, it } from "vitest";

import { NO_CHART, type AskEvent } from "./api";
import { askReducer, INITIAL_ASK_STATE, type AskAction, type AskState } from "./askState";

function apply(actions: AskAction[], state: AskState = INITIAL_ASK_STATE): AskState {
  return actions.reduce(askReducer, state);
}

const SQL: AskEvent = { type: "sql", sql: "SELECT state, total FROM t" };
const ROWS: AskEvent = { type: "rows", columns: ["state", "total"], rows: [["SP", 48]], truncated: false };
const CHART: AskEvent = { type: "chart", chart: { chart_type: "bar", x: "state", y: "total" } };

describe("askReducer", () => {
  it("começa parado e sem resultado", () => {
    expect(INITIAL_ASK_STATE).toEqual({
      status: "idle",
      sql: null,
      result: null,
      chart: NO_CHART,
      explanation: "",
      error: null,
    });
  });

  it("start limpa a resposta anterior e passa a streaming", () => {
    const previous = apply([{ type: "start" }, SQL, ROWS, { type: "token", text: "Antiga." }, { type: "done" }]);

    const state = askReducer(previous, { type: "start" });

    expect(state).toEqual({ ...INITIAL_ASK_STATE, status: "streaming" });
  });

  it("preenche SQL, resultado e gráfico conforme os eventos chegam", () => {
    const state = apply([{ type: "start" }, SQL, ROWS, CHART]);

    expect(state.status).toBe("streaming");
    expect(state.sql).toBe("SELECT state, total FROM t");
    expect(state.result).toEqual({ columns: ["state", "total"], rows: [["SP", 48]], truncated: false });
    expect(state.chart).toEqual({ chart_type: "bar", x: "state", y: "total" });
  });

  it("acumula os tokens da explicação na ordem", () => {
    const state = apply([
      { type: "start" },
      SQL,
      ROWS,
      CHART,
      { type: "token", text: "SP " },
      { type: "token", text: "lidera " },
      { type: "token", text: "com 48." },
    ]);

    expect(state.explanation).toBe("SP lidera com 48.");
  });

  it("done encerra o streaming mantendo a resposta", () => {
    const state = apply([{ type: "start" }, SQL, ROWS, { type: "token", text: "Ok." }, { type: "done" }]);

    expect(state.status).toBe("done");
    expect(state.sql).toBe("SELECT state, total FROM t");
    expect(state.explanation).toBe("Ok.");
  });

  it("erro no meio da explicação mantém o que já chegou", () => {
    const state = apply([
      { type: "start" },
      SQL,
      ROWS,
      CHART,
      { type: "token", text: "SP " },
      { type: "error", code: "llm_unavailable", message: "caiu" },
      { type: "done" },
    ]);

    expect(state.error).toBe("llm_unavailable");
    expect(state.sql).not.toBeNull();
    expect(state.result).not.toBeNull();
    expect(state.explanation).toBe("SP ");
    expect(state.status).toBe("done");
  });

  it("usage não muda a resposta na tela (o custo fica com o CostBadge)", () => {
    const before = apply([{ type: "start" }, SQL, ROWS, CHART]);

    const state = askReducer(before, { type: "usage", input_tokens: 10, output_tokens: 5, cost: 0.0001 });

    expect(state).toEqual(before);
  });
});
