import {
  NO_CHART,
  type AskErrorCode,
  type AskEvent,
  type CellValue,
  type ChartSpec,
} from "@/lib/api";

export type AskState = {
  status: "idle" | "streaming" | "done";
  sql: string | null;
  result: {
    columns: string[];
    rows: CellValue[][];
    truncated: boolean;
  } | null;
  chart: ChartSpec;
  explanation: string;
  error: AskErrorCode | null;
};

export type AskAction = { type: "start" } | AskEvent;

export const INITIAL_ASK_STATE: AskState = {
  status: "idle",
  sql: null,
  result: null,
  chart: NO_CHART,
  explanation: "",
  error: null,
};

export function askReducer(state: AskState, action: AskAction): AskState {
  switch (action.type) {
    case "start":
      return { ...INITIAL_ASK_STATE, status: "streaming" };
    case "sql":
      return { ...state, sql: action.sql };
    case "rows":
      return {
        ...state,
        result: {
          columns: action.columns,
          rows: action.rows,
          truncated: action.truncated,
        },
      };
    case "chart":
      return { ...state, chart: action.chart };
    case "token":
      return { ...state, explanation: state.explanation + action.text };
    case "error":
      return { ...state, error: action.code };
    case "usage":
      return state;
    case "done":
      return { ...state, status: "done" };
  }
}
