import { describe, expect, it, vi } from "vitest";

import {
  ASK_ERROR_CODES,
  AskError,
  askStream,
  canSubmit,
  errorMessage,
  fetchHealth,
  fetchSessionCosts,
  MAX_QUESTION_LENGTH,
  NO_CHART,
  splitSseEvents,
  toAskEvent,
  type AskEvent,
} from "./api";

const SESSION_ID = "11111111-1111-4111-8111-111111111111";

function stubFetch(impl: () => Promise<Response>) {
  const fetchMock = vi.fn(impl);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("fetchHealth", () => {
  it("resolve quando o health responde 200 com status ok", async () => {
    const fetchMock = stubFetch(async () => Response.json({ status: "ok" }));

    await expect(fetchHealth()).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/health$/),
    );
  });

  it("rejeita quando o health responde erro", async () => {
    stubFetch(async () =>
      Response.json({ detail: "database_unavailable" }, { status: 503 }),
    );

    await expect(fetchHealth()).rejects.toThrow("API respondeu 503");
  });

  it("rejeita quando o backend não responde", async () => {
    stubFetch(async () => {
      throw new TypeError("Failed to fetch");
    });

    await expect(fetchHealth()).rejects.toThrow("Failed to fetch");
  });

  it("rejeita quando o corpo da resposta é inesperado", async () => {
    stubFetch(async () => Response.json({ status: "degraded" }));

    await expect(fetchHealth()).rejects.toThrow("Resposta inesperada");
  });
});

// --- Parser SSE ---

describe("splitSseEvents", () => {
  it("separa um evento completo e não deixa sobra", () => {
    const { events, rest } = splitSseEvents(
      'event: sql\ndata: {"sql": "SELECT 1"}\n\n',
    );

    expect(events).toEqual([{ event: "sql", data: '{"sql": "SELECT 1"}' }]);
    expect(rest).toBe("");
  });

  it("separa vários eventos que chegam num mesmo chunk", () => {
    const chunk =
      'event: token\ndata: {"text": "Os"}\n\nevent: token\ndata: {"text": " 5"}\n\n';

    const { events } = splitSseEvents(chunk);

    expect(events).toEqual([
      { event: "token", data: '{"text": "Os"}' },
      { event: "token", data: '{"text": " 5"}' },
    ]);
  });

  it("guarda o evento quebrado entre chunks até ele fechar", () => {
    const first = splitSseEvents('event: token\ndata: {"te');
    const second = splitSseEvents(first.rest + 'xt": "Os"}\n\nevent: do');

    expect(first.events).toEqual([]);
    expect(second.events).toEqual([
      { event: "token", data: '{"text": "Os"}' },
    ]);
    expect(second.rest).toBe("event: do");
  });
});

describe("toAskEvent", () => {
  it("converte os eventos de resultado", () => {
    expect(toAskEvent({ event: "sql", data: '{"sql": "SELECT 1"}' })).toEqual({
      type: "sql",
      sql: "SELECT 1",
    });
    expect(
      toAskEvent({
        event: "rows",
        data: '{"columns": ["x"], "rows": [[1], [2]], "truncated": true}',
      }),
    ).toEqual({
      type: "rows",
      columns: ["x"],
      rows: [[1], [2]],
      truncated: true,
    });
    expect(toAskEvent({ event: "token", data: '{"text": "Os 5"}' })).toEqual({
      type: "token",
      text: "Os 5",
    });
    expect(toAskEvent({ event: "done", data: "{}" })).toEqual({
      type: "done",
    });
  });

  it("converte o gráfico válido", () => {
    const event = toAskEvent({
      event: "chart",
      data: '{"chart_type": "bar", "x": "state", "y": "total"}',
    });

    expect(event).toEqual({
      type: "chart",
      chart: { chart_type: "bar", x: "state", y: "total" },
    });
  });

  it.each([
    ["tipo desconhecido", { chart_type: "scatter", x: "a", y: "b" }],
    ["eixo não textual", { chart_type: "bar", x: 1, y: "b" }],
    ["sem eixos", { chart_type: "line" }],
    ["não objeto", "bar"],
    ["none com eixos", { chart_type: "none", x: "a", y: "b" }],
  ])("trata gráfico %s como none", (_caso, chart) => {
    const event = toAskEvent({ event: "chart", data: JSON.stringify(chart) });

    expect(event).toEqual({ type: "chart", chart: NO_CHART });
  });

  it.each([
    "sql_rejected",
    "sql_failed",
    "llm_unavailable",
    "internal",
  ] as const)("converte o erro %s do backend", (code) => {
    const event = toAskEvent({
      event: "error",
      data: JSON.stringify({ code, message: "detalhe do backend" }),
    });

    expect(event).toEqual({
      type: "error",
      code,
      message: "detalhe do backend",
    });
  });

  it("trata código de erro desconhecido como internal", () => {
    const event = toAskEvent({
      event: "error",
      data: '{"code": "outro", "message": "x"}',
    });

    expect(event).toMatchObject({ type: "error", code: "internal" });
  });

  it.each([
    ["JSON inválido", { event: "sql", data: "{nao-e-json" }],
    [
      "rows sem colunas",
      { event: "rows", data: '{"rows": [], "truncated": false}' },
    ],
    ["token sem texto", { event: "token", data: "{}" }],
  ])("trata payload malformado (%s) como erro internal", (_caso, raw) => {
    expect(toAskEvent(raw)).toMatchObject({ type: "error", code: "internal" });
  });

  it("converte o uso da pergunta", () => {
    const event = toAskEvent({
      event: "usage",
      data: '{"input_tokens": 120, "output_tokens": 45, "cost": 0.0001}',
    });

    expect(event).toEqual({
      type: "usage",
      input_tokens: 120,
      output_tokens: 45,
      cost: 0.0001,
    });
  });

  it("trata usage sem custo numérico como erro internal", () => {
    const event = toAskEvent({
      event: "usage",
      data: '{"input_tokens": 1, "output_tokens": 1}',
    });

    expect(event).toMatchObject({ type: "error", code: "internal" });
  });

  it("ignora eventos que o cliente não conhece", () => {
    expect(toAskEvent({ event: "ping", data: "{}" })).toBeNull();
  });
});

