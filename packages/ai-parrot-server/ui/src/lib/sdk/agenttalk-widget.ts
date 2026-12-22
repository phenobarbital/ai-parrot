/**
 * Standalone AgentTalk widget for the plain browser SDK.
 *
 * `create()` mounts a closed, Shadow DOM-isolated chat surface with an optional edge toolbar.
 * Nothing is sent over the network until `send()` is called. `markdownToHtml()` is the synchronous
 * safe renderer; the streaming panel uses the same function, so host fragments and the panel share
 * one sanitizer. Every user and host string is written with `textContent`.
 */
import DOMPurify from "dompurify";
import { markdownToHtml as sharedMarkdownToHtml } from "$lib/utils/markdown";
import styles from "./agenttalk-widget.css?inline";
import infographicStyles from "./agenttalk-infographic.css?inline";
import { element } from "./agenttalk-dom";
import {
  attachInfographicPanel,
  type StandaloneInfographicOptions,
} from "./agenttalk-infographic-panel";
import { attachExplainPanel } from "./agenttalk-explain-panel";
import {
  AgentTalkError,
  authenticatedRequest,
  randomId,
  sendAgentTalkTurn,
  type AgentTalkRequest,
  type AgentTalkResult,
  type AgentTalkStreamEvent,
  type AgentTalkSuggestion,
  type TransportOptions,
} from "./agenttalk-transport";

export { createWidgetSelection } from "./agenttalk-widget-selection";
export { listQuerySlugs } from "./agenttalk-query-slugs";
export type { AgentTalkRequest };

/** Explicit host context appended to each question when supplied. */
export type Context = { text: string };

/** Host-defined toolbar button. `icon` is a glyph string or a trusted host-created element factory. */
export type ToolbarAction = {
  id: string;
  label: string;
  icon?: string | (() => Element);
  onClick: (widget: AgentTalkWidget) => void;
};

/** Host-defined panel shown in the widget surface. `render` may return a cleanup callback. */
export type ToolbarPanel = {
  id: string;
  label: string;
  icon?: string | (() => Element);
  render: (container: HTMLElement) => void | (() => void);
};

/** Options accepted by `create()`. */
export type WidgetOptions = {
  agent: string;
  apiBase: string;
  title?: string;
  /** Second, smaller header line, for example the report name. */
  subtitle?: string;
  placeholder?: string;
  welcome?: string;
  suggestions?: string[];
  getContext?: () => Context | null;
  getAccessToken?: () => Promise<string | null>;
  request?: AgentTalkRequest;
  timeoutMs?: number;
  toolbar?: boolean;
  accentColor?: string;
  panelWidth?: number;
  zIndex?: number;
  onOpenChange?: (open: boolean) => void;
  infographic?: StandaloneInfographicOptions;
  explain?: Pick<
    StandaloneInfographicOptions,
    "getWidgets" | "getContext" | "onSelectionModeChange" | "onWidgetsChanged"
  >;
};

/** One mounted, isolated AgentTalk instance. */
export interface AgentTalkWidget {
  open(): void;
  close(): void;
  toggle(): void;
  send(question: string): Promise<void>;
  newConversation(): void;
  stop(): void;
  destroy(): void;
  addAction(action: ToolbarAction): () => void;
  addPanel(panel: ToolbarPanel): () => void;
  openPanel(id: string): void;
}

