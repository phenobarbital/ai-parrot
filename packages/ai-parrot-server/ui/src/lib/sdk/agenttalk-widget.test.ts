// @vitest-environment jsdom
/// <reference types="node" />
import { describe, it, expect, vi, afterEach } from "vitest";
import DOMPurify from "dompurify";
import { readFileSync } from "node:fs";
import { resolve as resolvePath } from "node:path";
import { create, createWidgetSelection, markdownToHtml, type AgentTalkWidget, type WidgetOptions } from "./agenttalk-widget";
import { AgentTalkError, type AgentTalkRequest } from "./agenttalk-transport";

const encoder = new TextEncoder();
const SSE_HEADERS = { "content-type": "text/event-stream" };

/** One SSE frame. */
function frame(event: string, payload: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(payload)}\n\n`;
}

/** A complete, valid SSE answer that ends with `done`. */
function answer(text: string): Response {
  return new Response(
    frame("chunk", { text }) +
      frame("message", { output: text, metadata: { turn_id: "turn-1", session_id: "server-session" } }) +
      frame("done", {}),
    { headers: SSE_HEADERS },
  );
}

/** An SSE body that stays open until the caller aborts. */
function hanging(initial: string): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(initial));
    },
  });
  return new Response(stream, { headers: SSE_HEADERS });
}

const widgets: AgentTalkWidget[] = [];
const hosts: HTMLElement[] = [];

/** Mount a widget with a fake request adapter and return its shadow root and host. */
function mount(overrides: Partial<WidgetOptions> = {}) {
  const before = document.querySelectorAll("[data-agenttalk-host]").length;
  const request = vi.fn(async (_url: string, _init: RequestInit) => answer("Hello"));
  const widget = create({
    agent: "analyst",
    apiBase: "https://agents.example.com",
    request: request as unknown as AgentTalkRequest,
    ...overrides,
  });
  widgets.push(widget);
  const host = document.querySelectorAll<HTMLElement>("[data-agenttalk-host]")[before];
  hosts.push(host);
  const root = host.shadowRoot as ShadowRoot;
  return { widget, host, root, request };
}

function buttonByText(root: ShadowRoot, text: string): HTMLButtonElement {
  const found = Array.from(root.querySelectorAll<HTMLButtonElement>("button")).find(
    (button) => button.textContent === text,
  );
  if (found === undefined) throw new Error(`no button ${text}`);
  return found;
}

function chatButton(root: ShadowRoot): HTMLButtonElement {
  return root.querySelector<HTMLButtonElement>('button[aria-controls="agenttalk-panel"]') as HTMLButtonElement;
}

function statusText(root: ShadowRoot): string {
  return root.querySelector(".status")?.textContent ?? "";
}

afterEach(() => {
  for (const widget of widgets.splice(0)) widget.destroy();
  for (const host of hosts.splice(0)) host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("markdownToHtml", () => {
  it("returns an empty fragment for null, undefined and empty input", () => {
    expect(markdownToHtml(null)).toBe("");
    expect(markdownToHtml(undefined)).toBe("");
    expect(markdownToHtml("")).toBe("");
  });

  it("rejects other runtime types with a TypeError", () => {
    expect(() => markdownToHtml(42 as unknown as string)).toThrow(TypeError);
    expect(() => markdownToHtml({} as unknown as string)).toThrow(TypeError);
  });

  it("renders headings, lists, emphasis and GFM tables with the table wrapper", () => {
    const html = markdownToHtml("## Summary\n\n- **42** visits\n\nIntro\n| Name | Count |\n|---|---|\n| A | 1 |");
    const holder = document.createElement("div");
    holder.innerHTML = html;
    expect(holder.querySelector("h2")?.textContent).toBe("Summary");
    expect(holder.querySelector("li strong")?.textContent).toBe("42");
    expect(holder.querySelector("div.chat-table-wrapper > table")).not.toBeNull();
    expect(holder.querySelector("td")?.textContent).toBe("A");
  });

  it("removes scripts, images, SVG, style, ids, names, event handlers and unsafe links", () => {
    const dirty =
      '<script>alert(1)</script><img src="x" onerror="alert(1)"><svg><circle r="1"/></svg>' +
      '<div style="color:red" id="victim" name="x">Text</div>' +
      '<a href="javascript:alert(1)" onclick="alert(1)">bad</a> <a href="https://example.com/a">good</a>';
    const holder = document.createElement("div");
    holder.innerHTML = markdownToHtml(dirty);
    expect(holder.querySelector("script, img, svg, style")).toBeNull();
    expect(holder.querySelector("[id], [name], [style], [onclick]")).toBeNull();
    expect(holder.querySelector('a[href^="javascript"]')).toBeNull();
    expect(holder.querySelector('a[href="https://example.com/a"]')).not.toBeNull();
  });

  it("returns an empty fragment when the sanitizer fails", () => {
    // Every sanitize call fails, including the second pass after the shared renderer's own fallback.
    vi.spyOn(DOMPurify, "sanitize").mockImplementation(() => {
      throw new Error("boom");
    });
    expect(markdownToHtml("# Title")).toBe("");
  });
});

describe("create and panel lifecycle", () => {
  it("makes no request until a question is sent", () => {
    const { widget, request } = mount();
    widget.open();
    widget.close();
    widget.toggle();
    expect(request).not.toHaveBeenCalled();
  });

  it("validates configuration synchronously", () => {
    expect(() => create({ agent: "analyst", apiBase: "http://evil.example.com" })).toThrow(AgentTalkError);
    expect(() =>
      create({
        agent: "analyst",
        apiBase: "https://agents.example.com",
        request: vi.fn(),
        getAccessToken: async () => null,
      }),
    ).toThrow(AgentTalkError);
  });

  it("registers the infographic panel only when enabled", () => {
    const disabled = mount();
    expect(disabled.root.querySelector('button[aria-label="Create Infographic"]')).toBeNull();

    const selectionMode = vi.fn();
    const enabled = mount({
      infographic: {
        getWidgets: () => [{ id: "sales", title: "Sales" }],
        onSelectionModeChange: selectionMode,
      },
    });
    const infographicButton = enabled.root.querySelector<HTMLButtonElement>(
      'button[aria-label="Create Infographic"]',
    );
    expect(infographicButton).not.toBeNull();
    expect(() =>
      enabled.widget.addPanel({ id: "infographic", label: "Duplicate", render: () => undefined }),
    ).toThrow(/duplicate/);
    infographicButton?.click();
    expect(selectionMode).toHaveBeenLastCalledWith(true);
    chatButton(enabled.root).click();
    expect(selectionMode).toHaveBeenLastCalledWith(false);
    enabled.widget.destroy();
    expect(enabled.root.querySelector("dialog")).toBeNull();
  });

  /** Mount with a fake adapter whose infographic POST is answered by `generate`. */
  function mountInfographic(generate: (signal: AbortSignal) => Promise<Response>, timeoutMs?: number) {
    const signals: AbortSignal[] = [];
    const request = vi.fn(async (url: string, init: RequestInit) => {
      const catalog = /\/infographic\/(templates|themes)/.exec(url)?.[1];
      if (catalog !== undefined) {
        return new Response(JSON.stringify({ [catalog]: [] }), { headers: { "content-type": "application/json" } });
      }
      signals.push(init.signal as AbortSignal);
      return generate(init.signal as AbortSignal);
    });
    const mounted = mount({
      request: request as unknown as AgentTalkRequest,
      infographic: { getWidgets: () => [{ id: "sales", title: "Sales" }], timeoutMs },
    });
    mounted.widget.openPanel("infographic");
    return { ...mounted, signals };
  }

  const never = () => new Promise<Response>(() => undefined);

  it.each([
    ["panel switch", (widget: AgentTalkWidget) => widget.openPanel("agenttalk")],
    ["close", (widget: AgentTalkWidget) => widget.close()],
    ["destroy", (widget: AgentTalkWidget) => widget.destroy()],
  ])("aborts a pending generation on %s", async (_name, leave) => {
    const { widget, root, signals } = mountInfographic(never);
    buttonByText(root, "Generate Infographic").click();
    await vi.waitFor(() => expect(signals).toHaveLength(1));
    expect(signals[0].aborted).toBe(false);
    leave(widget);
    expect(signals[0].aborted).toBe(true);
  });

  it("times out a generation and releases the chat", async () => {
    const { root, signals } = mountInfographic(never, 20);
    buttonByText(root, "Generate Infographic").click();
    await vi.waitFor(() =>
      expect(root.querySelector(".infographic-status")?.textContent).toBe("The infographic took too long to generate."),
    );
    expect(signals[0].aborted).toBe(true);
    expect(buttonByText(root, "Generate Infographic").disabled).toBe(false);
  });

  it("says what to do when the reply holds no infographic", async () => {
    const reply = async () =>
      new Response(JSON.stringify({ response: "Just text" }), { headers: { "content-type": "application/json" } });
    const { root } = mountInfographic(reply);
    buttonByText(root, "Generate Infographic").click();
    await vi.waitFor(() =>
      expect(root.querySelector(".infographic-status")?.textContent).toContain("did not return an infographic"),
    );
  });

  it("offers Generate only for a selection the user has seen", async () => {
    let widgets = [{ id: "sales", title: "Sales" }];
    const { widget, root, request } = mount({ infographic: { getWidgets: () => widgets } });
    widget.openPanel("infographic");
    const generate = buttonByText(root, "Generate Infographic");
    const choice = root.querySelector<HTMLInputElement>(".infographic-widgets input") as HTMLInputElement;
    choice.click();
    expect(generate.disabled).toBe(true);
    choice.click();
    expect(generate.disabled).toBe(false);

    widgets = [{ id: "payroll", title: "Payroll" }];
    generate.click();
    expect(root.querySelector(".infographic-status")?.textContent).toContain("widgets changed");
    expect(generate.disabled).toBe(true);
    expect(request.mock.calls.filter(([, init]) => init.method === "POST")).toHaveLength(0);
  });

  it("cancels a generation with the Cancel button", () => {
    const signals: AbortSignal[] = [];
    const request = vi.fn((_url: string, init: RequestInit) => {
      if (init.method !== "POST") return Promise.resolve(new Response("{}", { status: 500 }));
      signals.push(init.signal as AbortSignal);
      return new Promise<Response>(() => undefined);
    });
    const { widget, root } = mount({ request, infographic: { getWidgets: () => [{ id: "sales", title: "Sales" }] } });
    widget.openPanel("infographic");
    buttonByText(root, "Generate Infographic").click();
    buttonByText(root, "Cancel").click();
    expect(signals[0]?.aborted).toBe(true);
    expect(buttonByText(root, "Generate Infographic").disabled).toBe(false);
  });

  it("does not show a host callback's exception text", () => {
    const { widget, root } = mount({
      infographic: {
        getWidgets: () => [{ id: "sales", title: "Sales" }],
        getContext: () => {
          throw new Error("secret connection string");
        },
      },
    });
    widget.openPanel("infographic");
    buttonByText(root, "Generate Infographic").click();
    expect(root.querySelector(".infographic-status")?.textContent).toBe("Could not read dashboard filters.");
  });

  it("closes only the preview on Escape", async () => {
    const reply = async () => new Response("<html>Preview</html>", { headers: { "content-type": "text/html" } });
    const { root } = mountInfographic(reply);
    buttonByText(root, "Generate Infographic").click();
    const dialog = root.querySelector("dialog") as HTMLDialogElement;
    await vi.waitFor(() => expect(dialog.hasAttribute("open")).toBe(true));
    buttonByText(root, "Close").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(dialog.hasAttribute("open")).toBe(false);
    const toggle = root.querySelector('button[aria-label="Create Infographic"]');
    expect(toggle?.getAttribute("aria-expanded")).toBe("true");
  });

  it("serializes chat and infographic turns across reset", async () => {
    let resolveGeneration!: (response: Response) => void;
    const generation = new Promise<Response>((resolve) => {
      resolveGeneration = resolve;
    });
    const request = vi.fn(async (url: string, init: RequestInit) => {
      if (url.includes("/infographic/templates")) {
        return new Response(JSON.stringify({ templates: [] }), { headers: { "content-type": "application/json" } });
      }
      if (url.includes("/infographic/themes")) {
        return new Response(JSON.stringify({ themes: [] }), { headers: { "content-type": "application/json" } });
      }
      if (url.includes("/infographic/")) return generation;
      return answer("Fresh answer");
    });
    const { widget, root } = mount({
      request: request as unknown as AgentTalkRequest,
      infographic: { getWidgets: () => [{ id: "sales", title: "Sales" }] },
    });
    widget.openPanel("infographic");
    buttonByText(root, "Generate Infographic").click();
    await vi.waitFor(() =>
      expect(request.mock.calls.some(([url, init]) => url.includes("/infographic/") && init.method === "POST")).toBe(true),
    );
    await expect(widget.send("blocked")).rejects.toThrow(/in progress/);

    widget.newConversation();
    resolveGeneration(new Response("<html>Late</html>", { headers: { "content-type": "text/html" } }));
    await widget.send("fresh");
    expect(root.querySelector("dialog")?.hasAttribute("open")).toBe(false);
    expect(root.querySelectorAll(".msg.user")).toHaveLength(1);
    expect(root.querySelector(".msg.user")?.textContent).toBe("fresh");
  });

  it("keeps the toolbar button and open() on one panel with synchronised aria-expanded", () => {
    const onOpenChange = vi.fn();
    const { widget, root } = mount({ onOpenChange });
    const button = chatButton(root);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    widget.open();
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(onOpenChange).toHaveBeenLastCalledWith(true);
    button.click();
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
    widget.toggle();
    expect(button.getAttribute("aria-expanded")).toBe("true");
  });

  it("returns focus to an external trigger on Escape", () => {
    const trigger = document.createElement("button");
    document.body.append(trigger);
    trigger.focus();
    const { widget, root } = mount();
    widget.open();
    const input = root.querySelector("textarea") as HTMLTextAreaElement;
    expect(root.activeElement).toBe(input);
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, composed: true }));
    expect(chatButton(root).getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(trigger);
    trigger.remove();
  });

  it("moves focus among toolbar buttons with the arrow keys", () => {
    const { widget, root } = mount();
    widget.addAction({ id: "export", label: "Export", onClick: vi.fn() });
    const chat = chatButton(root);
    chat.focus();
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true, composed: true }));
    expect(root.activeElement).toBe(root.querySelector('button[aria-label="Export"]'));
  });

  it("runs host actions, rejects duplicate and reserved ids, and closes removed panels", () => {
    const { widget, root } = mount();
    const onClick = vi.fn();
    widget.addAction({ id: "export", label: "Export", onClick });
    root.querySelector<HTMLButtonElement>('button[aria-label="Export"]')?.click();
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(() => widget.addPanel({ id: "export", label: "Again", render: () => undefined })).toThrow(/duplicate/);
    expect(() => widget.addAction({ id: "agenttalk", label: "Reserved", onClick })).toThrow(/reserved/);

    const cleanup = vi.fn();
    const remove = widget.addPanel({
      id: "infographic",
      label: "Infographic",
      render: (container) => {
        container.textContent = "Host content";
        return cleanup;
      },
    });
    widget.openPanel("infographic");
    expect((root.querySelector("#infographic-panel") as HTMLElement).hidden).toBe(false);
    expect((root.querySelector(".chat-panel") as HTMLElement).hidden).toBe(true);
    remove();
    expect(cleanup).toHaveBeenCalledTimes(1);
    expect(root.querySelector("#infographic-panel")).toBeNull();
    expect(chatButton(root).getAttribute("aria-expanded")).toBe("false");
  });

  it("keeps independent instances and cleans up on destroy", () => {
    const first = mount();
    const second = mount();
    first.widget.open();
    expect((first.root.querySelector(".chat-panel") as HTMLElement).hidden).toBe(false);
    expect((second.root.querySelector(".chat-panel") as HTMLElement).hidden).toBe(true);

    const cleanup = vi.fn();
    first.widget.addPanel({ id: "extra", label: "Extra", render: () => cleanup });
    first.widget.destroy();
    expect(cleanup).toHaveBeenCalledTimes(1);
    expect(first.host.isConnected).toBe(false);
    expect(second.host.isConnected).toBe(true);
  });

  it("finishes destroy when a host panel cleanup throws", () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const { widget, host } = mount();
    const later = vi.fn();
    widget.addPanel({
      id: "broken",
      label: "Broken",
      render: () => () => {
        throw new Error("boom");
      },
    });
    widget.addPanel({ id: "later", label: "Later", render: () => later });
    expect(() => widget.destroy()).not.toThrow();
    expect(later).toHaveBeenCalledTimes(1);
    expect(host.isConnected).toBe(false);
  });
});

describe("turns", () => {
  it("streams an answer, appends context and keeps user text as plain text", async () => {
    const { widget, root, request } = mount({ getContext: () => ({ text: "Period: Q1" }) });
    request.mockImplementationOnce(async () =>
      new Response(
        frame("chunk", { text: "Hello **world**" }) +
          frame("message", { output: "Hello **world**", metadata: { turn_id: "t1", session_id: "s1" } }) +
          frame("done", {}),
        { headers: SSE_HEADERS },
      ),
    );
    await widget.send("<b>hi</b>");
    const [url, init] = request.mock.calls[0];
    expect(url).toBe("https://agents.example.com/api/v1/agents/chat/analyst");
    expect(JSON.parse(String(init.body)).query).toBe("<b>hi</b>\n\nContext:\nPeriod: Q1");
    const user = root.querySelector(".msg.user") as HTMLElement;
    expect(user.textContent).toBe("<b>hi</b>");
    expect(user.querySelector("b")).toBeNull();
    expect(root.querySelector(".msg.assistant strong")?.textContent).toBe("world");
    expect(statusText(root)).toBe("Answer complete.");
  });

  it("keeps the partial answer when the user stops", async () => {
    const { widget, root, request } = mount();
    request.mockImplementationOnce(async () => hanging(frame("chunk", { text: "Partial" })));
    const pending = widget.send("Question");
    await vi.waitFor(() => expect(root.querySelector(".msg.assistant")?.textContent?.trim()).toBe("Partial"));
    buttonByText(root, "Stop").click();
    await pending;
    expect(statusText(root)).toBe("The answer was stopped.");
    expect(root.querySelector(".msg.assistant")?.textContent?.trim()).toBe("Partial");
  });

  it("fails with a timeout after the silence window elapses", async () => {
    vi.useFakeTimers();
    try {
      const { widget, root, request } = mount({ timeoutMs: 1000 });
      request.mockImplementationOnce(async () => hanging(frame("chunk", { text: "Slow" })));
      const pending = widget.send("Question");
      await vi.advanceTimersByTimeAsync(1000);
      await pending;
      expect(statusText(root)).toBe("The agent took too long to answer.");
    } finally {
      vi.useRealTimers();
    }
  });

  it("discards stale output after a new conversation starts", async () => {
    const { widget, root, request } = mount();
    request.mockImplementationOnce(async () => hanging(frame("chunk", { text: "Old" })));
    const pending = widget.send("Question");
    await vi.waitFor(() => expect(root.querySelector(".msg.assistant")?.textContent?.trim()).toBe("Old"));
    widget.newConversation();
    await pending;
    expect(root.querySelectorAll(".msg").length).toBe(0);
    expect(statusText(root)).toBe("");
  });

  it("offers a manual retry with a duplication notice and never replays automatically", async () => {
    const { widget, root, request } = mount();
    request.mockImplementationOnce(async () => new Response("upstream detail", { status: 500 }));
    await widget.send("Question");
    expect(request).toHaveBeenCalledTimes(1);
    expect(statusText(root)).toBe("The agent could not answer right now.");
    expect(statusText(root)).not.toContain("upstream detail");
    expect(buttonByText(root, "Retry").hidden).toBe(false);

    buttonByText(root, "Retry").click();
    await vi.waitFor(() => expect(statusText(root)).toBe("Answer complete."));
    expect(request).toHaveBeenCalledTimes(2);
    expect(root.querySelector(".notice")?.textContent).toContain("duplicate");
  });

  it("renders malicious model output safely", async () => {
    const { widget, root, request } = mount();
    const text = '<img src=x onerror="alert(1)"> **safe** <a href="javascript:alert(1)">x</a>';
    request.mockImplementationOnce(async () => answer(text));
    await widget.send("Question");
    const assistant = root.querySelector(".msg.assistant") as HTMLElement;
    expect(assistant.querySelector("img")).toBeNull();
    expect(assistant.querySelector('a[href^="javascript"]')).toBeNull();
    expect(assistant.querySelector("strong")?.textContent).toBe("safe");
  });

  it("does not follow an auth_required status and reports it as actionable", async () => {
    const { widget, root, request } = mount();
    request.mockImplementationOnce(async () => new Response(frame("auth_required", { turn_id: "t9" }), { headers: SSE_HEADERS }));
    await widget.send("Question");
    expect(request).toHaveBeenCalledTimes(1);
    expect(statusText(root)).toBe("The agent needs an extra authorization that this chat cannot collect.");
  });
});

describe("Explain chat turns", () => {
  it("accepts a class-based selection adapter", async () => {
    class Adapter {
      private readonly title = "Store visits";
      readonly modes: boolean[] = [];
      getWidgets() {
        return [{ id: "visits", title: this.title, context: "4,910" }];
      }
      getContext() {
        return { text: `Scope of ${this.title}` };
      }
      onSelectionModeChange(active: boolean) {
        this.modes.push(active);
      }
    }
    const adapter = new Adapter();
    const { root, request } = mount({ explain: adapter });
    root.querySelector<HTMLButtonElement>('button[aria-label="Insights"]')?.click();
    root.querySelector<HTMLInputElement>('#explain-panel .infographic-widgets input[type="checkbox"]')?.click();
    buttonByText(root, "Explain selected").click();

    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    const { query } = JSON.parse(String(request.mock.calls[0][1].body)) as { query: string };
    expect(JSON.parse(query.slice(query.indexOf("\n") + 1))).toEqual({
      filters: "Scope of Store visits",
      widgets: [{ id: "visits", title: "Store visits", context: "4,910" }],
    });
    expect(adapter.modes).toEqual([true, false]);
  });

  const explainWidgets = () => [
    {
      id: "visits-table",
      title: "Store visits",
      dataset: "visits",
      metrics: ["visit_count"],
      dimensions: ["store"],
      context: JSON.stringify([["Store", "Visits"], ["North", 12], ["South", 0]]),
    },
    {
      id: "trend-chart",
      title: "Visit trend",
      context: JSON.stringify({ series: [{ name: "Visits", data: [4, 8, 0] }] }),
    },
  ];

  function explainButton(root: ShadowRoot): HTMLButtonElement {
    return root.querySelector<HTMLButtonElement>('button[aria-label="Insights"]') as HTMLButtonElement;
  }

  function selectAllExplain(root: ShadowRoot): void {
    explainButton(root).click();
    root.querySelector<HTMLInputElement>('#explain-panel .infographic-widgets input[type="checkbox"]')?.click();
  }

  it("replays the original snapshot with a fresh message ID", async () => {
    let filters = "Month: October";
    let currentWidgets = explainWidgets();
    const { widget, root, request } = mount({
      getContext: () => ({ text: "Ordinary context" }),
      infographic: { getWidgets: () => currentWidgets },
      explain: { getWidgets: () => currentWidgets, getContext: () => ({ text: filters }) },
    });
    request.mockImplementationOnce(async () => new Response("failed", { status: 500 }));

    selectAllExplain(root);
    const focus = "Compare store visits with the trend.";
    root.querySelector<HTMLInputElement>('#explain-panel input[type="text"]')!.value = focus;
    expect(request).not.toHaveBeenCalled();
    buttonByText(root, "Explain selected").click();
    await vi.waitFor(() => expect(buttonByText(root, "Retry").hidden).toBe(false));
    const first = JSON.parse(String(request.mock.calls[0][1].body)) as {
      query: string;
      session_id: string;
      message_id: string;
    };
    const firstPayload = JSON.parse(first.query.slice(first.query.indexOf("\n") + 1));
    expect(firstPayload).toEqual({ filters: "Month: October", widgets: explainWidgets(), focus });
    expect(request.mock.calls[0][0]).toBe("https://agents.example.com/api/v1/agents/chat/analyst");
    expect(request.mock.calls.some(([url]) => url.includes("/infographic/"))).toBe(false);

    filters = "Month: November";
    currentWidgets = explainWidgets().map((item) => ({ ...item, context: `fresh:${item.context}` }));
    buttonByText(root, "Retry").click();
    await vi.waitFor(() => expect(statusText(root)).toBe("Answer complete."));
    const second = JSON.parse(String(request.mock.calls[1][1].body)) as {
      query: string;
      session_id: string;
      message_id: string;
    };
    expect(second.query).toBe(first.query);
    expect(second.session_id).toBe(first.session_id);
    expect(second.message_id).not.toBe(first.message_id);
    expect(Array.from(root.querySelectorAll(".msg.user"), (message) => message.textContent)).toEqual([
      `Insights: Store visits, Visit trend\n${focus}`,
      `Insights: Store visits, Visit trend\n${focus}`,
    ]);
    expect(root.querySelector(".msg.assistant")?.textContent?.trim()).toBe("Hello");

    await widget.send("Which store needs attention?");
    const followUp = JSON.parse(String(request.mock.calls[2][1].body)) as { query: string; session_id: string };
    expect(followUp.query).toBe("Which store needs attention?\n\nContext:\nOrdinary context");
    expect(followUp.session_id).toBe("server-session");

    explainButton(root).click();
    root.querySelectorAll<HTMLInputElement>('#explain-panel .infographic-widgets input[type="checkbox"]')[1].click();
    buttonByText(root, "Explain selected").click();
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    const fresh = JSON.parse(String(request.mock.calls[3][1].body)) as { query: string; session_id: string };
    const freshPayload = JSON.parse(fresh.query.slice(fresh.query.indexOf("\n") + 1));
    expect(freshPayload.focus).toBeUndefined();
    expect(freshPayload.filters).toBe("Month: November");
    expect(freshPayload.widgets).toEqual([currentWidgets[0]]);
    expect(fresh.session_id).toBe("server-session");
    expect(request.mock.calls.map(([url]) => url)).toEqual(Array(4).fill(request.mock.calls[0][0]));
  });

  it.each([
    {
      name: "401",
      response: () => new Response("private detail", { status: 401 }),
      expected: "Your session is not authorized for this agent. Sign in again, then retry.",
      retryHidden: false,
    },
    {
      name: "unsafe authorization request",
      response: () =>
        new Response(frame("auth_required", { auth_required: {}, retry_safe: false }), { headers: SSE_HEADERS }),
      expected: "The agent needs an extra authorization that this chat cannot collect.",
      retryHidden: true,
    },
    {
      name: "oversized snapshot",
      response: () => new Response("too large", { status: 413 }),
      expected: "Select fewer widgets and try again.",
      retryHidden: true,
    },
  ])("handles $name without exposing transport details", async ({ response, expected, retryHidden }) => {
    const { root, request } = mount({ explain: { getWidgets: explainWidgets } });
    request.mockImplementationOnce(async () => response());
    selectAllExplain(root);
    buttonByText(root, "Explain selected").click();

    await vi.waitFor(() => expect(statusText(root)).toBe(expected));
    expect(statusText(root)).not.toContain("private detail");
    expect(statusText(root)).not.toContain("too large");
    expect(buttonByText(root, "Retry").hidden).toBe(retryHidden);
  });

  it("rejects a busy Explain, stops it, and ignores late responses after reset and destroy", async () => {
    const { widget, host, root, request } = mount({ explain: { getWidgets: explainWidgets } });
    request.mockImplementationOnce(async () => hanging(frame("chunk", { text: "Partial explanation" })));
    selectAllExplain(root);
    expect(request).not.toHaveBeenCalled();
    buttonByText(root, "Explain selected").click();
    await vi.waitFor(() => expect(root.querySelector(".msg.assistant")?.textContent).toContain("Partial explanation"));

    selectAllExplain(root);
    buttonByText(root, "Explain selected").click();
    await vi.waitFor(() =>
      expect(root.querySelector("#explain-panel .infographic-status")?.textContent).toBe(
        "Could not send the question. Wait for any current request, then try again.",
      ),
    );
    expect(request).toHaveBeenCalledTimes(1);

    widget.open();
    expect(buttonByText(root, "Stop").hidden).toBe(false);
    buttonByText(root, "Stop").click();
    await vi.waitFor(() => expect(statusText(root)).toBe("The answer was stopped."));

    /** Submit an Explain whose response arrives only when the returned function runs. */
    async function submitDeferred(): Promise<() => Promise<void>> {
      let resolve: (response: Response) => void = () => undefined;
      const pending = new Promise<Response>((done) => {
        resolve = done;
      });
      request.mockImplementationOnce(() => pending);
      const calls = request.mock.calls.length;
      selectAllExplain(root);
      buttonByText(root, "Explain selected").click();
      await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(calls + 1));
      return async () => {
        resolve(answer("Late explanation"));
        await new Promise((done) => setTimeout(done, 0));
      };
    }

    let deliver = await submitDeferred();
    widget.newConversation();
    expect(request.mock.calls.at(-1)?.[1].signal?.aborted).toBe(true);
    await deliver();
    expect(root.querySelector(".msg")).toBeNull();
    expect(statusText(root)).toBe("");

    deliver = await submitDeferred();
    const log = root.querySelector(".log") as HTMLElement;
    widget.destroy();
    expect(request.mock.calls.at(-1)?.[1].signal?.aborted).toBe(true);
    await deliver();
    expect(log.textContent).not.toContain("Late explanation");
    expect(host.isConnected).toBe(false);
  });

  it("switches both panels over one dashboard adapter without duplicating checkboxes or leaking callbacks", () => {
    const report = document.createElement("main");
    const markup =
      '<div class="widget" data-widget-id="visits" data-widget-title="Visits" data-widget-value="12"></div>' +
      '<div class="widget" data-widget-id="audits" data-widget-title="Audits" data-widget-value="4"></div>';
    report.innerHTML = markup;
    document.body.append(report);
    hosts.push(report);

    // Track every listener bound to an injected report checkbox until it is removed.
    const listeners = new Map<EventTarget, Set<unknown>>();
    const { addEventListener, removeEventListener } = EventTarget.prototype;
    vi.spyOn(HTMLInputElement.prototype, "addEventListener").mockImplementation(function (
      this: HTMLInputElement,
      type: string,
      handler: EventListenerOrEventListenerObject,
    ) {
      if (this.className === "agenttalk-widget-select") {
        listeners.set(this, (listeners.get(this) ?? new Set()).add(handler));
      }
      addEventListener.call(this, type, handler);
    });
    vi.spyOn(HTMLInputElement.prototype, "removeEventListener").mockImplementation(function (
      this: HTMLInputElement,
      type: string,
      handler: EventListenerOrEventListenerObject,
    ) {
      listeners.get(this)?.delete(handler);
      removeEventListener.call(this, type, handler);
    });
    const liveListeners = (): number => Array.from(listeners.values()).reduce((sum, set) => sum + set.size, 0);

    const selection = createWidgetSelection(report);
    const rerenders: Array<ReturnType<typeof vi.fn>> = [];
    let subscribed = 0;
    const selectionMode = vi.fn();
    const adapter = {
      ...selection,
      onSelectionModeChange: selectionMode,
      onWidgetsChanged: (refresh: () => void) => {
        const spy = vi.fn(refresh);
        rerenders.push(spy);
        subscribed += 1;
        const off = selection.onWidgetsChanged?.(spy);
        return () => {
          subscribed -= 1;
          off?.();
        };
      },
    };
    const { widget, root } = mount({ infographic: adapter, explain: adapter });
    const toolbar = Array.from(root.querySelectorAll<HTMLButtonElement>("button.edge-btn"));
    const [, explain, infographic] = toolbar;
    expect(toolbar.map((button) => button.getAttribute("aria-label"))).toEqual([
      "AgentTalk",
      "Insights",
      "Create Infographic",
    ]);
    const controlsPerWidget = (): number[] =>
      Array.from(report.querySelectorAll(".widget"), (node) => node.querySelectorAll('input[type="checkbox"]').length);
    const expectActive = (id: "infographic" | "explain"): void => {
      expect(controlsPerWidget()).toEqual([1, 1]);
      expect(subscribed).toBe(1);
      expect(liveListeners()).toBe(2);
      // "Select all" plus one choice per widget.
      expect(root.querySelectorAll(`#${id}-panel .infographic-widgets input[type="checkbox"]`)).toHaveLength(3);
    };
    const expectReleased = (): void => {
      expect(controlsPerWidget()).toEqual([0, 0]);
      expect(subscribed).toBe(0);
      expect(liveListeners()).toBe(0);
    };

    toolbar[0].focus();
    toolbar[0].dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    expect(root.activeElement).toBe(infographic);
    infographic.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true }));
    expect(root.activeElement).toBe(explain);

    explain.click();
    expect(selectionMode.mock.calls).toEqual([[true]]);
    expectActive("explain");
    for (const [button, id] of [
      [infographic, "infographic"],
      [explain, "explain"],
      [infographic, "infographic"],
      [explain, "explain"],
    ] as const) {
      selectionMode.mockClear();
      button.click();
      // The panel being left releases the adapter before the new one activates it.
      expect(selectionMode.mock.calls).toEqual([[false], [true]]);
      expectActive(id);
    }

    report.innerHTML = markup;
    adapter.refresh();
    expect(rerenders.at(-1)).toHaveBeenCalledTimes(1);
    expectActive("explain");

    explain.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, composed: true }));
    expect(explain.getAttribute("aria-expanded")).toBe("false");
    expect(root.activeElement).toBe(explain);
    expectReleased();

    infographic.click();
    expectActive("infographic");
    widget.close();
    expectReleased();

    explain.click();
    widget.newConversation();
    expect(toolbar[0].getAttribute("aria-expanded")).toBe("true");
    expectReleased();

    explain.click();
    expectActive("explain");
    widget.destroy();
    expectReleased();
    for (const spy of rerenders) spy.mockClear();
    adapter.refresh();
    for (const spy of rerenders) expect(spy).not.toHaveBeenCalled();

    const explainOnly = mount({ explain: { getWidgets: explainWidgets } });
    expect(explainOnly.root.querySelector('button[aria-label="Insights"]')).not.toBeNull();
    expect(explainOnly.root.querySelector('button[aria-label="Create Infographic"]')).toBeNull();
    const optedOut = mount({ infographic: { getWidgets: explainWidgets } });
    expect(optedOut.root.querySelector('button[aria-label="Insights"]')).toBeNull();
  });
});

