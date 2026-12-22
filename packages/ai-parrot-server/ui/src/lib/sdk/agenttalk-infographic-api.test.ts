import { describe, expect, it, vi } from "vitest";
import {
  downloadInfographicHtml,
  generateStandaloneInfographic,
  loadInfographicCatalogs,
  type InfographicArtifact,
  type InfographicConfig,
  type InfographicWidget,
} from "./agenttalk-infographic-api";
import { AgentTalkError, authenticatedRequest, type TransportOptions } from "./agenttalk-transport";

const BASE = "https://api.example.com";
const HTML_URL = "/api/v1/artifacts/public/1893456000.Ab_c-9/infographic-1.html?session_id=sess-1";

const WIDGETS: InfographicWidget[] = [
  { id: "w1", title: "Revenue", dataset: "sales", metrics: ["revenue"], dimensions: ["region"], context: "Q4" },
  { id: "w2", title: "Churn" },
  { id: "w3", title: "Headcount", dataset: "hr-private" },
];

const CONFIG: InfographicConfig = {
  title: "Quarter",
  template: "executive",
  theme: null,
  language: "es",
  instructions: "Short",
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8" } });
}

function envelope(overrides: Record<string, unknown> = {}, metadata: Record<string, unknown> = {}): unknown {
  return {
    output: HTML_URL,
    output_mode: "infographic",
    artifact_id: "infographic-1",
    ...overrides,
    metadata: { session_id: "sess-1", html_url: HTML_URL, ...metadata },
  };
}

/** Authenticated request over a fake host adapter. */
function adapter(reply: (url: string, init: RequestInit) => Response | Promise<Response>, base = BASE) {
  const send = vi.fn(async (url: string, init: RequestInit) => reply(url, init));
  return { send, request: authenticatedRequest({ apiBase: base, agent: "analyst", request: send }) };
}

function generate(
  request: ReturnType<typeof authenticatedRequest>,
  signal = new AbortController().signal,
): Promise<InfographicArtifact> {
  return generateStandaloneInfographic(request, "analyst", "sess-0", WIDGETS.slice(0, 2), "year=2026", CONFIG, signal);
}

async function category(promise: Promise<unknown>): Promise<string> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof AgentTalkError) return error.category;
    throw error;
  }
  throw new Error("expected AgentTalkError");
}

const ARTIFACT: InfographicArtifact = {
  artifactId: "infographic-1",
  sessionId: "sess/1",
  htmlUrl: new URL(HTML_URL, BASE),
};