// --- POST /api/ask (SSE) ---

function sseResponse(chunks: (string | Uint8Array)[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(
          typeof chunk === "string" ? encoder.encode(chunk) : chunk,
        );
      }
      controller.close();
    },
  });
  return new Response(body, {
    headers: { "Content-Type": "text/event-stream" },
  });
}

async function collect(stream: AsyncIterable<AskEvent>): Promise<AskEvent[]> {
  const events: AskEvent[] = [];
  for await (const event of stream) events.push(event);
  return events;
}

async function captureAskError(promise: Promise<unknown>): Promise<AskError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof AskError) return error;
    throw error;
  }
  throw new Error("askStream deveria ter rejeitado");
}

describe("askStream", () => {
  it("envia POST com a pergunta sem espaços nas pontas e o session_id", async () => {
    const fetchMock = stubFetch(async () =>
      sseResponse(["event: done\ndata: {}\n\n"]),
    );

    await collect(askStream("  Quais estados têm clientes?  ", SESSION_ID));

    const [url, init] = fetchMock.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toMatch(/\/api\/ask$/);
    expect(init.method).toBe("POST");
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(String(init.body))).toEqual({
      question: "Quais estados têm clientes?",
      session_id: SESSION_ID,
    });
  });

  it("entrega os eventos na ordem, mesmo com chunks cortados no meio", async () => {
    stubFetch(async () =>
      sseResponse([
        'event: sql\ndata: {"sql": "SELECT 1"}\n\nevent: rows\nda',
        'ta: {"columns": ["x"], "rows": [[1]], "truncated": false}\n\n',
        'event: chart\ndata: {"chart_type": "none", "x": null, "y": null}\n\n',
        'event: token\ndata: {"text": "Um"}\n\nevent: token\ndata: {"text": " valor."}\n',
        "\nevent: done\ndata: {}\n\n",
      ]),
    );

    const events = await collect(askStream("Pergunta", SESSION_ID));

    expect(events).toEqual([
      { type: "sql", sql: "SELECT 1" },
      { type: "rows", columns: ["x"], rows: [[1]], truncated: false },
      { type: "chart", chart: NO_CHART },
      { type: "token", text: "Um" },
      { type: "token", text: " valor." },
      { type: "done" },
    ]);
  });

  it("decodifica caractere acentuado partido entre dois chunks", async () => {
    const bytes = new TextEncoder().encode(
      'event: token\ndata: {"text": "Ação"}\n\nevent: done\ndata: {}\n\n',
    );
    const cut = bytes.indexOf(0xc3) + 1; // no meio do "ç" (2 bytes em UTF-8)
    stubFetch(async () =>
      sseResponse([bytes.slice(0, cut), bytes.slice(cut)]),
    );

    const events = await collect(askStream("Pergunta", SESSION_ID));

    expect(events[0]).toEqual({ type: "token", text: "Ação" });
  });

  it("entrega o erro do backend seguido de done", async () => {
    stubFetch(async () =>
      sseResponse([
        'event: error\ndata: {"code": "sql_rejected", "message": "Só leitura."}\n\n',
        "event: done\ndata: {}\n\n",
      ]),
    );

    const events = await collect(askStream("Apague tudo", SESSION_ID));

    expect(events).toEqual([
      { type: "error", code: "sql_rejected", message: "Só leitura." },
      { type: "done" },
    ]);
  });

  it("rejeita com internal quando o stream termina sem done", async () => {
    stubFetch(async () =>
      sseResponse(['event: sql\ndata: {"sql": "SELECT 1"}\n\n']),
    );

    const error = await captureAskError(
      collect(askStream("Pergunta", SESSION_ID)),
    );

    expect(error.code).toBe("internal");
  });

  it("mapeia o 422 de validação do FastAPI para invalid_question", async () => {
    stubFetch(async () =>
      Response.json(
        {
          detail: [
            {
              loc: ["body", "question"],
              msg: "String should have at most 500 characters",
            },
          ],
        },
        { status: 422 },
      ),
    );

    const error = await captureAskError(
      collect(askStream("x".repeat(501), SESSION_ID)),
    );

    expect(error.code).toBe("invalid_question");
  });

  it("mapeia falha de rede para network", async () => {
    stubFetch(async () => {
      throw new TypeError("Failed to fetch");
    });

    const error = await captureAskError(
      collect(askStream("Pergunta", SESSION_ID)),
    );

    expect(error.code).toBe("network");
  });

  it("mapeia o 429 de limite de custo para session_limit", async () => {
    stubFetch(async () =>
      Response.json({ detail: "session_cost_limit_reached" }, { status: 429 }),
    );

    const error = await captureAskError(
      collect(askStream("Pergunta", SESSION_ID)),
    );

    expect(error.code).toBe("session_limit");
  });

  it("trata status de erro desconhecido como internal", async () => {
    stubFetch(async () => new Response("Bad Gateway", { status: 502 }));

    const error = await captureAskError(
      collect(askStream("Pergunta", SESSION_ID)),
    );

    expect(error.code).toBe("internal");
  });
});