describe("Verizon report infographic", () => {
  it("submits the current checked chart and table to Infographic and Explain", async () => {
    const html = readFileSync(resolvePath(__dirname,
      "../../../../../../examples/auth_ui/verizon_visits_executive_narrative.html"), "utf8");
    const page = new DOMParser().parseFromString(html, "text/html");
    const script = page.body.querySelector("script")!;
    script.remove();
    const report = document.createElement("main");
    report.innerHTML = page.body.innerHTML;
    document.body.append(report);
    hosts.push(report);
    const created: WidgetOptions[] = [];
    vi.stubGlobal("ParrotAgentTalk", {
      createWidgetSelection,
      create: (options: WidgetOptions) => {
        created.push(options);
        return mount(options).widget;
      },
    });
    vi.stubGlobal("__VV_AGENT", undefined);
    new Function(page.head.querySelector("script:not([src])")!.textContent ?? "")();
    vi.stubGlobal("ParrotAuth", {
      ready: async () => ({ agent: { api_base: location.origin } }),
      getAccessToken: async () => "fixture-token",
      query: async () => [
        { root_submission_id: "1", visit_date: "2026-10-12", region: "October only", store_number: "1" },
        { root_submission_id: "2", visit_date: "2026-11-10", region: "November only", store_number: "2" },
      ],
      agent: async () => ({ response: "Sales summary" }),
    });
    const fetch = vi.fn(async (url: string, _init: RequestInit) =>
      url.includes("/api/v1/agents/chat/") ? answer("Fixture KPI explanation") : new Response("{}"),
    );
    vi.stubGlobal("fetch", fetch);
    new Function(script.textContent ?? "")();
    await vi.waitFor(() => expect(report.querySelector(".widget")).toBeTruthy());

    const widget = widgets.at(-1)!;
    expect(created.at(-1)?.explain).toBe(created.at(-1)?.infographic);
    widget.openPanel("infographic");
    const root = hosts.at(-1)!.shadowRoot!;
    const selectAll = root.querySelector<HTMLInputElement>("#infographic-panel .infographic-widgets input")!;
    const generate = buttonByText(root, "Generate Infographic");
    expect(generate.disabled).toBe(true);
    selectAll.click();
    expect(report.querySelectorAll(".widget > input:not(:checked)")).toHaveLength(0);
    const month = report.querySelector<HTMLSelectElement>("#monthSel")!;
    month.value = "2026-10";
    month.dispatchEvent(new Event("change"));
    expect(generate.disabled).toBe(true);
    for (const id of ["visits-per-day", "visits-by-Region"]) {
      report.querySelector<HTMLInputElement>(`[data-widget-id="${id}"] > input`)!.click();
    }
    expect(selectAll.indeterminate).toBe(true);
    generate.click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([, init]) => init.method === "POST")).toBe(true));
    const [url, post] = fetch.mock.calls.find(([, init]) => init.method === "POST")!;
    expect(url).toBe(location.origin + "/api/v1/agents/infographic/verizon_analyst?format=html");
    const query = JSON.parse(String(post.body)).query as string;
    const payload = JSON.parse(query.slice(query.indexOf("\n") + 1));
    expect(payload.widgets.map((item: { id: string }) => item.id)).toEqual(["visits-by-Region", "visits-per-day"]);
    expect(JSON.parse(payload.widgets[0].context)[1]).toContain("October only");
    expect(JSON.parse(payload.widgets[1].context)).toEqual([{ date: "2026-10-12", visits: 1 }]);
    expect(query).not.toContain("November only");
    widget.close();
    expect(report.querySelector(".agenttalk-widget-select")).toBeNull();

    const explainChoice = (title: string): HTMLInputElement => {
      const label = Array.from(root.querySelectorAll<HTMLLabelElement>("#explain-panel .infographic-widget-choice")).find(
        (item) => item.querySelector("span")?.textContent === title,
      );
      return label?.querySelector("input") as HTMLInputElement;
    };
    widget.openPanel("explain");
    const reportWidgets = Array.from(report.querySelectorAll(".widget"));
    expect(reportWidgets.length).toBeGreaterThan(1);
    expect(reportWidgets.map((node) => node.querySelectorAll(".agenttalk-widget-select").length)).toEqual(
      reportWidgets.map(() => 1),
    );
    explainChoice("Visits per Day").click();
    buttonByText(root, "Explain selected").click();
    await vi.waitFor(() => expect(statusText(root)).toBe("Answer complete."));
    let chatPosts = fetch.mock.calls.filter(([url, init]) => url.includes("/api/v1/agents/chat/") && init.method === "POST");
    const one = JSON.parse(String(chatPosts[0][1].body)) as { query: string; session_id: string };
    const onePayload = JSON.parse(one.query.slice(one.query.indexOf("\n") + 1));
    expect(onePayload.widgets.map((item: { id: string }) => item.id)).toEqual(["visits-per-day"]);
    expect(JSON.parse(onePayload.widgets[0].context)).toEqual([{ date: "2026-10-12", visits: 1 }]);
    expect(onePayload.filters).toContain("October");

    widget.openPanel("explain");
    explainChoice("Visits by Region").click();
    explainChoice("Visits per Day").click();
    buttonByText(root, "Explain selected").click();
    await vi.waitFor(() => expect(fetch.mock.calls.filter(([url]) => url.includes("/api/v1/agents/chat/"))).toHaveLength(2));
    chatPosts = fetch.mock.calls.filter(([url, init]) => url.includes("/api/v1/agents/chat/") && init.method === "POST");
    const subset = JSON.parse(String(chatPosts[1][1].body)) as { query: string; session_id: string };
    const subsetPayload = JSON.parse(subset.query.slice(subset.query.indexOf("\n") + 1));
    expect(subsetPayload.widgets.map((item: { id: string }) => item.id)).toEqual([
      "visits-by-Region",
      "visits-per-day",
    ]);
    expect(JSON.parse(subsetPayload.widgets[0].context)[1]).toContain("October only");
    expect(subset.session_id).toBe("server-session");
  });
});

