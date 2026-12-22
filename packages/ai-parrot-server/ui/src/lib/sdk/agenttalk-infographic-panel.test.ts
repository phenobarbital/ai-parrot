// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ToolbarPanel } from "./agenttalk-widget";
import type { InfographicArtifact } from "./agenttalk-infographic-api";

const api = vi.hoisted(() => ({
  load: vi.fn(),
  generate: vi.fn(),
  download: vi.fn(),
}));

vi.mock("./agenttalk-infographic-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./agenttalk-infographic-api")>();
  return {
    ...actual,
    loadInfographicCatalogs: api.load,
    generateStandaloneInfographic: api.generate,
    downloadInfographicHtml: api.download,
  };
});

import {
  attachInfographicPanel,
  type InfographicPanelIntegration,
  type StandaloneInfographicOptions,
} from "./agenttalk-infographic-panel";

const artifact: InfographicArtifact = {
  artifactId: "artifact-1",
  sessionId: "server-session",
  htmlUrl: new URL("https://agents.example.com/api/v1/artifacts/public/sig/artifact-1.html"),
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
  const adoptSession = vi.fn();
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
    adoptSession,
    subscribe(onVisible, onReset) {
      visible = onVisible;
      reset = onReset;
      return () => undefined;
    },
  };
  const dispose = attachInfographicPanel(widget, options, integration);
  return { root, panel: () => panel, visible, reset, adoptSession, dispose, host };
}

function button(root: ShadowRoot, text: string): HTMLButtonElement {
  const result = Array.from(root.querySelectorAll<HTMLButtonElement>("button")).find((item) => item.textContent === text);
  if (result === undefined) throw new Error(`Missing button: ${text}`);
  return result;
}

afterEach(() => {
  api.load.mockReset();
  api.generate.mockReset();
  api.download.mockReset();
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

    expect(mounted.adoptSession).not.toHaveBeenCalled();
    expect(mounted.root.querySelector("dialog")?.hasAttribute("open")).toBe(false);
    expect(() => {
      mounted.dispose();
      mounted.dispose();
    }).not.toThrow();
  });

  it("previews the signed URL and retries a failed Save", async () => {
    api.load.mockResolvedValue({
      templates: { choices: [], failed: false },
      themes: { choices: [], failed: false },
    });
    api.generate.mockResolvedValue(artifact);
    api.download.mockRejectedValueOnce(new Error("Download unavailable")).mockResolvedValueOnce(new Blob(["html"]));
    const createObjectURL = vi.fn(() => "blob:infographic");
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
    await vi.waitFor(() => expect(createObjectURL).toHaveBeenCalledOnce());
    button(mounted.root, "Close").click();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:infographic");
    mounted.dispose();
  });
});
