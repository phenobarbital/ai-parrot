// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ToolbarPanel } from "./agenttalk-widget";
import type { InfographicArtifact } from "./agenttalk-infographic-api";

const api = vi.hoisted(() => ({
  load: vi.fn(),
  generate: vi.fn(),
}));

vi.mock("./agenttalk-infographic-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./agenttalk-infographic-api")>();
  return {
    ...actual,
    loadInfographicCatalogs: api.load,
    generateStandaloneInfographic: api.generate,
  };
});

import {
  attachInfographicPanel,
  type InfographicPanelIntegration,
  type StandaloneInfographicOptions,
} from "./agenttalk-infographic-panel";
import { attachExplainPanel } from "./agenttalk-explain-panel";
import type { InfographicWidget } from "./agenttalk-infographic-api";

const artifact: InfographicArtifact = {
  html: "<html>selected KPI</html>",
};

function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function fixture(options: StandaloneInfographicOptions) {
  const host = document.createElement("div");
  const root = host.attachShadow({ mode: "open" });
  document.body.append(host);
  let panel: ToolbarPanel | null = null;
  let visible: (value: boolean) => void = () => undefined;
  let reset: () => void = () => undefined;
  let busy = false;
  const widget = {
    addPanel(value: ToolbarPanel) {
      panel = value;
      const container = document.createElement("section");
      root.append(container);
      const cleanup = value.render(container);
      return () => {
        cleanup?.();
        container.remove();
      };
    },
  } as unknown as Parameters<typeof attachInfographicPanel>[0];
  const integration: InfographicPanelIntegration = {
    agent: "analyst",
    request: { apiBase: new URL("https://agents.example.com"), send: vi.fn() },
    root,
    getContext: () => ({ text: "Region: EU" }),
    getSession: () => "local-session",
    acquire: () => {
      if (busy) return false;
      busy = true;
      return true;
    },
    release: () => {
      busy = false;
    },
    subscribe(onVisible, onReset) {
      visible = onVisible;
      reset = onReset;
      return () => undefined;
    },
  };
  const dispose = attachInfographicPanel(widget, options, integration);
  return { root, panel: () => panel, visible, reset, dispose, host };
}

function button(root: ShadowRoot, text: string): HTMLButtonElement {
  const result = Array.from(root.querySelectorAll<HTMLButtonElement>("button")).find((item) => item.textContent === text);
  if (result === undefined) throw new Error(`Missing button: ${text}`);
  return result;
}

