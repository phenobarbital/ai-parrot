import { describe, it, expect, vi } from "vitest";
import {
  AgentTalkError,
  consumeAgentTalkResponse,
  sendAgentTalkTurn,
  type AgentTalkStreamEvent,
  type TransportOptions,
} from "./agenttalk-transport";

const encoder = new TextEncoder();

/** Split encoded bytes into one-byte chunks so every multi-byte sequence is fragmented. */
function bytewise(text: string): Uint8Array[] {
  return Array.from(encoder.encode(text), (byte) => new Uint8Array([byte]));
}

function streamOf(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
}

function sseResponse(text: string, status = 200): Response {
  return new Response(streamOf(bytewise(text)), {
    status,
    headers: { "content-type": "text/event-stream" },
  });
}

function frame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

const MESSAGE = { output: "Hello, café 🙂", metadata: { session_id: "sess-1", turn_id: "turn-1" } };

function collector(): { events: AgentTalkStreamEvent[]; onEvent: (e: AgentTalkStreamEvent) => void } {
  const events: AgentTalkStreamEvent[] = [];
  return { events, onEvent: (event) => events.push(event) };
}

async function captureError(promise: Promise<unknown>): Promise<AgentTalkError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof AgentTalkError) return error;
    throw error;
  }
  throw new Error("expected AgentTalkError");
}

describe("AgentTalk transport: SSE response reader", () => {
  it("parses bytewise UTF-8, CRLF, multi-line data, comments and heartbeats", async () => {
    const body =
      ": keep-alive\r\n\r\n" +
      "event: chunk\r\ndata: {\"text\":\"Hel\"}\r\n\r\n" +
      ": heartbeat\n\n" +
      "event: chunk\ndata: {\"text\":\"lo, café \"}\n\n" +
      "event: tool_event\ndata: {\"event\":\"started\",\"tool_name\":\"lookup\"}\n\n" +
      "event: tool_event\ndata: {\n" +
      "data: \"event\":\"finished\",\"tool_name\":\"lookup\"}\n\n" +
      "event: chunk\ndata: {\"text\":\"🙂\"}\n\n" +
      frame("message", MESSAGE) +
      frame("done", {});
    const { events, onEvent } = collector();
    const onActivity = vi.fn();
    const result = await consumeAgentTalkResponse(
      sseResponse(body),
      new AbortController().signal,
      onEvent,
      onActivity,
    );
    expect(result.text).toBe("Hello, café 🙂");
    expect(result.sessionId).toBe("sess-1");
    expect(result.turnId).toBe("turn-1");
    expect(result.suggestions).toEqual([]);
    const text = events.filter((e) => e.type === "text").map((e) => (e as { text: string }).text).join("");
    expect(text).toBe("Hello, café 🙂");
    expect(events).toContainEqual({ type: "tool", status: "started", name: "lookup" });
    expect(events).toContainEqual({ type: "tool", status: "finished", name: "lookup" });
    expect(onActivity.mock.calls.length).toBeGreaterThan(10);
  });

  it("accepts the final message followed by done and ignores unknown events", async () => {
    const body = frame("mystery", { x: 1 }) + frame("message", MESSAGE) + frame("done", {});
    const result = await consumeAgentTalkResponse(
      sseResponse(body),
      new AbortController().signal,
      () => undefined,
      () => undefined,
    );
    expect(result.text).toBe("Hello, café 🙂");
  });

  it("reports auth_required after a message as terminal and keeps partial text", async () => {
    const body =
      frame("chunk", { text: "Partial" }) +
      frame("message", MESSAGE) +
      frame("auth_required", { auth_required: { url: "https://idp.example/x" }, turn_id: "turn-9" }) +
      frame("done", {});
    const error = await captureError(
      consumeAgentTalkResponse(sseResponse(body), new AbortController().signal, () => undefined, () => undefined),
    );
    expect(error.category).toBe("auth-required");
    expect(error.partialText).toBe("Partial");
    expect(error.turnId).toBe("turn-9");
  });

  it("fails an EOF without done as unfinished", async () => {
    const body = frame("chunk", { text: "cut" }) + frame("message", MESSAGE);
    const error = await captureError(
      consumeAgentTalkResponse(sseResponse(body), new AbortController().signal, () => undefined, () => undefined),
    );
    expect(error.category).toBe("malformed");
    expect(error.partialText).toBe("cut");
  });

  it("fails done without a final message", async () => {
    const error = await captureError(
      consumeAgentTalkResponse(
        sseResponse(frame("chunk", { text: "x" }) + frame("done", {})),
        new AbortController().signal,
        () => undefined,
        () => undefined,
      ),
    );
    expect(error.category).toBe("malformed");
  });

  it("fails malformed known frames without false success", async () => {
    const malformed = [
      frame("chunk", "not-an-object"),
      "event: chunk\ndata: {not json\n\n",
      "event: tool_event\ndata: {\"event\":\"bogus\"}\n\n",
      frame("suggestions", { suggestions: [{ label: "", prompt: "p" }] }),
    ];
    for (const body of malformed) {
      const error = await captureError(
        consumeAgentTalkResponse(sseResponse(body), new AbortController().signal, () => undefined, () => undefined),
      );
      expect(error.category).toBe("malformed");
    }
  });

  it("reports an empty answer as empty, never as success", async () => {
    const body = frame("message", { output: "   ", metadata: {} }) + frame("done", {});
    const error = await captureError(
      consumeAgentTalkResponse(sseResponse(body), new AbortController().signal, () => undefined, () => undefined),
    );
    expect(error.category).toBe("empty");
  });

  it("maps in-stream error frames to safe categories without raw detail", async () => {
    const error = await captureError(
      consumeAgentTalkResponse(
        sseResponse(
          frame("chunk", { text: "so far" }) +
            frame("error", { error: "db password=hunter2", code: "rate_limited", turn_id: "t-7" }),
        ),
        new AbortController().signal,
        () => undefined,
        () => undefined,
      ),
    );
    expect(error.category).toBe("rate-limited");
    expect(error.message).not.toContain("hunter2");
    expect(error.partialText).toBe("so far");
    expect(error.turnId).toBe("t-7");
  });

  it("delivers suggestions and validates them", async () => {
    const body =
      frame("message", MESSAGE) +
      frame("suggestions", { suggestions: [{ label: "More", prompt: "Tell me more" }], turn_id: "turn-1" }) +
      frame("done", {});
    const { events, onEvent } = collector();
    const result = await consumeAgentTalkResponse(sseResponse(body), new AbortController().signal, onEvent, () => undefined);
    expect(result.suggestions).toEqual([{ label: "More", prompt: "Tell me more" }]);
    expect(events).toContainEqual({ type: "suggestions", suggestions: [{ label: "More", prompt: "Tell me more" }] });
  });
});

