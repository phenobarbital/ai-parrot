/**
 * Standalone AgentTalk transport for the plain browser SDK.
 *
 * Sends one validated chat turn to `POST /api/v1/agents/chat/{agent}` and reads the
 * response. Supports the SSE framing (`chunk`, `tool_event`, `message`, `auth_required`,
 * `suggestions`, `done`, `error`), the JSON body, and the legacy NUL-separated chunked
 * framing. Has no dependency on SPA state, stores or the authentication module.
 */

/** Host-owned request adapter. It receives only the configured endpoint, RequestInit and signal. */
export type AgentTalkRequest = (url: string, init: RequestInit) => Promise<Response>;

/** Connection options for one AgentTalk agent. `request` and `getAccessToken` are mutually exclusive. */
export interface TransportOptions {
  apiBase: string;
  agent: string;
  request?: AgentTalkRequest;
  getAccessToken?: () => Promise<string | null>;
}

/** One validated turn. The caller appends any host context to `query` before sending. */
export interface ChatTurn {
  query: string;
  session_id: string;
  message_id: string;
}

/** A follow-up chip as delivered by the server. */
export interface AgentTalkSuggestion {
  label: string;
  prompt: string;
}

/** Final AgentTalk message envelope (the `message` frame payload, or the JSON body). */
export type AgentTalkEnvelope = Record<string, unknown>;

/** Internal event union delivered while a turn is streaming. `text` carries a delta. */
export type AgentTalkStreamEvent =
  | { type: "text"; text: string }
  | { type: "tool"; status: "started" | "finished" | "failed"; name: string }
  | { type: "suggestions"; suggestions: AgentTalkSuggestion[] }
  | { type: "message"; envelope: AgentTalkEnvelope };

/** Successful turn: the answer text, session metadata and suggestions. */
export interface AgentTalkResult {
  text: string;
  sessionId: string | null;
  turnId: string | null;
  suggestions: AgentTalkSuggestion[];
  envelope: AgentTalkEnvelope;
}

/** Stable failure categories. Messages are fixed strings; raw upstream detail is never included. */
export type AgentTalkErrorCategory =
  | "config"
  | "unauthorized"
  | "forbidden"
  | "not-found"
  | "rate-limited"
  | "auth-required"
  | "bad-request"
  | "server"
  | "malformed"
  | "timeout"
  | "network"
  | "stopped"
  | "redirect"
  | "empty";

const SAFE_MESSAGES: Record<AgentTalkErrorCategory, string> = {
  config: "The AgentTalk configuration is invalid.",
  unauthorized: "Your session is not authorized for this agent. Sign in again, then retry.",
  forbidden: "Your account does not have access to this agent.",
  "not-found": "This server does not have the requested agent.",
  "rate-limited": "Too many questions in a short time. Wait a moment, then try again.",
  "auth-required": "The agent needs an extra authorization that this chat cannot collect.",
  "bad-request": "The agent rejected the request.",
  server: "The agent could not answer right now.",
  malformed: "The agent response was incomplete or invalid.",
  timeout: "The agent took too long to answer.",
  network: "The agent could not be reached. Check your connection.",
  stopped: "The answer was stopped.",
  redirect: "The agent request was redirected, which is not allowed.",
  empty: "The agent sent an empty answer.",
};

/** Typed transport failure. `partialText` keeps any answer text received before the failure. */
export class AgentTalkError extends Error {
  readonly category: AgentTalkErrorCategory;
  readonly status: number | undefined;
  readonly partialText: string;
  readonly turnId: string | null;
  readonly retrySafe: boolean;

  constructor(
    category: AgentTalkErrorCategory,
    init: { status?: number; partialText?: string; turnId?: string | null; retrySafe?: boolean } = {},
  ) {
    super(SAFE_MESSAGES[category]);
    this.name = "AgentTalkError";
    this.category = category;
    this.status = init.status;
    this.partialText = init.partialText ?? "";
    this.turnId = init.turnId ?? null;
    this.retrySafe = init.retrySafe ?? false;
  }
}