const RESERVED_PANEL_ID = "agenttalk";
const DEFAULT_TITLE = "AgentTalk";
const DEFAULT_PLACEHOLDER = "Ask a question";
const DEFAULT_TIMEOUT_MS = 120_000;
const MAX_TIMEOUT_MS = 3_600_000;
const DEFAULT_PANEL_WIDTH = 380;
const DEFAULT_Z_INDEX = 2_147_483_000;
const ID_PATTERN = /^[A-Za-z][\w-]{0,63}$/;
const COLOR_PATTERN = /^(?:#[0-9a-f]{3,8}|(?:rgb|hsl)a?\([\d\s.,%/+-]+\))$/i;
const SVG_NS = "http://www.w3.org/2000/svg";
const SPARKLE_PATH =
  "m19 1l-1.26 2.75L15 5l2.74 1.26L19 9l1.25-2.74L23 5l-2.75-1.25M9 4L6.5 9.5L1 12l5.5 2.5L9 20l2.5-5.5L17 12l-5.5-2.5M19 15l-1.26 2.74L15 19l2.74 1.25L19 23l1.25-2.75L23 19l-2.75-1.26";
const TRASH_PATH = "M4 7h16m-10 4v6m4-6v6M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2l1-12M9 7V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3";
const CHEVRON_PATH = "m9 6l6 6l-6 6";
const SEND_PATH = "M12 19V5m-6 6l6-6l6 6";
const DONE_MESSAGE = "Answer complete.";
const WAIT_MESSAGE = "Wait for the current answer to finish, or press Stop.";
const RETRY_NOTICE = "Retrying can duplicate a question the server may already have saved.";

/** Only these tags survive; images, SVG, style, scripts, forms and inline interactivity are removed. */
const MARKDOWN_TAGS = [
  "p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "em", "b", "i", "del",
  "code", "pre", "blockquote", "a", "hr", "table", "thead", "tbody", "tr", "th", "td", "div",
];
const MARKDOWN_ATTRS = ["href", "title", "class", "align", "colspan", "rowspan"];
const SAFE_URI = /^(?:(?:https?|mailto):|[^a-z]|[a-z+.-]+(?:[^a-z+.\-:]|$))/i;
const MARKDOWN_SANITIZE_CONFIG = {
  ALLOWED_TAGS: MARKDOWN_TAGS,
  ALLOWED_ATTR: MARKDOWN_ATTRS,
  ALLOWED_URI_REGEXP: SAFE_URI,
  FORBID_TAGS: ["img", "svg", "math", "style", "script", "iframe", "object", "embed", "form", "input", "picture", "source"],
  FORBID_ATTR: ["style", "id", "name", "srcset", "src", "onerror", "onclick"],
  ALLOW_DATA_ATTR: false,
  ALLOW_ARIA_ATTR: false,
  KEEP_CONTENT: true,
};

/** The only class names the shared renderer needs; any other could pick up host page styles. */
const MARKDOWN_CLASS = /^(?:chat-table-wrapper|language-[\w-]+)$/;

function keepKnownClasses(_node: Element, data: { attrName: string; attrValue: string; keepAttr: boolean }): void {
  if (data.attrName !== "class") return;
  data.attrValue = data.attrValue.split(/\s+/).filter((name) => MARKDOWN_CLASS.test(name)).join(" ");
  if (data.attrValue === "") data.keepAttr = false;
}

/**
 * Convert Markdown to a sanitized HTML fragment without mounting a widget.
 *
 * Returns an empty string for null, undefined or empty input and whenever safe rendering cannot be
 * guaranteed. Any other runtime type is rejected with a TypeError. The result is safe to assign to
 * `innerHTML` in any page.
 *
 * @param markdown - Markdown text from an AgentTalk answer, or null/undefined.
 * @returns A sanitized HTML fragment.
 * @throws TypeError when the input is neither a string nor null/undefined.
 */
export function markdownToHtml(markdown: string | null | undefined): string {
  if (markdown === null || markdown === undefined || markdown === "") return "";
  if (typeof markdown !== "string") {
    throw new TypeError("markdownToHtml accepts a string, null or undefined.");
  }
  if (!DOMPurify.isSupported) return "";
  try {
    const rendered = sharedMarkdownToHtml(markdown);
    // Hooks are global to DOMPurify, so add and remove around this synchronous call.
    DOMPurify.addHook("uponSanitizeAttribute", keepKnownClasses);
    try {
      const safe: unknown = DOMPurify.sanitize(rendered, MARKDOWN_SANITIZE_CONFIG);
      return typeof safe === "string" ? safe : "";
    } finally {
      DOMPurify.removeHook("uponSanitizeAttribute", keepKnownClasses);
    }
  } catch {
    return "";
  }
}

/**
 * Mount an isolated, closed widget. Validates configuration synchronously; no request is sent.
 *
 * @param options - Widget configuration (see WidgetOptions).
 * @returns The mounted instance.
 * @throws AgentTalkError with category `config` when an option is invalid.
 */
export function create(options: WidgetOptions): AgentTalkWidget {
  return new MountedWidget(resolveConfig(options));
}

/** The version exported by the standalone IIFE global. */
export const version: string = "1.0.0";

type ResolvedConfig = {
  agent: string;
  apiBase: string;
  title: string;
  subtitle: string | undefined;
  placeholder: string;
  welcome: string | undefined;
  suggestions: string[];
  getContext: (() => Context | null) | undefined;
  getAccessToken: (() => Promise<string | null>) | undefined;
  request: AgentTalkRequest | undefined;
  timeoutMs: number;
  toolbar: boolean;
  accentColor: string | undefined;
  panelWidth: number;
  zIndex: number;
  onOpenChange: ((open: boolean) => void) | undefined;
  infographic: StandaloneInfographicOptions | undefined;
  explain:
    | Pick<StandaloneInfographicOptions, "getWidgets" | "getContext" | "onSelectionModeChange" | "onWidgetsChanged">
    | undefined;
};

type TurnState = {
  generation: number;
  controller: AbortController;
  timer: ReturnType<typeof setTimeout> | null;
  text: string;
};

type Entry = {
  id: string;
  kind: "action" | "panel";
  button: HTMLButtonElement;
  container: HTMLElement | null;
  cleanup: (() => void) | undefined;
};

function invalidConfig(): AgentTalkError {
  return new AgentTalkError("config");
}

function assertAgent(agent: unknown): asserts agent is string {
  if (
    typeof agent !== "string" ||
    agent.trim() === "" ||
    agent !== agent.trim() ||
    agent.length > 200 ||
    /[\u0000-\u001f\u007f]/.test(agent)
  ) {
    throw invalidConfig();
  }
}

function assertApiBase(apiBase: unknown): void {
  if (typeof apiBase !== "string") throw invalidConfig();
  let base: URL;
  try {
    base = new URL(apiBase);
  } catch {
    throw invalidConfig();
  }
  if (base.username !== "" || base.password !== "" || base.search !== "" || base.hash !== "") {
    throw invalidConfig();
  }
  const localHosts = ["localhost", "127.0.0.1", "[::1]"];
  const pageOrigin = (globalThis as { location?: { origin?: string } }).location?.origin;
  const allowed =
    base.protocol === "https:" ||
    (base.protocol === "http:" && (localHosts.includes(base.hostname) || base.origin === pageOrigin));
  if (!allowed) throw invalidConfig();
}

function isShortText(value: unknown, max = 120): value is string {
  return typeof value === "string" && value.trim() !== "" && value.length <= max;
}

function pickText(value: unknown, fallback: string, max: number): string {
  if (value === undefined) return fallback;
  if (!isShortText(value, max)) throw invalidConfig();
  return value;
}

function resolveConfig(options: WidgetOptions): ResolvedConfig {
  if (typeof options !== "object" || options === null) throw invalidConfig();
  assertAgent(options.agent);
  assertApiBase(options.apiBase);
  const { request, getAccessToken, getContext, onOpenChange, accentColor, infographic, explain } = options;
  if (request !== undefined && typeof request !== "function") throw invalidConfig();
  if (getAccessToken !== undefined && typeof getAccessToken !== "function") throw invalidConfig();
  if (request !== undefined && getAccessToken !== undefined) throw invalidConfig();
  if (getContext !== undefined && typeof getContext !== "function") throw invalidConfig();
  if (onOpenChange !== undefined && typeof onOpenChange !== "function") throw invalidConfig();
  if (infographic !== undefined && (typeof infographic !== "object" || infographic === null)) throw invalidConfig();
  if (
    infographic !== undefined &&
    (typeof infographic.getWidgets !== "function" ||
      (infographic.getContext !== undefined && typeof infographic.getContext !== "function") ||
      (infographic.onWidgetsChanged !== undefined && typeof infographic.onWidgetsChanged !== "function") ||
      (infographic.onSelectionModeChange !== undefined && typeof infographic.onSelectionModeChange !== "function") ||
      (infographic.timeoutMs !== undefined &&
        (typeof infographic.timeoutMs !== "number" ||
          !Number.isFinite(infographic.timeoutMs) ||
          infographic.timeoutMs <= 0 ||
          infographic.timeoutMs > MAX_TIMEOUT_MS)))
  ) {
    throw invalidConfig();
  }
  if (explain !== undefined && (typeof explain !== "object" || explain === null)) throw invalidConfig();
  if (
    explain !== undefined &&
    (typeof explain.getWidgets !== "function" ||
      (explain.getContext !== undefined && typeof explain.getContext !== "function") ||
      (explain.onWidgetsChanged !== undefined && typeof explain.onWidgetsChanged !== "function") ||
      (explain.onSelectionModeChange !== undefined && typeof explain.onSelectionModeChange !== "function"))
  ) {
    throw invalidConfig();
  }
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  if (typeof timeoutMs !== "number" || !Number.isFinite(timeoutMs) || timeoutMs <= 0 || timeoutMs > MAX_TIMEOUT_MS) {
    throw invalidConfig();
  }
  const toolbar = options.toolbar ?? true;
  if (typeof toolbar !== "boolean") throw invalidConfig();
  if (accentColor !== undefined && (typeof accentColor !== "string" || !COLOR_PATTERN.test(accentColor))) {
    throw invalidConfig();
  }
  const panelWidth = options.panelWidth ?? DEFAULT_PANEL_WIDTH;
  if (typeof panelWidth !== "number" || !Number.isFinite(panelWidth) || panelWidth < 240 || panelWidth > 1200) {
    throw invalidConfig();
  }
  const zIndex = options.zIndex ?? DEFAULT_Z_INDEX;
  if (!Number.isInteger(zIndex) || zIndex < 0 || zIndex > 2_147_483_647) throw invalidConfig();
  const suggestions = options.suggestions ?? [];
  if (!Array.isArray(suggestions) || suggestions.length > 8 || !suggestions.every((item) => isShortText(item))) {
    throw invalidConfig();
  }
  return {
    agent: options.agent,
    apiBase: options.apiBase,
    title: pickText(options.title, DEFAULT_TITLE, 120),
    subtitle: options.subtitle === undefined ? undefined : pickText(options.subtitle, "", 120),
    placeholder: pickText(options.placeholder, DEFAULT_PLACEHOLDER, 120),
    welcome: options.welcome === undefined ? undefined : pickText(options.welcome, "", 2000),
    suggestions: [...suggestions],
    getContext,
    getAccessToken,
    request,
    timeoutMs,
    toolbar,
    accentColor,
    panelWidth,
    zIndex,
    onOpenChange,
    infographic,
    explain,
  };
}

function clearNode(node: Element): void {
  while (node.firstChild !== null) node.removeChild(node.firstChild);
}

function findNonce(): string | undefined {
  const nonce = document.querySelector<HTMLScriptElement>("script[nonce]")?.nonce;
  return nonce ? nonce : undefined;
}

function sparkleIcon(): Element {
  return svgIcon(SPARKLE_PATH);
}

/** One 24x24 icon: filled, or drawn with a stroke of the given width. */
function svgIcon(d: string, stroke?: number): Element {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", d);
  path.setAttribute("fill", stroke === undefined ? "currentColor" : "none");
  if (stroke !== undefined) {
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", String(stroke));
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
  }
  svg.append(path);
  return svg;
}

function renderIcon(button: HTMLElement, icon: string | (() => Element) | undefined, label: string): void {
  if (typeof icon === "function") {
    const node = icon();
    if (!(node instanceof Element)) throw new Error("AgentTalk: icon factory must return an Element.");
    button.append(node);
    return;
  }
  button.textContent = icon ?? label.charAt(0);
}

function renderMarkdown(target: HTMLElement, markdown: string): void {
  target.innerHTML = markdownToHtml(markdown);
  // A link followed in place would leave the host page and lose the conversation.
  for (const link of target.querySelectorAll("a[href]")) {
    link.setAttribute("target", "_blank");
    link.setAttribute("rel", "noopener noreferrer");
  }
}

function toolStatus(status: "started" | "finished" | "failed", name: string): string {
  const label = name === "" ? "a tool" : name;
  if (status === "started") return `Running ${label}…`;
  if (status === "finished") return `Finished ${label}.`;
  return `${name === "" ? "A tool" : name} failed.`;
}

function validateId(id: unknown): string {
  if (typeof id !== "string" || !ID_PATTERN.test(id)) throw new Error("AgentTalk: invalid toolbar id.");
  return id;
}

function validateLabel(label: unknown): string {
  if (!isShortText(label)) throw new Error("AgentTalk: invalid toolbar label.");
  return label;
}

class MountedWidget implements AgentTalkWidget {
  private readonly config: ResolvedConfig;
  private readonly transport: TransportOptions;
  private readonly host: HTMLElement;
  private readonly root: ShadowRoot;
  private readonly toolbar: HTMLElement;
  private readonly surface: HTMLElement;
  private readonly entries = new Map<string, Entry>();
  private readonly teardown: Array<() => void> = [];
  private readonly chat: HTMLElement;
  private readonly log: HTMLElement;
  private readonly chips: HTMLElement;
  private readonly status: HTMLElement;
  private readonly input: HTMLTextAreaElement;
  private readonly sendButton: HTMLButtonElement;
  private readonly stopButton: HTMLButtonElement;
  private readonly retryButton: HTMLButtonElement;
  private activeId: string | null = null;
  private trigger: HTMLElement | null = null;
  private generation = 0;
  private turn: TurnState | null = null;
  private retryQuestion: string | null = null;
  private retryPreparedQuery: string | null = null;
  private serverSessionId: string | null = null;
  private conversationId: string = randomId();
  private destroyed = false;
  private infographicBusy = false;
  private infographicVisible = false;
  private explainVisible = false;
  private infographicLifecycle:
    | { onVisible: (visible: boolean) => void; onReset: () => void }
    | null = null;

  constructor(config: ResolvedConfig) {
    this.config = config;
    this.transport = {
      apiBase: config.apiBase,
      agent: config.agent,
      request: config.request,
      getAccessToken: config.getAccessToken,
    };
    this.host = element("div");
    this.host.setAttribute("data-agenttalk-host", "");
    this.host.style.setProperty("--agenttalk-panel-width", `${config.panelWidth}px`);
    this.host.style.setProperty("--agenttalk-z", String(config.zIndex));
    if (config.accentColor !== undefined) this.host.style.setProperty("--agenttalk-accent", config.accentColor);
    this.root = this.host.attachShadow({ mode: "open" });

    const style = element("style");
    style.textContent = `${styles}\n${infographicStyles}`;
    const nonce = findNonce();
    if (nonce !== undefined) style.nonce = nonce;

    this.toolbar = element("div", "edge-toolbar");
    this.toolbar.setAttribute("role", "toolbar");
    this.toolbar.setAttribute("aria-orientation", "vertical");
    this.toolbar.setAttribute("aria-label", `${config.title} tools`);
    this.toolbar.hidden = !config.toolbar;

    this.surface = element("div", "surface");
    this.surface.hidden = true;

    const chat = element("section", "panel chat-panel");
    chat.id = `${RESERVED_PANEL_ID}-panel`;
    chat.setAttribute("role", "region");
    chat.setAttribute("aria-label", config.title);
    chat.tabIndex = -1;
    const header = element("div", "header");
    const heading = element("div", "heading");
    heading.append(element("h2", "title", config.title));
    if (config.subtitle !== undefined) heading.append(element("div", "subtitle", config.subtitle));
    const newButton = element("button", "head-btn clear");
    newButton.type = "button";
    newButton.title = "New chat";
    newButton.setAttribute("aria-label", "New chat");
    newButton.append(svgIcon(TRASH_PATH, 2));
    const closeButton = element("button", "head-btn");
    closeButton.type = "button";
    closeButton.title = "Close";
    closeButton.setAttribute("aria-label", "Close");
    closeButton.append(svgIcon(CHEVRON_PATH, 2));
    header.append(sparkleIcon(), heading, newButton, closeButton);
    this.chat = chat;
    this.log = element("div", "log");
    this.log.setAttribute("role", "log");
    this.log.setAttribute("aria-live", "off");
    this.chips = element("div", "chips");
    this.status = element("div", "status");
    this.status.setAttribute("role", "status");
    const controls = element("div", "controls");
    this.retryButton = element("button", "btn", "Retry");
    this.retryButton.type = "button";
    this.stopButton = element("button", "btn", "Stop");
    this.stopButton.type = "button";
    controls.append(this.retryButton, this.stopButton);
    const form = element("form", "composer");
    this.input = element("textarea");
    this.input.rows = 1;
    this.input.placeholder = config.placeholder;
    this.input.setAttribute("aria-label", config.placeholder);
    this.sendButton = element("button", "send");
    this.sendButton.type = "submit";
    this.sendButton.setAttribute("aria-label", "Send");
    this.sendButton.append(svgIcon(SEND_PATH, 2.5));
    form.append(this.input, this.sendButton);
    chat.append(header, this.log, this.chips, this.status, controls, form);
    this.surface.append(chat);
    this.root.append(style, this.toolbar, this.surface);
    document.body.append(this.host);

    this.listen(form, "submit", (event) => {
      event.preventDefault();
      this.submitComposer();
    });
    this.listen(this.input, "input", () => this.growComposer());
    this.listen(this.input, "keydown", (event) => this.onComposerKey(event as KeyboardEvent));
    this.listen(closeButton, "click", () => this.close());
    this.listen(newButton, "click", () => this.newConversation());
    this.listen(this.stopButton, "click", () => this.stop());
    this.listen(this.retryButton, "click", () => this.retry());
    this.listen(this.root, "keydown", (event) => this.onRootKey(event as KeyboardEvent));
    this.listen(this.toolbar, "keydown", (event) => this.onToolbarKey(event as KeyboardEvent));

    this.mountEntry({
      id: RESERVED_PANEL_ID,
      kind: "panel",
      label: config.title,
      icon: () => sparkleIcon(),
      container: chat,
    });
    this.resetLog();
    this.updateControls();
    if (config.explain !== undefined) {
      // Bound one by one: a spread would drop the methods of a class-based adapter.
      const source = config.explain;
      const options = {
        getWidgets: source.getWidgets.bind(source),
        getContext: source.getContext?.bind(source) ?? config.getContext,
        onSelectionModeChange: source.onSelectionModeChange?.bind(source),
        onWidgetsChanged: source.onWidgetsChanged?.bind(source),
      };
      this.teardown.push(
        attachExplainPanel(this, options, async (query, label) => {
          this.assertLive();
          if (this.turn !== null || this.infographicBusy) throw new Error("AgentTalk: a turn is already in progress.");
          this.open();
          await this.runTurn(label, false, query);
        }),
      );
    }
    if (config.infographic !== undefined) {
      const disposeInfographic = attachInfographicPanel(this, config.infographic, {
        agent: config.agent,
        request: authenticatedRequest(this.transport),
        root: this.root,
        getContext: () => config.getContext?.() ?? null,
        getSession: () => this.serverSessionId ?? this.conversationId,
        acquire: () => {
          if (this.destroyed || this.turn !== null || this.infographicBusy) return false;
          this.infographicBusy = true;
          this.updateControls();
          return true;
        },
        release: () => {
          if (!this.infographicBusy) return;
          this.infographicBusy = false;
          this.updateControls();
        },
        subscribe: (onVisible, onReset) => {
          this.infographicLifecycle = { onVisible, onReset };
          return () => {
            if (this.infographicLifecycle?.onVisible === onVisible) this.infographicLifecycle = null;
          };
        },
      });
      this.teardown.push(disposeInfographic);
    }
  }

  open(): void {
    if (this.destroyed) return;
    this.activate(RESERVED_PANEL_ID, null);
  }

  close(): void {
    if (this.destroyed || this.activeId === null) return;
    const restoreTo = this.trigger;
    const hadFocus = this.root.activeElement !== null;
    this.trigger = null;
    this.activeId = null;
    this.syncSurface();
    if (hadFocus && restoreTo !== null && restoreTo.isConnected) restoreTo.focus();
    this.config.onOpenChange?.(false);
  }

  toggle(): void {
    if (this.destroyed) return;
    if (this.activeId === RESERVED_PANEL_ID) this.close();
    else this.activate(RESERVED_PANEL_ID, null);
  }

  async send(question: string): Promise<void> {
    this.assertLive();
    if (typeof question !== "string") throw new TypeError("AgentTalk: question must be a string.");
    const text = question.trim();
    if (text === "") throw invalidConfig();
    if (this.turn !== null || this.infographicBusy) throw new Error("AgentTalk: a turn is already in progress.");
    await this.runTurn(text, false);
  }

  newConversation(): void {
    if (this.destroyed) return;
    this.generation += 1;
    this.infographicLifecycle?.onReset();
    this.infographicBusy = false;
    const turn = this.turn;
    this.turn = null;
    if (turn !== null) {
      if (turn.timer !== null) clearTimeout(turn.timer);
      turn.controller.abort();
    }
    if (this.activeId === "explain") this.activate(RESERVED_PANEL_ID, null);
    this.serverSessionId = null;
    this.conversationId = randomId();
    this.retryQuestion = null;
    this.retryPreparedQuery = null;
    this.resetLog();
    this.setStatus("");
    this.updateControls();
  }

  stop(): void {
    this.turn?.controller.abort();
  }

  destroy(): void {
    if (this.destroyed) return;
    const wasOpen = this.activeId !== null;
    this.destroyed = true;
    this.generation += 1;
    this.infographicLifecycle?.onReset();
    this.infographicBusy = false;
    const turn = this.turn;
    this.turn = null;
    if (turn !== null) {
      if (turn.timer !== null) clearTimeout(turn.timer);
      turn.controller.abort();
    }
    this.retryQuestion = null;
    this.retryPreparedQuery = null;
    this.activeId = null;
    this.syncSurface();
    for (const entry of this.entries.values()) {
      try {
        entry.cleanup?.();
      } catch (error) {
        console.warn("AgentTalk: a panel cleanup failed.", error);
      }
    }
    this.entries.clear();
    for (const off of this.teardown.splice(0)) off();
    this.host.remove();
    if (wasOpen) this.config.onOpenChange?.(false);
  }

  addAction(action: ToolbarAction): () => void {
    this.assertLive();
    const id = this.assertFreeId(action.id);
    const label = validateLabel(action.label);
    if (typeof action.onClick !== "function") throw new Error("AgentTalk: invalid toolbar action.");
    const entry = this.mountEntry({
      id,
      kind: "action",
      label,
      icon: action.icon,
      container: null,
      onClick: () => action.onClick(this),
    });
    return () => this.removeEntry(entry);
  }

  addPanel(panel: ToolbarPanel): () => void {
    this.assertLive();
    const id = this.assertFreeId(panel.id);
    const label = validateLabel(panel.label);
    if (typeof panel.render !== "function") throw new Error("AgentTalk: invalid toolbar panel.");
    const container = element("section", "host-panel");
    container.id = `${id}-panel`;
    container.setAttribute("role", "region");
    container.setAttribute("aria-label", label);
    container.tabIndex = -1;
    container.hidden = true;
    container.setAttribute("inert", "");
    const entry = this.mountEntry({ id, kind: "panel", label, icon: panel.icon, container });
    if (!this.config.toolbar) {
      // Without the toolbar this is the only way to dismiss the panel by touch.
      const dismiss = element("button", "icon-btn panel-close", "×");
      dismiss.type = "button";
      dismiss.setAttribute("aria-label", "Close");
      dismiss.addEventListener("click", () => this.close());
      container.append(dismiss);
    }
    try {
      const result = panel.render(container);
      entry.cleanup = typeof result === "function" ? result : undefined;
    } catch (error) {
      this.removeEntry(entry);
      throw error;
    }
    return () => this.removeEntry(entry);
  }

  openPanel(id: string): void {
    if (this.destroyed) return;
    const entry = this.entries.get(id);
    if (entry === undefined || entry.kind !== "panel") throw new Error("AgentTalk: unknown panel.");
    this.activate(id, null);
  }

  private listen(target: EventTarget, type: string, handler: (event: Event) => void): void {
    target.addEventListener(type, handler);
    this.teardown.push(() => target.removeEventListener(type, handler));
  }

  private assertLive(): void {
    if (this.destroyed) throw new Error("AgentTalk: this instance was destroyed.");
  }

  private assertFreeId(id: unknown): string {
    const checked = validateId(id);
    if (checked === RESERVED_PANEL_ID) throw new Error("AgentTalk: reserved toolbar id.");
    if (this.entries.has(checked)) throw new Error("AgentTalk: duplicate toolbar id.");
    return checked;
  }

  private mountEntry(spec: {
    id: string;
    kind: "action" | "panel";
    label: string;
    icon?: string | (() => Element);
    container: HTMLElement | null;
    onClick?: () => void;
  }): Entry {
    const button = element("button", "edge-btn");
    button.type = "button";
    button.setAttribute("aria-label", spec.label);
    button.setAttribute("data-label", spec.label);
    renderIcon(button, spec.icon, spec.label);
    if (spec.kind === "panel") {
      button.setAttribute("aria-expanded", "false");
      button.setAttribute("aria-controls", `${spec.id}-panel`);
    }
    if (spec.container !== null && spec.container.parentNode !== this.surface) this.surface.append(spec.container);
    this.toolbar.append(button);
    const entry: Entry = { id: spec.id, kind: spec.kind, button, container: spec.container, cleanup: undefined };
    this.entries.set(spec.id, entry);
    this.listen(button, "click", () => {
      if (entry.kind === "action") spec.onClick?.();
      else this.selectPanel(entry.id, button);
    });
    this.ensureTabStop();
    this.syncSurface();
    return entry;
  }

  private removeEntry(entry: Entry): void {
    if (this.entries.get(entry.id) !== entry) return;
    if (this.activeId === entry.id) this.close();
    this.entries.delete(entry.id);
    entry.button.remove();
    try {
      entry.cleanup?.();
    } finally {
      entry.container?.remove();
      this.ensureTabStop();
      this.syncSurface();
    }
  }

  private activate(id: string, trigger: HTMLElement | null): void {
    const entry = this.entries.get(id);
    if (entry === undefined || entry.kind !== "panel" || entry.container === null) {
      throw new Error("AgentTalk: unknown panel.");
    }
    const wasOpen = this.activeId !== null;
    if (trigger !== null) this.trigger = trigger;
    else if (!wasOpen) this.trigger = this.externalFocus();
    this.activeId = id;
    this.syncSurface();
    if (!wasOpen) this.config.onOpenChange?.(true);
    (id === RESERVED_PANEL_ID ? this.input : entry.container).focus();
  }

  private selectPanel(id: string, trigger: HTMLElement): void {
    if (this.activeId === id) this.close();
    else this.activate(id, trigger);
  }

  private externalFocus(): HTMLElement | null {
    const active = document.activeElement;
    return active instanceof HTMLElement && !this.host.contains(active) ? active : null;
  }

  private syncSurface(): void {
    const infographicVisible = this.activeId === "infographic";
    const explainVisible = this.activeId === "explain";
    if (this.infographicVisible && !infographicVisible) {
      this.infographicVisible = false;
      this.infographicLifecycle?.onVisible(false);
    }
    if (this.explainVisible && !explainVisible) this.setExplainVisible(false);
    this.surface.hidden = this.activeId === null;
    this.toolbar.classList.toggle("is-open", this.activeId !== null);
    for (const entry of this.entries.values()) {
      if (entry.kind !== "panel" || entry.container === null) continue;
      const selected = entry.id === this.activeId;
      entry.container.hidden = !selected;
      if (selected) entry.container.removeAttribute("inert");
      else entry.container.setAttribute("inert", "");
      entry.button.setAttribute("aria-expanded", String(selected));
      entry.button.classList.toggle("is-selected", selected);
    }
    if (!this.infographicVisible && infographicVisible) {
      this.infographicVisible = true;
      this.infographicLifecycle?.onVisible(true);
    }
    if (!this.explainVisible && explainVisible) this.setExplainVisible(true);
  }

  private setExplainVisible(visible: boolean): void {
    if (visible === this.explainVisible) return;
    this.explainVisible = visible;
    this.entries.get("explain")?.container?.dispatchEvent(
      new CustomEvent<boolean>("agenttalk-panel-visible", { detail: visible }),
    );
  }

  private toolbarButtons(): HTMLButtonElement[] {
    return Array.from(this.toolbar.querySelectorAll<HTMLButtonElement>("button.edge-btn"));
  }

  private ensureTabStop(): void {
    const buttons = this.toolbarButtons();
    if (buttons.length === 0) return;
    const stop = buttons.find((button) => button.tabIndex === 0) ?? buttons[0];
    for (const button of buttons) button.tabIndex = button === stop ? 0 : -1;
  }

  private onToolbarKey(event: KeyboardEvent): void {
    const buttons = this.toolbarButtons();
    const index = buttons.indexOf(event.target as HTMLButtonElement);
    if (index === -1) return;
    let next: number;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowRight":
        next = (index + 1) % buttons.length;
        break;
      case "ArrowUp":
      case "ArrowLeft":
        next = (index - 1 + buttons.length) % buttons.length;
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = buttons.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    for (const button of buttons) button.tabIndex = button === buttons[next] ? 0 : -1;
    buttons[next].focus();
  }

  private onRootKey(event: KeyboardEvent): void {
    if (event.key === "Escape" && this.activeId !== null) {
      event.preventDefault();
      this.close();
    }
  }

  private onComposerKey(event: KeyboardEvent): void {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      this.submitComposer();
    }
  }

  /** One line that grows with the text; the CSS max-height ends the growth. */
  private growComposer(): void {
    this.input.style.height = "auto";
    this.input.style.height = `${this.input.scrollHeight}px`;
  }

  private submitComposer(): void {
    const question = this.input.value;
    if (question.trim() === "") return;
    if (this.turn !== null || this.infographicBusy) {
      this.setStatus(WAIT_MESSAGE);
      return;
    }
    this.input.value = "";
    this.growComposer();
    this.dispatch(question);
  }

  private dispatch(question: string): void {
    this.send(question).catch((error: unknown) => {
      this.setStatus(error instanceof Error ? error.message : "The question could not be sent.");
    });
  }

  private resetLog(): void {
    clearNode(this.log);
    clearNode(this.chips);
    // Before the first question the welcome text and the suggestions fill the panel from the top.
    this.chat.classList.add("is-empty");
    if (this.config.welcome !== undefined) this.appendMessage("assistant", this.config.welcome, false).classList.add("welcome");
    if (this.config.suggestions.length > 0) {
      this.renderChips(this.config.suggestions.map((label) => ({ label, prompt: label })));
    }
  }

  private renderChips(suggestions: readonly AgentTalkSuggestion[]): void {
    clearNode(this.chips);
    for (const suggestion of suggestions) {
      const chip = element("button", "chip", suggestion.label);
      chip.type = "button";
      chip.addEventListener("click", () => this.dispatch(suggestion.prompt));
      this.chips.append(chip);
    }
  }

  private appendMessage(role: "user" | "assistant", text: string, markdown: boolean): HTMLElement {
    const bubble = element("div", `msg ${role}`);
    if (markdown) renderMarkdown(bubble, text);
    else bubble.textContent = text;
    this.log.append(bubble);
    this.log.scrollTop = this.log.scrollHeight;
    return bubble;
  }

  /** Keep the log at the bottom while an answer grows, unless the reader has scrolled up. */
  private followStream(render: () => void): void {
    const atBottom = this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 40;
    render();
    if (atBottom) this.log.scrollTop = this.log.scrollHeight;
  }

  private appendNotice(text: string): void {
    this.log.append(element("div", "notice", text));
    this.log.scrollTop = this.log.scrollHeight;
  }

  private setStatus(text: string): void {
    this.status.textContent = text;
    // Announced to assistive technology only: the finished answer is already visible.
    this.status.classList.toggle("quiet", text === DONE_MESSAGE);
  }

  private updateControls(): void {
    const busy = this.turn !== null || this.infographicBusy;
    this.sendButton.disabled = busy;
    this.stopButton.hidden = this.turn === null;
    this.retryButton.hidden = busy || this.retryQuestion === null;
  }

  private armTimer(turn: TurnState): void {
    if (turn.controller.signal.aborted) return;
    if (turn.timer !== null) clearTimeout(turn.timer);
    turn.timer = setTimeout(() => {
      turn.timer = null;
      turn.controller.abort(new AgentTalkError("timeout"));
    }, this.config.timeoutMs);
  }

  private retry(): void {
    const question = this.retryQuestion;
    if (question === null || this.turn !== null || this.infographicBusy || this.destroyed) return;
    const preparedQuery = this.retryPreparedQuery;
    void this.runTurn(question, true, preparedQuery ?? undefined);
  }

  private buildQuery(question: string): string {
    let context: Context | null;
    try {
      context = this.config.getContext ? this.config.getContext() : null;
    } catch {
      throw invalidConfig();
    }
    if (context === null || typeof context !== "object" || typeof context.text !== "string") return question;
    if (context.text.trim() === "") return question;
    return `${question}\n\nContext:\n${context.text}`;
  }

  private handleEvent(turn: TurnState, bubble: HTMLElement, event: AgentTalkStreamEvent): void {
    if (turn.generation !== this.generation) return;
    switch (event.type) {
      case "text":
        turn.text += event.text;
        this.followStream(() => renderMarkdown(bubble, turn.text));
        break;
      case "tool":
        this.setStatus(toolStatus(event.status, event.name));
        break;
      case "suggestions":
        this.renderChips(event.suggestions);
        break;
      case "message":
        break;
    }
  }

  private async runTurn(question: string, retrying: boolean, preparedQuery?: string): Promise<void> {
    const turn: TurnState = {
      generation: this.generation,
      controller: new AbortController(),
      timer: null,
      text: "",
    };
    this.turn = turn;
    this.retryQuestion = null;
    this.retryPreparedQuery = null;
    clearNode(this.chips);
    this.chat.classList.remove("is-empty");
    if (retrying) this.appendNotice(RETRY_NOTICE);
    this.appendMessage("user", question, false);
    const bubble = this.appendMessage("assistant", "", true);
    bubble.setAttribute("aria-busy", "true");
    this.setStatus("Answering…");
    this.armTimer(turn);
    this.updateControls();

    let result: AgentTalkResult | null = null;
    let failure: AgentTalkError | null = null;
    try {
      const query = preparedQuery ?? this.buildQuery(question);
      result = await sendAgentTalkTurn(
        this.transport,
        { query, session_id: this.serverSessionId ?? this.conversationId, message_id: randomId() },
        turn.controller.signal,
        (event) => this.handleEvent(turn, bubble, event),
        () => this.armTimer(turn),
      );
    } catch (error) {
      failure = error instanceof AgentTalkError ? error : new AgentTalkError("server");
    }

    if (turn.timer !== null) clearTimeout(turn.timer);
    turn.timer = null;
    if (this.turn === turn) this.turn = null;
    if (turn.generation !== this.generation || this.destroyed) return;

    bubble.removeAttribute("aria-busy");
    if (result !== null) {
      if (result.sessionId !== null) this.serverSessionId = result.sessionId;
      const answer = result.text;
      this.followStream(() => renderMarkdown(bubble, answer));
      this.renderChips(result.suggestions);
      this.setStatus(DONE_MESSAGE);
    } else if (failure !== null) {
      if (failure.partialText !== "") renderMarkdown(bubble, failure.partialText);
      else bubble.remove();
      // The server says when re-sending an authorization-interrupted turn could repeat its effects.
      const retryAllowed =
        !(failure.category === "auth-required" && !failure.retrySafe) &&
        !(preparedQuery !== undefined && failure.status === 413);
      this.retryQuestion = retryAllowed ? question : null;
      this.retryPreparedQuery = retryAllowed ? preparedQuery ?? null : null;
      this.setStatus(
        preparedQuery !== undefined && failure.status === 413
          ? "Select fewer widgets and try again."
          : failure.message,
      );
    }
    this.updateControls();
  }
}