describe("standalone infographic dashboard", () => {
  const SAVED_HTML = "<!doctype html><title>saved infographic</title>";
  // Read verbatim from disk: Vite refuses a `?raw` import of a file outside the UI root.
  const dashboardHtml = readFileSync(
    resolvePath(__dirname, "../../../../../../examples/agenttalk_infographic_dashboard.html"),
    "utf8",
  );

  function json(body: unknown): Response {
    return new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });
  }

  /** Render the example's own markup and run its inline wiring against a deterministic host adapter. */
  function loadDashboard(created: WidgetOptions[] = []) {
    const page = new DOMParser().parseFromString(dashboardHtml, "text/html");
    const scripts = Array.from(page.querySelectorAll("script"));
    expect(scripts.map((script) => script.getAttribute("src"))).toEqual(["/sdk/agenttalk/v1/agenttalk.js", null]);
    for (const script of scripts) script.remove();
    const markup = document.createElement("div");
    markup.innerHTML = page.body.innerHTML;
    document.body.append(markup);
    hosts.push(markup);

    const request = vi.fn(async (url: string, init: RequestInit) => {
      const catalog = /\/infographic\/(templates|themes)/.exec(url)?.[1];
      if (catalog !== undefined) return json({ [catalog]: [] });
      if (url.includes("/api/v1/agents/infographic/")) {
        return new Response(SAVED_HTML, { headers: { "content-type": "text/html" } });
      }
      return answer("Hello");
    });
    vi.stubGlobal("agentTalkHostAuth", { request });
    vi.stubGlobal("ParrotAgentTalk", {
      create: (options: WidgetOptions) => {
        created.push(options);
        const widget = create(options);
        widgets.push(widget);
        hosts.push(Array.from(document.querySelectorAll<HTMLElement>("[data-agenttalk-host]")).at(-1) as HTMLElement);
        return widget;
      },
    });
    new Function(scripts[1].textContent ?? "")();

    const root = hosts.at(-1)?.shadowRoot as ShadowRoot;
    const control = (id: string) => document.getElementById(id) as HTMLInputElement;
    return { widget: widgets.at(-1) as AgentTalkWidget, root, request, control };
  }

  it("gives host credentials only to the host's own API origin", () => {
    const created: WidgetOptions[] = [];
    const { control } = loadDashboard(created);
    expect(created.at(-1)?.request).toBeTypeOf("function");
    control("base").value = "https://elsewhere.example.com";
    control("connect").click();
    expect(created.at(-1)?.apiBase).toBe("https://elsewhere.example.com");
    expect(created.at(-1)?.request).toBeUndefined();
    expect(created.at(-1)?.getAccessToken).toBeUndefined();
  });

  it("saves the HTML generated for the current region and selected widgets", async () => {
    const { widget, root, request, control } = loadDashboard();
    const selectionLabel = control("visits").closest("label") as HTMLLabelElement;
    expect(request).not.toHaveBeenCalled();
    await widget.send("How many visits?");
    expect(selectionLabel.hidden).toBe(true);

    (root.querySelector('button[aria-label="Create Infographic"]') as HTMLButtonElement).click();
    expect(selectionLabel.hidden).toBe(false);
    control("visits").click();
    control("satisfaction").click();
    control("region").value = "North";
    control("period").value = "Current year";
    buttonByText(root, "Generate Infographic").click();

    const dialog = root.querySelector("dialog") as HTMLDialogElement;
    await vi.waitFor(() => expect(dialog.hasAttribute("open")).toBe(true));
    const posts = () => request.mock.calls.filter(([, init]) => init.method === "POST");
    const [url, init] = posts()[1];
    expect(url).toBe(`${window.location.origin}/api/v1/agents/infographic/analyst?format=html`);
    const query = (JSON.parse(String(init.body)) as { query: string }).query;
    const sent = JSON.parse(query.slice(query.indexOf("\n") + 1)) as { filters: string; widgets: { id: string }[] };
    expect(sent.widgets.map((item) => item.id)).toEqual(["visits", "satisfaction"]);
    expect(sent.filters).toBe("Region: North; Period: Current year");
    expect(query).not.toContain("selectionControl");

    const iframe = dialog.querySelector("iframe") as HTMLIFrameElement;
    expect(iframe.srcdoc).toContain(SAVED_HTML);
    expect(iframe.getAttribute("sandbox")).toBe("allow-scripts");
    expect(iframe.referrerPolicy).toBe("no-referrer");

    const saved: Blob[] = [];
    const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = (blob) => {
      saved.push(blob as Blob);
      return "blob:saved";
    };
    URL.revokeObjectURL = () => undefined;
    const downloads: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download);
    });
    try {
      buttonByText(root, "Save").click();
      await vi.waitFor(() => expect(downloads).toEqual(["infographic.html"]));
    } finally {
      URL.createObjectURL = original.create;
      URL.revokeObjectURL = original.revoke;
    }
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(saved[0]);
    });
    expect(text).toBe(SAVED_HTML);
    expect(request.mock.calls.at(-1)?.[0]).toBe(url);

    buttonByText(root, "Close").click();
    chatButton(root).click();
    expect(selectionLabel.hidden).toBe(true);
    await widget.send("And revenue?");
    expect(Array.from(root.querySelectorAll(".msg.user"), (item) => item.textContent)).toEqual([
      "How many visits?",
      "And revenue?",
    ]);
  });
});

