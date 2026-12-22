import { describe, expect, it, vi } from "vitest";
import {
  generateStandaloneInfographic,
  loadInfographicCatalogs,
  type InfographicArtifact,
  type InfographicConfig,
  type InfographicWidget,
} from "./agenttalk-infographic-api";
import { AgentTalkError, authenticatedRequest, type TransportOptions } from "./agenttalk-transport";

const BASE = "https://api.example.com";
const HTML = "<!doctype html><html><body>Revenue</body></html>";

const WIDGETS: InfographicWidget[] = [
  { id: "w1", title: "Revenue", dataset: "sales", metrics: ["revenue"], dimensions: ["region"], context: "Q4" },
  { id: "w2", title: "Churn" },
  { id: "w3", title: "Headcount", dataset: "hr-private" },
];

const CONFIG: InfographicConfig = {
  title: "Quarter",
  template: "executive",
  theme: "dark",
  language: "es",
  instructions: "Short",
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8" } });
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

  it("sends selected KPI references to InfographicTalk and receives rendered HTML", async () => {
    const getAccessToken = vi.fn(async () => "secret-token");
    const fetchMock = vi.fn(async (_url: string, _init: RequestInit) =>
      new Response(HTML, { headers: { "content-type": "text/html;charset=utf-8" } }),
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
        html: HTML,
        template: "executive",
        theme: "dark",
      });
    } finally {
      vi.unstubAllGlobals();
    }
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE}/proxy/api/v1/agents/infographic/a%20b?format=html`);
    expect(init.method).toBe("POST");
    expect(init.redirect).toBe("error");
    expect(init.headers).toEqual({
      "Content-Type": "application/json",
      Accept: "text/html",
      Authorization: "Bearer secret-token",
    });
    const body = JSON.parse(init.body as string);
    const { query, ...fields } = body;
    expect(fields).toEqual({
      template: "executive",
      theme: "dark",
      use_vector_context: false,
      use_conversation_history: false,
      session_id: "sess-0",
    });
    expect(JSON.parse(query.slice(query.indexOf("\n") + 1))).toEqual({
      title: "Quarter",
      language: "es",
      instructions: "Short",
      filters: "year=2026",
      widgets: [WIDGETS[0], WIDGETS[1]],
    });

  });

  it("rejects JSON and empty HTML responses", async () => {
    expect(await category(generate(adapter(() => json({ response: "Plain answer" })).request))).toBe("malformed");
    const empty = adapter(() => new Response("", { headers: { "content-type": "text/html" } }));
    expect(await category(generate(empty.request))).toBe("malformed");
    expect(await category(generate(adapter(() => json({}, 401)).request))).toBe("unauthorized");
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

  it("aborts pending authenticated work and rejects redirects", async () => {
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
    const hangingHtml = () => new Response(new ReadableStream(), { headers: { "content-type": "text/html" } });
    const cases: Array<(signal: AbortSignal) => Promise<unknown>> = [
      (signal) => generate(adapter(() => never<Response>()).request, signal),
      (signal) => generate(adapter(hangingHtml).request, signal),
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