const LEGACY_SEPARATOR = "\n\u0000";
const SSE_EVENTS_WITH_TOOL_STATUS = ["started", "finished", "failed"] as const;

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isNonBlankString(value: unknown): value is string {
  return typeof value === "string" && value.trim() !== "";
}

/** A version 4 UUID. `randomUUID` is missing on plain-HTTP same-origin pages. */
export function randomId(): string {
  const cryptoApi = globalThis.crypto as Crypto | undefined;
  if (cryptoApi !== undefined && typeof cryptoApi.randomUUID === "function") return cryptoApi.randomUUID();
  const bytes = new Uint8Array(16);
  for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function nonBlankOrNull(value: unknown): string | null {
  return isNonBlankString(value) ? value : null;
}

function categoryForStatus(status: number): AgentTalkErrorCategory {
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 404) return "not-found";
  if (status === 429) return "rate-limited";
  if (status >= 500) return "server";
  return "bad-request";
}

/** Map an in-stream `error` payload to a category using its status or code only. */
export function categoryForErrorPayload(payload: Record<string, unknown>): AgentTalkErrorCategory {
  if (typeof payload.status === "number" && [401, 403, 404, 429].includes(payload.status)) {
    return categoryForStatus(payload.status);
  }
  const code = typeof payload.code === "string" ? payload.code.toLowerCase() : "";
  if (code.includes("auth") && code.includes("required")) return "auth-required";
  if (code.includes("unauth")) return "unauthorized";
  if (code.includes("forbidden") || code.includes("permission")) return "forbidden";
  if (code.includes("not_found") || code.includes("notfound")) return "not-found";
  if (code.includes("rate")) return "rate-limited";
  return "server";
}

/** Settle with the host callback, or reject as soon as the turn is aborted (stop or silence timeout). */
export function untilAborted<T>(pending: Promise<T>, signal: AbortSignal): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const onAbort = (): void => reject(abortFailure(signal, "", null));
    if (signal.aborted) onAbort();
    else signal.addEventListener("abort", onAbort, { once: true });
    pending.then(resolve, reject).finally(() => signal.removeEventListener("abort", onAbort));
  });
}

/** Build the abort failure for a signal, honouring a typed reason set by the caller (for example a timeout). */
export function abortFailure(signal: AbortSignal, partialText: string, turnId: string | null): AgentTalkError {
  const reason: unknown = signal.reason;
  if (reason instanceof AgentTalkError) {
    return new AgentTalkError(reason.category, {
      status: reason.status,
      partialText,
      turnId,
      retrySafe: reason.retrySafe,
    });
  }
  return new AgentTalkError("stopped", { partialText, turnId });
}

/** Parse a suggestion list, failing the whole frame when any chip is invalid. */
function parseSuggestionList(list: unknown, fail: () => AgentTalkError): AgentTalkSuggestion[] {
  if (!Array.isArray(list)) throw fail();
  return list.map((item: unknown) => {
    if (!isRecord(item) || !isNonBlankString(item.label) || !isNonBlankString(item.prompt)) throw fail();
    return { label: item.label, prompt: item.prompt };
  });
}

/** JSON fallback text: a plain string, or the structured JSON representation when there is no answer field. */
function jsonFallbackText(value: unknown): string {
  if (typeof value === "string") return value;
  if (value === null || value === undefined) return "";
  if (isRecord(value) && Object.keys(value).length === 0) return "";
  return JSON.stringify(value, null, 2);
}

/**
 * Incremental SSE parser. Handles fragmented UTF-8 (the caller decodes with `stream: true`),
 * CRLF split across chunks, multi-line data, comments and heartbeats.
 */
class SseEventParser {
  private buffer = "";
  private eventName = "";
  private dataLines: string[] = [];
  private hasData = false;

  /** Feed decoded text and return every event completed by it. */
  push(text: string, final: boolean): Array<{ event: string; data: string }> {
    this.buffer += text;
    const events: Array<{ event: string; data: string }> = [];
    for (const line of this.takeLines(final)) {
      const event = this.consumeLine(line);
      if (event !== null) events.push(event);
    }
    return events;
  }