afterEach(() => {
  api.load.mockReset();
  api.generate.mockReset();
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe("infographic panel", () => {
  it("refreshes the selection and filters on submit", async () => {
    const hostChoice = document.createElement("input");
    hostChoice.type = "checkbox";
    hostChoice.checked = true;
    let widgets = [
      { id: "sales", title: "Sales", dataset: "orders", selectionControl: hostChoice },
      { id: "margin", title: "Margin", dataset: "orders" },
    ];
    let filters = "Region: EU";
    api.load.mockResolvedValue({
      templates: { choices: [{ name: "executive" }], failed: false },
      themes: { choices: [{ name: "light" }], failed: false },
    });
    api.generate.mockResolvedValue(artifact);
    const mounted = fixture({ getWidgets: () => widgets, getContext: () => ({ text: filters }) });

    mounted.visible(true);
    await vi.waitFor(() => expect(api.load).toHaveBeenCalledOnce());
    const choices = mounted.root.querySelectorAll<HTMLInputElement>('.infographic-widgets input[type="checkbox"]');
    choices[2].click(); // Deselect Margin, leaving Sales selected.
    widgets = [widgets[0]];
    filters = "Region: APAC";
    button(mounted.root, "Generate Infographic").click();

    await vi.waitFor(() => expect(api.generate).toHaveBeenCalledOnce());
    expect(api.generate.mock.calls[0][3]).toEqual([expect.objectContaining({ id: "sales" })]);
    expect(api.generate.mock.calls[0][4]).toBe("Region: APAC");
    expect(hostChoice.checked).toBe(true);
    mounted.dispose();
  });

  it("ignores late responses after cancel, reset and destroy", async () => {
    const pending = deferred<InfographicArtifact>();
    api.load.mockResolvedValue({
      templates: { choices: [], failed: false },
      themes: { choices: [], failed: false },
    });
    api.generate.mockReturnValue(pending.promise);
    const mounted = fixture({ getWidgets: () => [{ id: "sales", title: "Sales" }] });
    mounted.visible(true);
    button(mounted.root, "Generate Infographic").click();
    await vi.waitFor(() => expect(api.generate).toHaveBeenCalledOnce());
    mounted.reset();
    pending.resolve(artifact);
    await pending.promise;
    await Promise.resolve();

    expect(mounted.root.querySelector("dialog")?.hasAttribute("open")).toBe(false);
    expect(() => {
      mounted.dispose();
      mounted.dispose();
    }).not.toThrow();
  });

  it("previews the returned HTML and retries a failed Save", async () => {
    api.load.mockResolvedValue({
      templates: { choices: [], failed: false },
      themes: { choices: [], failed: false },
    });
    api.generate.mockResolvedValue(artifact);
    const createObjectURL = vi.fn(() => "blob:infographic").mockImplementationOnce(() => { throw new Error("unavailable"); });
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    const mounted = fixture({ getWidgets: () => [{ id: "sales", title: "Sales" }] });
    mounted.visible(true);
    button(mounted.root, "Generate Infographic").click();
    await vi.waitFor(() => expect(mounted.root.querySelector("dialog")?.hasAttribute("open")).toBe(true));

    const frame = mounted.root.querySelector("iframe") as HTMLIFrameElement;
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(frame.referrerPolicy).toBe("no-referrer");
    // A blocked frame still fires `load`; recovery must remain available.
    frame.dispatchEvent(new Event("load"));
    expect(button(mounted.root, "Retry preview").hidden).toBe(false);
    button(mounted.root, "Save").click();
    await vi.waitFor(() => expect(mounted.root.querySelector(".infographic-preview-status")?.textContent).toBe("The download failed. Try Save again."));
    expect(mounted.root.querySelector("dialog")?.hasAttribute("open")).toBe(true);
    button(mounted.root, "Save").click();
    await vi.waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(2));
    button(mounted.root, "Close").click();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:infographic");
    mounted.dispose();
  });
});

type ExplainOptions = Parameters<typeof attachExplainPanel>[1];

function explainFixture(getWidgets: () => readonly InfographicWidget[], extra: Partial<ExplainOptions> = {}) {
  const root = document.createElement("div").attachShadow({ mode: "open" });
  document.body.append(root.host);
  const container = document.createElement("section");
  let cleanup: (() => void) | void;
  const widget = {
    addPanel(value: ToolbarPanel) {
      root.append(container);
      cleanup = value.render(container);
      return () => {
        cleanup?.();
        cleanup = undefined;
        container.remove();
      };
    },
  } as unknown as Parameters<typeof attachExplainPanel>[0];
  // The adapter has one refresh callback, so a second subscription overwrites the slot.
  let slot: (() => void) | undefined;
  const unsubscribe = vi.fn(() => {
    slot = undefined;
  });
  const subscribe = vi.fn((refresh: () => void) => {
    slot = refresh;
    return unsubscribe;
  });
  const mode = vi.fn();
  const submit = vi.fn<(query: string, label: string) => Promise<void>>().mockResolvedValue(undefined);
  const dispose = attachExplainPanel(
    widget,
    { getWidgets, onWidgetsChanged: subscribe, onSelectionModeChange: mode, ...extra },
    submit,
  );
  const inputs = () => Array.from(root.querySelectorAll<HTMLInputElement>('.infographic-widgets input[type="checkbox"]'));
  return {
    submit,
    subscribe,
    unsubscribe,
    mode,
    dispose,
    refresh: () => slot?.(),
    subscribed: () => slot !== undefined,
    visible: (value: boolean) => container.dispatchEvent(new CustomEvent("agenttalk-panel-visible", { detail: value })),
    all: () => inputs()[0],
    choices: () => inputs().slice(1),
    checked: () => inputs().slice(1).map((input) => input.checked),
    action: () => button(root, "Explain selected"),
    status: () => root.querySelector(".infographic-status")?.textContent,
    forceSubmit: () => root.querySelector("form")?.dispatchEvent(new Event("submit", { cancelable: true })),
  };
}

function hostCheckbox(): HTMLInputElement {
  const input = document.createElement("input");
  input.type = "checkbox";
  document.body.append(input);
  return input;
}

function payload(query: string): { filters?: string; widgets: InfographicWidget[] } {
  return JSON.parse(query.slice(query.indexOf("\n") + 1));
}

function kpi(id: string, title: string, selectionControl?: HTMLInputElement): InfographicWidget {
  return { id, title, context: `${title}: 1`, selectionControl };
}

describe("Explain selection", () => {
  afterEach(() => {
    document.documentElement.lang = "";
  });

  it("requires confirmation when a checked KPI disappears at submit", async () => {
    const sales: InfographicWidget = {
      id: "sales",
      title: "Sales",
      dataset: "orders",
      metrics: ["revenue"],
      dimensions: ["region"],
      context: "$4,910",
    };
    let widgets = [sales, kpi("margin", "Margin")];
    let filters = "Region: EU";
    const mounted = explainFixture(() => widgets, { getContext: () => ({ text: filters }) });
    mounted.visible(true);
    mounted.all().click();

    // Replace the report without notifying the panel.
    const fresh = { ...sales, context: "$5,020" };
    widgets = [fresh];
    filters = "Region: APAC";
    mounted.action().click();

    expect(mounted.status()).toBe("The dashboard widgets changed. Review the selection and click Explain selected again.");
    expect(mounted.checked()).toEqual([true]);
    expect(mounted.submit).not.toHaveBeenCalled();

    mounted.action().click();
    await vi.waitFor(() => expect(mounted.status()).toBe("Question sent."));
    expect(mounted.submit).toHaveBeenCalledOnce();
    expect(payload(mounted.submit.mock.calls[0][0])).toEqual({ filters: "Region: APAC", widgets: [fresh] });
    expect(mounted.submit.mock.calls[0][1]).toBe("Insights: Sales");
    mounted.dispose();
  });

  it.each([true, false])("keeps empty, one, subset, all and deselect in sync (host checkboxes: %s)", (inline) => {
    const hosts = inline ? [hostCheckbox(), hostCheckbox(), hostCheckbox()] : [];
    if (inline) hosts[1].checked = true;
    const widgets = ["a", "b", "c"].map((id, index) => kpi(id, id.toUpperCase(), hosts[index]));
    const mounted = explainFixture(() => widgets);
    mounted.visible(true);

    const expectState = (checked: boolean[]) => {
      const count = checked.filter(Boolean).length;
      expect(mounted.checked()).toEqual(checked);
      if (inline) expect(hosts.map((host) => host.checked)).toEqual(checked);
      expect(mounted.all().checked).toBe(count === 3);
      expect(mounted.all().indeterminate).toBe(count > 0 && count < 3);
      expect(mounted.action().disabled).toBe(count === 0);
    };

    // A host checkbox that was already checked is cleared on open.
    expectState([false, false, false]);
    mounted.forceSubmit();
    expect(mounted.status()).toBe("Select at least one current KPI.");
    mounted.choices()[0].click();
    expectState([true, false, false]);
    mounted.choices()[2].click();
    expectState([true, false, true]);
    mounted.all().click();
    expectState([true, true, true]);
    mounted.choices()[1].click();
    expectState([true, false, true]);
    mounted.all().click();
    mounted.all().click();
    expectState([false, false, false]);
    if (inline) {
      hosts[1].click();
      expectState([false, true, false]);
      hosts[1].click();
      expectState([false, false, false]);
    }
    expect(mounted.submit).not.toHaveBeenCalled();
    mounted.dispose();
  });

  it("serializes the latest values, filters and order without extra fields", async () => {
    document.documentElement.lang = "es";
    const table = JSON.stringify([["Store", "Visits", "Note"], ["North", "0", null], ["South", "2,810", ""]]);
    const chart = JSON.stringify({ series: [{ name: "IFL", data: [0, null, 111] }] });
    const host = hostCheckbox();
    let widgets: InfographicWidget[] = [
      { id: "table", title: "Stores", context: "old", selectionControl: host },
      { id: "chart", title: "Trend", context: "old" },
      { id: "other", title: "Unchecked", context: "private" },
    ];
    let filters = "Region: EU";
    const mounted = explainFixture(() => widgets, { getContext: () => ({ text: filters }) });
    mounted.visible(true);
    mounted.choices()[0].click();
    mounted.choices()[1].click();

    const stores = { id: "table", title: "Stores", dataset: "visits", metrics: ["count"], dimensions: ["store"], context: table };
    const trend = { id: "chart", title: "Trend", context: chart };
    widgets = [
      { ...trend, secret: "token" } as InfographicWidget,
      widgets[2],
      { ...stores, selectionControl: host },
    ];
    filters = "";
    mounted.action().click();
    await vi.waitFor(() => expect(mounted.submit).toHaveBeenCalledOnce());

    const [query, label] = mounted.submit.mock.calls[0];
    expect(query).toContain("Answer in the report language: es.\n{");
    expect(payload(query)).toStrictEqual({ widgets: [trend, stores] });
    expect(label).toBe("Insights: Trend, Stores");
    mounted.dispose();
  });

  it("names selected KPIs with missing data and keeps zero and null text", async () => {
    let widgets: InfographicWidget[] = [
      { id: "zero", title: "Zero", context: "0" },
      { id: "none", title: "Returns", context: "   " },
      { id: "gone", title: "Churn" },
    ];
    const mounted = explainFixture(() => widgets);
    mounted.visible(true);
    mounted.all().click();
    mounted.action().click();

    expect(mounted.status()).toBe("No data is available for: Returns, Churn. Adjust the selection and try again.");
    expect(mounted.checked()).toEqual([true, true, true]);
    expect(mounted.submit).not.toHaveBeenCalled();

    widgets = [widgets[0], { id: "none", title: "Returns", context: "null" }, widgets[2]];
    mounted.choices()[2].click();
    mounted.action().click();
    await vi.waitFor(() => expect(mounted.submit).toHaveBeenCalledOnce());
    expect(payload(mounted.submit.mock.calls[0][0]).widgets.map((item) => item.context)).toEqual(["0", "null"]);
    mounted.dispose();
  });

  it("sends once while pending and fences the status after reopen", async () => {
    const pending = deferred<void>();
    const mounted = explainFixture(() => [kpi("sales", "Sales")]);
    mounted.submit.mockReturnValue(pending.promise);
    mounted.visible(true);
    mounted.all().click();
    mounted.action().click();
    mounted.forceSubmit();
    expect(mounted.action().disabled).toBe(true);
    expect(mounted.submit).toHaveBeenCalledOnce();

    mounted.visible(false);
    mounted.visible(true);
    mounted.all().click();
    pending.resolve();
    await pending.promise;
    await Promise.resolve();

    expect(mounted.status()).toBe("");
    expect(mounted.action().disabled).toBe(false);
    expect(mounted.submit).toHaveBeenCalledOnce();
    mounted.dispose();
  });

  it("holds one listener, reopens empty and disposes deterministically", () => {
    const host = hostCheckbox();
    const added = vi.spyOn(host, "addEventListener");
    const removed = vi.spyOn(host, "removeEventListener");
    const listeners = () => added.mock.calls.length - removed.mock.calls.length;
    const mounted = explainFixture(() => [kpi("sales", "Sales", host)]);
    expect(mounted.subscribe).not.toHaveBeenCalled();
    expect(listeners()).toBe(0);

    mounted.visible(true);
    mounted.visible(true);
    mounted.refresh();
    mounted.refresh();
    expect(mounted.subscribe).toHaveBeenCalledOnce();
    expect(mounted.choices()).toHaveLength(1);
    expect(listeners()).toBe(1);

    host.click();
    const stale = mounted.choices()[0];
    mounted.visible(false);
    mounted.visible(false);
    expect(mounted.unsubscribe).toHaveBeenCalledOnce();
    expect(mounted.subscribed()).toBe(false);
    expect(listeners()).toBe(0);
    expect(mounted.mode.mock.calls).toEqual([[true], [false]]);

    const action = mounted.action();
    expect(action.disabled).toBe(true);
    stale.click();
    host.click();
    mounted.forceSubmit();
    expect(action.disabled).toBe(true);
    expect(mounted.choices()).toHaveLength(0);
    expect(mounted.submit).not.toHaveBeenCalled();

    mounted.visible(true);
    expect(mounted.checked()).toEqual([false]);
    expect(host.checked).toBe(false);
    expect(mounted.action().disabled).toBe(true);
    expect(listeners()).toBe(1);

    const held = mounted.choices()[0];
    mounted.dispose();
    mounted.dispose();
    expect(mounted.unsubscribe).toHaveBeenCalledTimes(2);
    expect(mounted.mode.mock.calls).toEqual([[true], [false], [true], [false]]);
    expect(listeners()).toBe(0);
    held.click();
    host.click();
    mounted.visible(true);
    expect(mounted.subscribe).toHaveBeenCalledTimes(2);
    expect(action.disabled).toBe(true);
    expect(mounted.submit).not.toHaveBeenCalled();
  });
});