describe("AgentTalk transport: legacy and JSON bodies", () => {
  it("reads legacy NUL-separated text with an envelope trailer, progressively", async () => {
    const body = "Hello \nworld\n\u0000" + JSON.stringify({ output: "Hello \nworld", metadata: { session_id: "s-2" } });
    const { events, onEvent } = collector();
    const response = new Response(streamOf(bytewise(body)), { headers: { "content-type": "text/plain" } });
    const result = await consumeAgentTalkResponse(response, new AbortController().signal, onEvent, () => undefined);
    expect(result.text).toBe("Hello \nworld");
    expect(result.sessionId).toBe("s-2");
    const streamed = events.filter((e) => e.type === "text").map((e) => (e as { text: string }).text).join("");
    expect(streamed).toBe("Hello \nworld");
  });

  it("requires an envelope in legacy framing", async () => {
    const response = new Response(streamOf(bytewise("text only")), { headers: { "content-type": "text/plain" } });
    const error = await captureError(
      consumeAgentTalkResponse(response, new AbortController().signal, () => undefined, () => undefined),
    );
    expect(error.category).toBe("malformed");
  });

  it("maps a legacy auth_required trailer and a legacy error trailer", async () => {
    const auth = new Response(
      streamOf(
        bytewise(
          "partial\n\u0000" +
            JSON.stringify({ output: "partial", metadata: {} }) +
            "\n\u0000" +
            JSON.stringify({ auth_required: {}, turn_id: "t" }),
        ),
      ),
      { headers: { "content-type": "text/plain" } },
    );
    const authError = await captureError(
      consumeAgentTalkResponse(auth, new AbortController().signal, () => undefined, () => undefined),
    );
    expect(authError.category).toBe("auth-required");

    const legacyError = new Response(
      streamOf(bytewise("\n\u0000" + JSON.stringify({ error: "boom", code: "forbidden" }))),
      { headers: { "content-type": "text/plain" } },
    );
    const forbidden = await captureError(
      consumeAgentTalkResponse(legacyError, new AbortController().signal, () => undefined, () => undefined),
    );
    expect(forbidden.category).toBe("forbidden");
  });

  it("extracts JSON output and falls back to a structured representation", async () => {
    const withOutput = new Response(streamOf(bytewise(JSON.stringify({ response: "Answer" }))), {
      headers: { "content-type": "application/json" },
    });
    const result = await consumeAgentTalkResponse(withOutput, new AbortController().signal, () => undefined, () => undefined);
    expect(result.text).toBe("Answer");

    const structured = new Response(streamOf(bytewise(JSON.stringify({ rows: [1, 2] }))), {
      headers: { "content-type": "application/json" },
    });
    const fallback = await consumeAgentTalkResponse(structured, new AbortController().signal, () => undefined, () => undefined);
    expect(fallback.text).toContain('"rows"');
  });
});