  private takeLines(final: boolean): string[] {
    const lines: string[] = [];
    const buf = this.buffer;
    let start = 0;
    for (let i = 0; i < buf.length; i++) {
      const code = buf.charCodeAt(i);
      if (code !== 10 && code !== 13) continue;
      if (code === 13 && i + 1 === buf.length && !final) break; // CRLF may still be split across chunks
      lines.push(buf.slice(start, i));
      const next = code === 13 && buf.charCodeAt(i + 1) === 10 ? i + 2 : i + 1;
      start = next;
      i = next - 1;
    }
    this.buffer = buf.slice(start);
    return lines;
  }

  private consumeLine(line: string): { event: string; data: string } | null {
    if (line === "") {
      if (!this.hasData) {
        this.reset();
        return null;
      }
      const event = { event: this.eventName || "message", data: this.dataLines.join("\n") };
      this.reset();
      return event;
    }
    if (line.startsWith(":")) return null; // comment or heartbeat: activity only
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") {
      this.eventName = value;
    } else if (field === "data") {
      this.dataLines.push(value);
      this.hasData = true;
    }
    return null;
  }

  private reset(): void {
    this.eventName = "";
    this.dataLines = [];
    this.hasData = false;
  }
}

/** Accumulates one turn's state, emits events and builds the terminal result or failure. */
class ResponseState {
  text = "";
  envelope: AgentTalkEnvelope | null = null;
  suggestions: AgentTalkSuggestion[] = [];
  turnId: string | null = null;

  constructor(private readonly listener: (event: AgentTalkStreamEvent) => void) {}

  emit(event: AgentTalkStreamEvent): void {
    this.listener(event);
  }

  fail(category: AgentTalkErrorCategory, status?: number): AgentTalkError {
    return new AgentTalkError(category, { status, partialText: this.text, turnId: this.turnId });
  }

  /** The answer received so far: the streamed text, else the final envelope's own text. */
  received(): string {
    const envelope = this.envelope ?? {};
    return this.text || ([envelope.output, envelope.response].find(isNonBlankString) ?? "");
  }

  appendText(delta: string): void {
    if (delta === "") return;
    this.text += delta;
    this.emit({ type: "text", text: delta });
  }

  /** Parse a JSON object payload; any failure is a malformed frame. */
  parseRecord(raw: string): Record<string, unknown> {
    let value: unknown;
    try {
      value = JSON.parse(raw);
    } catch {
      throw this.fail("malformed");
    }
    if (!isRecord(value)) throw this.fail("malformed");
    return value;
  }

  /** Build the terminal result. Requires a non-empty answer; never reports success for an empty one. */
  finish(): AgentTalkResult {
    const envelope = this.envelope ?? {};
    const own = [envelope.output, envelope.response].find(isNonBlankString);
    const text = own ?? this.text;
    if (text.trim() === "") throw this.fail("empty");
    const metadata = isRecord(envelope.metadata) ? envelope.metadata : {};
    const suggestions =
      this.suggestions.length > 0 || envelope.suggestions === undefined
        ? this.suggestions
        : parseSuggestionList(envelope.suggestions, () => this.fail("malformed"));
    return {
      text,
      sessionId: nonBlankOrNull(metadata.session_id),
      turnId: nonBlankOrNull(metadata.turn_id) ?? this.turnId,
      suggestions,
      envelope,
    };
  }
}