describe("standalone infographic requests", () => {
  it("preserves independent catalog outcomes", async () => {
    const { send, request } = adapter((url) =>
      url.includes("/templates")
        ? json({ templates: [{ name: "executive", description: "Board summary" }] })
        : json({ themes: [{ name: "light" }, { primary: "#fff" }] }),
    );
    const catalogs = await loadInfographicCatalogs(request, new AbortController().signal);
    expect(catalogs.templates).toEqual({
      choices: [{ name: "executive", description: "Board summary" }],
      failed: false,
    });
    expect(catalogs.themes).toEqual({ choices: [], failed: true });
    expect(send.mock.calls.map(([url]) => url).sort()).toEqual([
      `${BASE}/api/v1/agents/infographic/templates?detailed=true`,
      `${BASE}/api/v1/agents/infographic/themes?detailed=true`,
    ]);
    expect(send.mock.calls[0][1].method).toBe("GET");

    const denied = adapter((url) => (url.includes("/templates") ? json({}, 403) : json({ themes: [] })));
    const partial = await loadInfographicCatalogs(denied.request, new AbortController().signal);
    expect(partial.templates.failed).toBe(true);
    expect(partial.themes).toEqual({ choices: [], failed: false });
  });

  it("posts only selected semantic data and verifies both envelope variants", async () => {
    const getAccessToken = vi.fn(async () => "secret-token");
    const fetchMock = vi.fn(async (_url: string, _init: RequestInit) =>
      json(envelope({}, { template_name: "executive", theme: "dark" })),
    );
    vi.stubGlobal("fetch", fetchMock);
    try {
      const request = authenticatedRequest({ apiBase: `${BASE}/proxy/`, agent: "a b", getAccessToken });
      const control = document.createElement("input");
      const widgets = [{ ...WIDGETS[0], selectionControl: control, secret: "dom" }, WIDGETS[1]];
      const artifact = await generateStandaloneInfographic(
        request,
        "a b",
        "sess-0",
        widgets,
        "year=2026",
        CONFIG,
        new AbortController().signal,
      );
      expect(artifact).toEqual({
        artifactId: "infographic-1",
        sessionId: "sess-1",
        htmlUrl: new URL(`/proxy${HTML_URL}`, BASE),
        template: "executive",
        theme: "dark",
      });
    } finally {
      vi.unstubAllGlobals();
    }
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE}/proxy/api/v1/agents/chat/a%20b`);
    expect(init.method).toBe("POST");
    expect(init.redirect).toBe("error");
    expect(init.headers).toEqual({
      "Content-Type": "application/json",
      Accept: "application/json",
      Authorization: "Bearer secret-token",
    });
    const body = JSON.parse(init.body as string);
    const { query, message_id: messageId, ...fields } = body;
    expect(fields).toEqual({
      output_mode: "infographic",
      output_format: "json",
      stream: false,
      use_conversation_history: false,
      session_id: "sess-0",
    });
    expect(messageId).toMatch(/^[0-9a-f-]{8,}/);
    expect(JSON.parse(query.slice(query.indexOf("\n") + 1))).toEqual({
      title: "Quarter",
      template: "executive",
      language: "es",
      instructions: "Short",
      filters: "year=2026",
      widgets: [WIDGETS[0], WIDGETS[1]],
    });

    // Inline variant: `output` carries the document; only `metadata.html_url` locates the preview.
    const inline = adapter(() => json(envelope({ output: "<!doctype html><p>x</p>" })));
    const first = await generate(inline.request);
    const second = await generate(inline.request);
    expect(first.htmlUrl.href).toBe(`${BASE}${HTML_URL}`);
    expect(second.artifactId).toBe("infographic-1");
    const ids = inline.send.mock.calls.map(([, sent]) => JSON.parse(sent.body as string).message_id);
    expect(new Set(ids).size).toBe(2);
  });

  it("accepts a scoped signed link and downloads under the agent id it names", async () => {
    const scoped = `${HTML_URL.split("?")[0]}?user_id=7&agent_id=sales_analyst&session_id=sess-1`;
    const { send, request } = adapter((url) =>
      url.includes("/threads/")
        ? new Response("<html></html>", { headers: { "content-type": "text/html" } })
        : json(envelope({}, { html_url: scoped })),
    );
    const artifact = await generate(request);
    expect(artifact.htmlUrl.href).toBe(`${BASE}${scoped}`);
    await downloadInfographicHtml(request, "sales", artifact, new AbortController().signal);
    expect(String(send.mock.calls.at(-1)?.[0])).toContain("agent_id=sales_analyst");
  });

  it("rejects envelopes without a matching signed route and server session", async () => {
    const route = "/api/v1/artifacts/public/1.sig/infographic-1.html";
    const invalid: unknown[] = [
      { output: "I could not do that", metadata: { session_id: "sess-1" } },
      envelope({ output_mode: "default" }),
      envelope({ artifact_id: null }),
      envelope({}, { session_id: "" }),
      envelope({}, { artifact_id: "infographic-2" }),
      envelope({}, { html_url: undefined }),
      envelope({}, { html_url: `https://evil.example.com${route}` }),
      envelope({}, { html_url: `//evil.example.com${route}` }),
      envelope({}, { html_url: `https://user:pw@api.example.com${route}` }),
      envelope({}, { html_url: `${route}#frag` }),
      envelope({}, { html_url: "javascript:alert(1)" }),
      envelope({}, { html_url: "/api/v1/other/1.sig/infographic-1.html" }),
      envelope({}, { html_url: "/api/v1/artifacts/public/1.sig/infographic-2.html" }),
      envelope({}, { html_url: `${route}?session_id=other` }),
    ];
    for (const body of invalid) {
      const { send, request } = adapter(() => json(body));
      expect(await category(generate(request)), JSON.stringify(body)).toBe("malformed");
      expect(send).toHaveBeenCalledTimes(1);
    }
    expect(await category(generate(adapter(() => json({ type: "auth_required" })).request))).toBe("auth-required");
    expect(await category(generate(adapter(() => json({ detail: "x" }, 401)).request))).toBe("unauthorized");
    const failing = generate(adapter(() => json({ error: "stack trace secret" })).request);
    await expect(failing).rejects.toThrow("The agent could not answer right now.");
  });

  it("refuses invalid input and foreign targets before any host code runs", async () => {
    const getAccessToken = vi.fn(async () => "secret-token");
    const options: TransportOptions = { apiBase: BASE, agent: "analyst", getAccessToken };
    const request = authenticatedRequest(options);
    const signal = new AbortController().signal;
    const attempt = (widgets: InfographicWidget[]) =>
      generateStandaloneInfographic(request, "analyst", "sess-0", widgets, "", CONFIG, signal);
    expect(await category(attempt([]))).toBe("config");
    expect(await category(attempt([WIDGETS[0], WIDGETS[0]]))).toBe("config");
    expect(await category(attempt([{ id: "w", title: " " }]))).toBe("config");
    expect(await category(request.send(new URL("https://evil.example.com/x"), {}, signal))).toBe("config");
    expect(getAccessToken).not.toHaveBeenCalled();
  });

  it("downloads the exact document bytes from the authenticated owner route", async () => {
    const document_ = "<!doctype html><p>café 🙂</p>";
    const { send, request } = adapter(
      () => new Response(document_, { headers: { "content-type": "text/html; charset=utf-8" } }),
    );
    const blob = await downloadInfographicHtml(request, "a&b", ARTIFACT, new AbortController().signal);
    expect(blob.type).toBe("text/html");
    const bytes = await new Promise<ArrayBuffer>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.readAsArrayBuffer(blob);
    });
    expect(Array.from(new Uint8Array(bytes))).toEqual(Array.from(new TextEncoder().encode(document_)));
    expect(send.mock.calls[0][0]).toBe(
      `${BASE}/api/v1/threads/sess%2F1/artifacts/infographic-1?agent_id=a%26b&download=1`,
    );
  });

  it("aborts pending authenticated work and rejects redirects and invalid downloads", async () => {
    const download = (request: ReturnType<typeof authenticatedRequest>) =>
      downloadInfographicHtml(request, "analyst", ARTIFACT, new AbortController().signal);
    const html = { "content-type": "text/html" };
    expect(await category(download(adapter(() => json({ artifact: {} })).request))).toBe("malformed");
    expect(await category(download(adapter(() => new Response("", { headers: html })).request))).toBe("malformed");
    expect(await category(download(adapter(() => new Response("no", { status: 404, headers: html })).request))).toBe(
      "not-found",
    );
    expect(await category(download(adapter(() => new Response(null, { status: 302 })).request))).toBe("redirect");
    expect(await category(generate(adapter(() => new Response(null, { status: 302 })).request))).toBe("redirect");

    const never = <T>() => new Promise<T>(() => undefined);
    // Token acquisition.
    const transmit = vi.fn();
    vi.stubGlobal("fetch", transmit);
    try {
      const controller = new AbortController();
      const stuck = authenticatedRequest({ apiBase: BASE, agent: "analyst", getAccessToken: () => never() });
      const pending = category(generate(stuck, controller.signal));
      controller.abort();
      expect(await pending).toBe("stopped");
      expect(transmit).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }

    // Fetch that ignores the signal, then a body that never ends.
    const hanging = () => new Response(new ReadableStream(), { headers: { "content-type": "application/json" } });
    const hangingHtml = () => new Response(new ReadableStream(), { headers: html });
    const cases: Array<(signal: AbortSignal) => Promise<unknown>> = [
      (signal) => generate(adapter(() => never<Response>()).request, signal),
      (signal) => generate(adapter(hanging).request, signal),
      (signal) => downloadInfographicHtml(adapter(hangingHtml).request, "analyst", ARTIFACT, signal),
      (signal) => loadInfographicCatalogs(adapter(hanging).request, signal),
    ];
    for (const run of cases) {
      const controller = new AbortController();
      const pending = category(run(controller.signal));
      await new Promise((resolve) => setTimeout(resolve, 0));
      controller.abort();
      expect(await pending).toBe("stopped");
    }
  });
});