describe("AgentTalk transport: request validation and HTTP mapping", () => {
  const turn = { query: "How many visits?", session_id: "sess-A", message_id: "msg-1" };
  const okBody = frame("message", MESSAGE) + frame("done", {});

  function options(extra: Partial<TransportOptions> = {}): TransportOptions {
    return { apiBase: "https://agents.example.com", agent: "analyst", ...extra };
  }

  it("posts the documented JSON body to an encoded endpoint with same-origin credentials and no redirects", async () => {
    const request = vi.fn(async (_url: string, _init: RequestInit) => sseResponse(okBody));
    const result = await sendAgentTalkTurn(
      options({ agent: "sales/report 1", request }),
      turn,
      new AbortController().signal,
      () => undefined,
      () => undefined,
    );
    expect(result.sessionId).toBe("sess-1");
    const [url, init] = request.mock.calls[0];
    expect(url).toBe("https://agents.example.com/api/v1/agents/chat/sales%2Freport%201");
    expect(init.credentials).toBe("same-origin");
    expect(init.redirect).toBe("error");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({
      query: "How many visits?",
      output_format: "json",
      session_id: "sess-A",
      stream: true,
      stream_format: "sse",
      message_id: "msg-1",
    });
  });

  it("rejects invalid endpoints, agents and mixed auth modes before any request", async () => {
    const request = vi.fn(async () => sseResponse(okBody));
    const signal = new AbortController().signal;
    const bad: TransportOptions[] = [
      options({ apiBase: "http://agents.example.com", request }),
      options({ apiBase: "https://user:pw@agents.example.com", request }),
      options({ apiBase: "not a url", request }),
      options({ agent: "", request }),
      options({ agent: "bad\nname", request }),
      options({ request, getAccessToken: async () => "t" }),
    ];
    for (const item of bad) {
      const error = await captureError(sendAgentTalkTurn(item, turn, signal, () => undefined, () => undefined));
      expect(error.category).toBe("config");
    }
    expect(request).not.toHaveBeenCalled();
  });

  it("allows HTTP only for localhost development", async () => {
    const request = vi.fn(async (_url: string, _init: RequestInit) => sseResponse(okBody));
    const result = await sendAgentTalkTurn(
      options({ apiBase: "http://localhost:5000", request }),
      turn,
      new AbortController().signal,
      () => undefined,
      () => undefined,
    );
    expect(result.text).toBe("Hello, café 🙂");
    expect(request.mock.calls[0][0]).toBe("http://localhost:5000/api/v1/agents/chat/analyst");
  });

  it("attaches a token callback value only as a header, never in the URL or body", async () => {
    const getAccessToken = vi.fn(async () => "secret-token");
    const fetchDouble = vi.fn(async (_url: string, _init: RequestInit) => sseResponse(okBody));
    vi.stubGlobal("fetch", fetchDouble);
    try {
      await sendAgentTalkTurn(
        { apiBase: "https://agents.example.com", agent: "analyst", getAccessToken },
        turn,
        new AbortController().signal,
        () => undefined,
        () => undefined,
      );
    } finally {
      vi.unstubAllGlobals();
    }
    expect(getAccessToken).toHaveBeenCalledTimes(1);
    const [url, init] = fetchDouble.mock.calls[0];
    expect(url).toBe("https://agents.example.com/api/v1/agents/chat/analyst");
    expect(url).not.toContain("secret-token");
    expect(String(init.body)).not.toContain("secret-token");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer secret-token");
  });

  it("maps HTTP statuses to safe categories and never replays the POST", async () => {
    const cases: Array<[number, string]> = [
      [401, "unauthorized"],
      [403, "forbidden"],
      [404, "not-found"],
      [429, "rate-limited"],
      [500, "server"],
      [302, "redirect"],
    ];
    for (const [status, category] of cases) {
      const request = vi.fn(async () => new Response("secret body", { status }));
      const error = await captureError(
        sendAgentTalkTurn(options({ request }), turn, new AbortController().signal, () => undefined, () => undefined),
      );
      expect(error.category).toBe(category);
      expect(error.status).toBe(status);
      expect(error.message).not.toContain("secret body");
      expect(request).toHaveBeenCalledTimes(1);
    }
  });

  it("maps a network failure to network without automatic retry", async () => {
    const request = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const error = await captureError(
      sendAgentTalkTurn(options({ request }), turn, new AbortController().signal, () => undefined, () => undefined),
    );
    expect(error.category).toBe("network");
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("stops before streaming when the signal is already aborted", async () => {
    const request = vi.fn(async () => sseResponse(okBody));
    const controller = new AbortController();
    controller.abort();
    const error = await captureError(
      sendAgentTalkTurn(options({ request }), turn, controller.signal, () => undefined, () => undefined),
    );
    expect(error.category).toBe("stopped");
    expect(request).not.toHaveBeenCalled();
  });
});

describe("AgentTalk transport: cancellation", () => {
  it("cancels the reader and keeps partial text when the signal aborts mid-stream", async () => {
    const cancel = vi.fn(async () => undefined);
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(frame("chunk", { text: "partial" })));
      },
      cancel,
    });
    const response = new Response(stream, { headers: { "content-type": "text/event-stream" } });
    const controller = new AbortController();
    const pending = consumeAgentTalkResponse(response, controller.signal, () => undefined, () => {
      controller.abort();
    });
    const error = await captureError(pending);
    expect(error.category).toBe("stopped");
    expect(error.partialText).toBe("partial");
    expect(cancel).toHaveBeenCalled();
  });

  it("uses a typed abort reason so a caller-side timeout is reported as timeout", async () => {
    const controller = new AbortController();
    const stream = new ReadableStream<Uint8Array>({ start() {} });
    const response = new Response(stream, { headers: { "content-type": "text/event-stream" } });
    const pending = consumeAgentTalkResponse(response, controller.signal, () => undefined, () => undefined);
    controller.abort(new AgentTalkError("timeout"));
    const error = await captureError(pending);
    expect(error.category).toBe("timeout");
  });
});

describe("abort while a host callback is pending", () => {
  const never = () => new Promise<never>(() => undefined);
  const turn = { query: "q", session_id: "s", message_id: "m" };

  it.each([
    ["getAccessToken", { getAccessToken: never }],
    ["request", { request: never }],
  ])("settles when %s never resolves", async (_name, hooks) => {
    const controller = new AbortController();
    const pending = sendAgentTalkTurn(
      { apiBase: "https://agents.example.com", agent: "analyst", ...hooks },
      turn,
      controller.signal,
      () => undefined,
      () => undefined,
    );
    controller.abort();
    await expect(pending).rejects.toMatchObject({ category: "stopped" });
  });
});

describe("auth_required after an unstreamed answer", () => {
  it("keeps the final envelope's answer as partial text", async () => {
    const body =
      frame("message", MESSAGE) +
      frame("auth_required", { auth_required: {}, retry_safe: false }) +
      frame("done", {});
    const error = await captureError(
      consumeAgentTalkResponse(sseResponse(body), new AbortController().signal, () => undefined, () => undefined),
    );
    expect(error.partialText).toBe(MESSAGE.output);
    expect(error.retrySafe).toBe(false);
  });
});