/** Apply one SSE event. Returns the result when `done` completes a valid turn, otherwise null. */
function applySseEvent(
  event: { event: string; data: string },
  state: ResponseState,
): AgentTalkResult | null {
  switch (event.event) {
    case "chunk": {
      if (state.envelope !== null) throw state.fail("malformed");
      const payload = state.parseRecord(event.data);
      if (typeof payload.text !== "string") throw state.fail("malformed");
      state.appendText(payload.text);
      return null;
    }
    case "tool_event": {
      const payload = state.parseRecord(event.data);
      const status = payload.event;
      const name = payload.tool_name;
      if (!(SSE_EVENTS_WITH_TOOL_STATUS as readonly unknown[]).includes(status)) throw state.fail("malformed");
      if (name !== undefined && typeof name !== "string") throw state.fail("malformed");
      state.emit({
        type: "tool",
        status: status as "started" | "finished" | "failed",
        name: typeof name === "string" ? name : "",
      });
      return null;
    }
    case "message": {
      if (state.envelope !== null) throw state.fail("malformed");
      const envelope = state.parseRecord(event.data);
      if (envelope.metadata !== undefined && !isRecord(envelope.metadata)) throw state.fail("malformed");
      const turnId = nonBlankOrNull(isRecord(envelope.metadata) ? envelope.metadata.turn_id : null);
      if (turnId !== null) state.turnId = turnId;
      state.envelope = envelope;
      state.emit({ type: "message", envelope });
      return null;
    }
    case "auth_required": {
      // Terminal and actionable: the URL is never followed automatically.
      let payload: Record<string, unknown> = {};
      try {
        const parsed: unknown = JSON.parse(event.data);
        if (isRecord(parsed)) payload = parsed;
      } catch {
        payload = {};
      }
      throw new AgentTalkError("auth-required", {
        partialText: state.received(),
        turnId: nonBlankOrNull(payload.turn_id) ?? state.turnId,
        retrySafe: payload.retry_safe === true,
      });
    }
    case "suggestions": {
      const payload = state.parseRecord(event.data);
      const suggestions = parseSuggestionList(payload.suggestions, () => state.fail("malformed"));
      state.suggestions = suggestions;
      state.turnId = nonBlankOrNull(payload.turn_id) ?? state.turnId;
      state.emit({ type: "suggestions", suggestions });
      return null;
    }
    case "done": {
      state.parseRecord(event.data);
      if (state.envelope === null) throw state.fail("malformed");
      return state.finish();
    }
    case "error": {
      let payload: Record<string, unknown> = {};
      try {
        const parsed: unknown = JSON.parse(event.data);
        if (isRecord(parsed)) payload = parsed;
      } catch {
        payload = {};
      }
      const turnId = nonBlankOrNull(payload.turn_id);
      if (turnId !== null) state.turnId = turnId;
      throw state.fail(categoryForErrorPayload(payload));
    }
    default:
      return null; // unknown events are ignored
  }
}

/** Apply one legacy NUL-separated trailer. Each trailer is a JSON object. */
function applyLegacyTrailer(raw: string, state: ResponseState): void {
  const trailer = state.parseRecord(raw);
  if ("auth_required" in trailer) {
    throw new AgentTalkError("auth-required", {
      partialText: state.received(),
      turnId: nonBlankOrNull(trailer.turn_id) ?? state.turnId,
      retrySafe: trailer.retry_safe === true,
    });
  }
  if ("error" in trailer && !("output" in trailer)) {
    throw state.fail(categoryForErrorPayload(trailer));
  }
  if ("suggestions" in trailer) {
    state.suggestions = parseSuggestionList(trailer.suggestions, () => state.fail("malformed"));
    return;
  }
  if ("output" in trailer || "metadata" in trailer) {
    if (state.envelope !== null) throw state.fail("malformed");
    state.envelope = trailer;
    return;
  }
  throw state.fail("malformed");
}

