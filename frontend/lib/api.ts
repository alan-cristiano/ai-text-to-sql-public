const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function fetchHealth(): Promise<void> {
  const response = await fetch(`${API_URL}/api/health`);
  if (!response.ok) {
    throw new Error(`API respondeu ${response.status}`);
  }
  const body: unknown = await response.json();
  if (!isHealthOk(body)) {
    throw new Error("Resposta inesperada do health check");
  }
}

function isHealthOk(body: unknown): boolean {
  return (
    typeof body === "object" &&
    body !== null &&
    "status" in body &&
    body.status === "ok"
  );
}

// --- POST /api/ask (SSE desde a etapa 5) ---

export const MAX_QUESTION_LENGTH = 500;

export type CellValue = string | number | boolean | null;

export const CHART_TYPES = ["bar", "line", "pie", "none"] as const;
export type ChartType = (typeof CHART_TYPES)[number];

export type ChartSpec = {
  chart_type: ChartType;
  x: string | null;
  y: string | null;
};

export const NO_CHART: ChartSpec = { chart_type: "none", x: null, y: null };

const BACKEND_ERROR_CODES = [
  "sql_rejected",
  "sql_failed",
  "llm_unavailable",
  "internal",
] as const;
export const ASK_ERROR_CODES = [
  ...BACKEND_ERROR_CODES,
  "invalid_question",
  "session_limit",
  "network",
] as const;
export type AskErrorCode = (typeof ASK_ERROR_CODES)[number];

export class AskError extends Error {
  constructor(
    readonly code: AskErrorCode,
    message: string,
  ) {
    super(message);
    this.name = "AskError";
  }
}

const ERROR_MESSAGES: Record<AskErrorCode, string> = {
  sql_rejected:
    "A consulta gerada foi bloqueada: apenas leitura de dados é permitida. Tente reformular a pergunta.",
  sql_failed:
    "Não foi possível executar a consulta gerada, mesmo após tentativas de correção. Tente reformular a pergunta.",
  llm_unavailable:
    "O modelo de IA está indisponível no momento. Tente de novo em instantes.",
  internal: "Erro inesperado no servidor. Tente de novo.",
  invalid_question: `A pergunta precisa ter entre 1 e ${MAX_QUESTION_LENGTH} caracteres.`,
  session_limit:
    "Limite da sessão atingido: o custo estimado desta sessão chegou ao limite e novas perguntas estão bloqueadas.",
  network:
    "Não foi possível conectar à API. Verifique se o backend está rodando.",
};

export function errorMessage(code: AskErrorCode): string {
  return ERROR_MESSAGES[code];
}

export function canSubmit(question: string, pending: boolean): boolean {
  const length = question.trim().length;
  return !pending && length > 0 && length <= MAX_QUESTION_LENGTH;
}

export type AskEvent =
  | { type: "sql"; sql: string }
  | {
      type: "rows";
      columns: string[];
      rows: CellValue[][];
      truncated: boolean;
    }
  | { type: "chart"; chart: ChartSpec }
  | { type: "token"; text: string }
  | {
      type: "usage";
      input_tokens: number;
      output_tokens: number;
      cost: number;
    }
  | { type: "error"; code: AskErrorCode; message: string }
  | { type: "done" };

export async function* askStream(
  question: string,
  sessionId: string,
): AsyncGenerator<AskEvent> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: question.trim(),
        session_id: sessionId,
      }),
    });
  } catch (error) {
    throw new AskError("network", String(error));
  }
  if (!response.ok || !response.body) {
    const body: unknown = await response.json().catch(() => null);
    throw toAskError(response.status, body);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      const { events, rest } = splitSseEvents(
        buffer + decoder.decode(value, { stream: true }),
      );
      buffer = rest;
      for (const raw of events) {
        const event = toAskEvent(raw);
        if (!event) continue;
        yield event;
        if (event.type === "done") return;
      }
    }
  } catch (error) {
    if (error instanceof AskError) throw error;
    throw new AskError("network", String(error));
  } finally {
    reader.releaseLock();
  }
  throw new AskError("internal", "O stream terminou sem o evento done");
}