describe("review follow-ups", () => {
  it("keeps only the renderer's own class names", () => {
    const html = markdownToHtml('<div class="host-overlay chat-table-wrapper">x</div>\n\n```js\n1\n```');
    expect(html).not.toContain("host-overlay");
    expect(html).toContain("chat-table-wrapper");
    expect(html).toContain("language-js");
  });

  it("opens answer links in a new tab without changing markdownToHtml output", async () => {
    const link = "[report](https://example.test/r)";
    const { widget, root } = mount({ request: (async () => answer(link)) as unknown as AgentTalkRequest });
    await widget.send("q");
    const anchor = root.querySelector(".log a");
    expect(anchor?.getAttribute("target")).toBe("_blank");
    expect(anchor?.getAttribute("rel")).toBe("noopener noreferrer");
    expect(markdownToHtml(link)).not.toContain("target=");
  });

  it.each([
    [false, true],
    [true, false],
  ])("after auth_required with retry_safe=%s hides Retry: %s", async (retrySafe, hidden) => {
    const body =
      frame("message", { output: "Partial answer", metadata: {} }) +
      frame("auth_required", { auth_required: {}, retry_safe: retrySafe }) +
      frame("done", {});
    const request = async () => new Response(body, { headers: SSE_HEADERS });
    const { widget, root } = mount({ request: request as unknown as AgentTalkRequest });
    await widget.send("q");
    expect(root.querySelector(".log")?.textContent).toContain("Partial answer");
    expect(buttonByText(root, "Retry").hidden).toBe(hidden);
  });

  it("gives a host panel a close button only when the toolbar is hidden", () => {
    for (const toolbar of [false, true]) {
      const { widget, root } = mount({ toolbar });
      widget.addPanel({ id: "info", label: "Info", render: () => undefined });
      widget.openPanel("info");
      const dismiss = root.querySelector<HTMLButtonElement>("#info-panel .panel-close");
      expect(dismiss === null).toBe(toolbar);
      dismiss?.click();
      if (!toolbar) expect((root.querySelector("#info-panel") as HTMLElement).hidden).toBe(true);
    }
  });

  it("shows the reference header and starts over from its New chat button", async () => {
    const { widget, root } = mount({ title: "Ask", subtitle: "Report", welcome: "Hi", suggestions: ["One"] });
    const chat = root.querySelector(".chat-panel") as HTMLElement;
    expect(chat.querySelector(".subtitle")?.textContent).toBe("Report");
    expect(chat.querySelector('.send[aria-label="Send"] svg')).not.toBeNull();
    expect(chat.classList.contains("is-empty")).toBe(true);
    await widget.send("q");
    expect(chat.classList.contains("is-empty")).toBe(false);
    root.querySelector<HTMLButtonElement>('button[aria-label="New chat"]')?.click();
    expect(chat.classList.contains("is-empty")).toBe(true);
    expect(root.querySelector(".msg.user")).toBeNull();
    expect(root.querySelector(".chip")?.textContent).toBe("One");
  });
});