/** Read the authenticated response and return the terminal result, or throw a typed failure. */
export async function consumeAgentTalkResponse(
  response: Response,
  signal: AbortSignal,
  onEvent: (event: AgentTalkStreamEvent) => void,
  onActivity: () => void,
): Promise<AgentTalkResult> {
  const state = new ResponseState(onEvent);
  const contentType = (response.headers.get("content-type") ?? "").toLowerCase();
  const mode = contentType.includes("text/event-stream")
    ? "sse"
    : contentType.includes("application/json")
      ? "json"
      : "legacy";
  if (response.body === null) throw state.fail("malformed");
  if (signal.aborted) throw abortFailure(signal, state.text, state.turnId);

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SseEventParser();
  let raw = "";
  const onAbort = (): void => {
    reader.cancel(signal.reason).catch(() => undefined);
  };
  signal.addEventListener("abort", onAbort, { once: true });
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch {
        if (signal.aborted) throw abortFailure(signal, state.text, state.turnId);
        throw state.fail("network");
      }
      if (signal.aborted) throw abortFailure(signal, state.text, state.turnId);
      if (chunk.done) break;
      if (chunk.value.byteLength > 0) onActivity();
      const text = decoder.decode(chunk.value, { stream: true });
      if (mode === "sse") {
        for (const event of parser.push(text, false)) {
          const result = applySseEvent(event, state);
          if (result !== null) return result;
        }
      } else {
        raw += text;
        if (mode === "legacy") emitLegacyText(raw, state, false);
      }
    }

    // End of body: flush the decoder and resolve whatever remains.
    const tail = decoder.decode();
    if (mode === "sse") {
      for (const event of parser.push(tail, true)) {
        const result = applySseEvent(event, state);
        if (result !== null) return result;
      }
      throw state.fail("malformed"); // EOF without done is an unfinished stream
    }
    raw += tail;
    if (mode === "legacy") {
      emitLegacyText(raw, state, true);
      const segments = raw.split(LEGACY_SEPARATOR);
      for (const segment of segments.slice(1)) {
        if (segment.trim() !== "") applyLegacyTrailer(segment, state);
      }
      if (state.envelope === null) throw state.fail("malformed");
      return state.finish();
    }
    // JSON body: one object, or a plain value.
    let value: unknown;
    try {
      value = JSON.parse(raw);
    } catch {
      throw state.fail("malformed");
    }
    const envelope: AgentTalkEnvelope = isRecord(value) ? value : {};
    if (isRecord(value) && "error" in value && !("output" in value)) {
      throw state.fail(categoryForErrorPayload(value));
    }
    state.envelope = envelope;
    if (![envelope.output, envelope.response].some(isNonBlankString)) {
      state.appendText(jsonFallbackText(value));
    }
    return state.finish();
  } finally {
    signal.removeEventListener("abort", onAbort);
    await reader.cancel().catch(() => undefined);
    try {
      reader.releaseLock();
    } catch {
      // The reader was already released by the stream machinery.
    }
  }
}

/** Legacy framing: visible text runs up to the first `\n\0`; the trailing newline is held back until known. */
function emitLegacyText(raw: string, state: ResponseState, final: boolean): void {
  const separator = raw.indexOf(LEGACY_SEPARATOR);
  let visible: string;
  if (separator !== -1) {
    visible = raw.slice(0, separator);
  } else if (final) {
    visible = raw;
  } else {
    visible = raw.endsWith("\n") ? raw.slice(0, -1) : raw;
  }
  if (visible.length > state.text.length) state.appendText(visible.slice(state.text.length));
}

/** Parse and validate the API base. HTTP is allowed only for localhost or the same origin. */
function resolveBase(apiBase: string): URL {
  let base: URL;
  try {
    base = new URL(apiBase);
  } catch {
    throw new AgentTalkError("config");
  }
  if (base.username !== "" || base.password !== "" || base.search !== "" || base.hash !== "") {
    throw new AgentTalkError("config");
  }
  const localHosts = ["localhost", "127.0.0.1", "[::1]"];
  const pageOrigin = (globalThis as { location?: { origin?: string } }).location?.origin;
  const allowed =
    base.protocol === "https:" ||
    (base.protocol === "http:" && (localHosts.includes(base.hostname) || base.origin === pageOrigin));
  if (!allowed) throw new AgentTalkError("config");
  return base;
}

/** Validate the configured agent and encode it as one URL path segment. */
export function agentSegment(agent: string): string {
  if (
    !isNonBlankString(agent) ||
    agent !== agent.trim() ||
    agent.length > 200 ||
    /[\u0000-\u001f\u007f]/.test(agent)
  ) {
    throw new AgentTalkError("config");
  }
  return encodeURIComponent(agent);
}