// --- GET /api/sessions/{id}/costs ---

describe("fetchSessionCosts", () => {
  it("busca os custos da sessão e devolve total e limite", async () => {
    const fetchMock = stubFetch(async () =>
      Response.json({
        session_id: SESSION_ID,
        total_cost: 0.0123,
        limit: 0.5,
        calls: [],
      }),
    );

    const costs = await fetchSessionCosts(SESSION_ID);

    expect(costs).toEqual({ totalCost: 0.0123, limit: 0.5 });
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(new RegExp(`/api/sessions/${SESSION_ID}/costs$`)),
    );
  });

  it("rejeita quando a API responde erro", async () => {
    stubFetch(async () => Response.json({ detail: "x" }, { status: 500 }));

    await expect(fetchSessionCosts(SESSION_ID)).rejects.toThrow(
      "API respondeu 500",
    );
  });

  it("rejeita quando o corpo da resposta é inesperado", async () => {
    stubFetch(async () => Response.json({ total_cost: "0.01", limit: 0.5 }));

    await expect(fetchSessionCosts(SESSION_ID)).rejects.toThrow(
      "Resposta inesperada",
    );
  });
});

describe("errorMessage", () => {
  it.each(ASK_ERROR_CODES)("tem uma mensagem em português para %s", (code) => {
    const message = errorMessage(code);

    expect(message.length).toBeGreaterThan(0);
  });

  it("avisa que o limite da sessão foi atingido", () => {
    expect(errorMessage("session_limit")).toMatch(
      /limite da sessão atingido/i,
    );
  });

  it("dá mensagens distintas para cada código", () => {
    const messages = new Set(ASK_ERROR_CODES.map(errorMessage));

    expect(messages.size).toBe(ASK_ERROR_CODES.length);
  });
});

describe("canSubmit", () => {
  it("libera pergunta preenchida fora do carregamento", () => {
    expect(canSubmit("Quantos pedidos?", false)).toBe(true);
  });

  it("bloqueia pergunta vazia ou só com espaços", () => {
    expect(canSubmit("", false)).toBe(false);
    expect(canSubmit("   ", false)).toBe(false);
  });

  it("bloqueia durante o carregamento", () => {
    expect(canSubmit("Quantos pedidos?", true)).toBe(false);
  });

  it("bloqueia pergunta acima do limite do backend", () => {
    expect(canSubmit("x".repeat(MAX_QUESTION_LENGTH), false)).toBe(true);
    expect(canSubmit("x".repeat(MAX_QUESTION_LENGTH + 1), false)).toBe(false);
  });
});