export type RawSseEvent = { event: string; data: string };

export function splitSseEvents(text: string): {
  events: RawSseEvent[];
  rest: string;
} {
  const blocks = text.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: RawSseEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event: ")) event = line.slice("event: ".length);
      else if (line.startsWith("data: "))
        data.push(line.slice("data: ".length));
    }
    if (data.length > 0) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

export function toAskEvent({ event, data }: RawSseEvent): AskEvent | null {
  const malformed: AskEvent = {
    type: "error",
    code: "internal",
    message: `Evento ${event} malformado`,
  };
  let payload: unknown;
  try {
    payload = JSON.parse(data);
  } catch {
    return malformed;
  }
  if (event === "chart") return { type: "chart", chart: toChartSpec(payload) };
  if (!isRecord(payload)) return malformed;

  switch (event) {
    case "sql":
      return typeof payload.sql === "string"
        ? { type: "sql", sql: payload.sql }
        : malformed;
    case "rows":
      return isRows(payload) ? { type: "rows", ...payload } : malformed;
    case "token":
      return typeof payload.text === "string"
        ? { type: "token", text: payload.text }
        : malformed;
    case "usage":
      return isUsage(payload) ? { type: "usage", ...payload } : malformed;
    case "error":
      return {
        type: "error",
        code: isBackendErrorCode(payload.code) ? payload.code : "internal",
        message: String(payload.message ?? ""),
      };
    case "done":
      return { type: "done" };
    default:
      return null;
  }
}

function toAskError(status: number, body: unknown): AskError {
  if (status === 422 && isRecord(body) && "detail" in body) {
    return new AskError("invalid_question", JSON.stringify(body.detail));
  }
  if (status === 429) {
    return new AskError("session_limit", JSON.stringify(body));
  }
  return new AskError("internal", `API respondeu ${status}`);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isBackendErrorCode(
  value: unknown,
): value is (typeof BACKEND_ERROR_CODES)[number] {
  return BACKEND_ERROR_CODES.some((code) => code === value);
}

function toChartSpec(value: unknown): ChartSpec {
  if (
    !isRecord(value) ||
    typeof value.x !== "string" ||
    typeof value.y !== "string"
  ) {
    return NO_CHART;
  }
  const { x, y } = value;
  const chartType = CHART_TYPES.find(
    (type) => type === value.chart_type && type !== "none",
  );
  return chartType ? { chart_type: chartType, x, y } : NO_CHART;
}

function isUsage(
  payload: Record<string, unknown>,
): payload is { input_tokens: number; output_tokens: number; cost: number } {
  return (
    typeof payload.input_tokens === "number" &&
    typeof payload.output_tokens === "number" &&
    typeof payload.cost === "number"
  );
}

function isRows(
  payload: Record<string, unknown>,
): payload is { columns: string[]; rows: CellValue[][]; truncated: boolean } {
  return (
    Array.isArray(payload.columns) &&
    Array.isArray(payload.rows) &&
    payload.rows.every(Array.isArray) &&
    typeof payload.truncated === "boolean"
  );
}

// --- GET /api/sessions/{id}/costs ---

export type SessionCosts = { totalCost: number; limit: number };

export async function fetchSessionCosts(
  sessionId: string,
): Promise<SessionCosts> {
  const response = await fetch(`${API_URL}/api/sessions/${sessionId}/costs`);
  if (!response.ok) {
    throw new Error(`API respondeu ${response.status}`);
  }
  const body: unknown = await response.json();
  if (
    !isRecord(body) ||
    typeof body.total_cost !== "number" ||
    typeof body.limit !== "number"
  ) {
    throw new Error("Resposta inesperada dos custos da sessão");
  }
  return { totalCost: body.total_cost, limit: body.limit };
}