/** Resolve the validated chat endpoint. */
function resolveEndpoint(options: TransportOptions): string {
  const base = resolveBase(options.apiBase);
  const prefix = base.pathname.replace(/\/+$/, "");
  return `${base.origin}${prefix}/api/v1/agents/chat/${agentSegment(options.agent)}`;
}

/** SDK-internal request bound to the configured origin, credentials and error policy. */
export interface AuthenticatedRequest {
  readonly apiBase: URL;
  send(url: URL, init: RequestInit, signal: AbortSignal): Promise<Response>;
}

/** Bind the parent's validated origin, credentials and error policy. `init.headers` must be a plain object. */
export function authenticatedRequest(options: TransportOptions): AuthenticatedRequest {
  const base = resolveBase(options.apiBase);
  const { request, getAccessToken } = options;
  if (request !== undefined && getAccessToken !== undefined) {
    throw new AgentTalkError("config");
  }
  return {
    apiBase: new URL(base.href),
    async send(url: URL, init: RequestInit, signal: AbortSignal): Promise<Response> {
      // The target is validated before any host code runs or any credential is obtained.
      if (url.origin !== base.origin || url.username !== "" || url.password !== "") {
        throw new AgentTalkError("config");
      }
      if (signal.aborted) throw abortFailure(signal, "", null);

      const headers: Record<string, string> = { ...(init.headers as Record<string, string> | undefined) };
      if (getAccessToken !== undefined) {
        let token: string | null;
        try {
          token = await untilAborted(Promise.resolve(getAccessToken()), signal);
        } catch {
          if (signal.aborted) throw abortFailure(signal, "", null);
          throw new AgentTalkError("unauthorized");
        }
        if (token !== null) {
          if (!/^[\x21-\x7e]+$/.test(token)) throw new AgentTalkError("config");
          headers.Authorization = `Bearer ${token}`;
        }
      }
      if (signal.aborted) throw abortFailure(signal, "", null);

      const finalInit: RequestInit = { ...init, headers, credentials: "same-origin", redirect: "error", signal };
      const transmit: AgentTalkRequest = request ?? ((target, requestInit) => fetch(target, requestInit));

      let response: Response;
      try {
        response = await untilAborted(Promise.resolve(transmit(url.toString(), finalInit)), signal);
      } catch (error) {
        if (signal.aborted) throw abortFailure(signal, "", null);
        if (error instanceof AgentTalkError) throw error;
        throw new AgentTalkError("network");
      }

      const discardBody = (): void => {
        try {
          response.body?.cancel().catch(() => undefined);
        } catch {
          // Body already used or locked by the host adapter.
        }
      };
      if (
        response.redirected ||
        response.type === "opaqueredirect" ||
        (response.status >= 300 && response.status < 400)
      ) {
        discardBody();
        throw new AgentTalkError("redirect", { status: response.status });
      }
      if (!response.ok) {
        discardBody();
        throw new AgentTalkError(categoryForStatus(response.status), { status: response.status });
      }
      return response;
    },
  };
}

function validateTurn(turn: ChatTurn): void {
  if (!isNonBlankString(turn.query) || !isNonBlankString(turn.session_id) || !isNonBlankString(turn.message_id)) {
    throw new AgentTalkError("config");
  }
}

/** Send one validated turn and stream its response. Never replays the POST automatically. */
export async function sendAgentTalkTurn(
  options: TransportOptions,
  turn: ChatTurn,
  signal: AbortSignal,
  onEvent: (event: AgentTalkStreamEvent) => void,
  onActivity: () => void,
): Promise<AgentTalkResult> {
  const url = resolveEndpoint(options);
  validateTurn(turn);
  const request = authenticatedRequest(options);
  const init: RequestInit = {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({
      query: turn.query,
      output_format: "json",
      session_id: turn.session_id,
      stream: true,
      stream_format: "sse",
      message_id: turn.message_id,
    }),
  };
  const response = await request.send(new URL(url), init, signal);
  return consumeAgentTalkResponse(response, signal, onEvent, onActivity);
}
