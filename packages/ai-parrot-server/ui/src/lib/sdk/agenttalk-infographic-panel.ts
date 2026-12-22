import type { AgentTalkWidget, Context } from "./agenttalk-widget";
import { AgentTalkError, type AuthenticatedRequest } from "./agenttalk-transport";
import {
  downloadInfographicHtml,
  generateStandaloneInfographic,
  loadInfographicCatalogs,
  type InfographicArtifact,
  type InfographicCatalogs,
  type InfographicConfig,
  type InfographicWidget,
} from "./agenttalk-infographic-api";

export interface StandaloneInfographicOptions {
  getWidgets: () => readonly InfographicWidget[];
  getContext?: () => Context | null;
  onSelectionModeChange?: (active: boolean) => void;
  timeoutMs?: number;
}

export interface InfographicPanelIntegration {
  agent: string;
  request: AuthenticatedRequest;
  root: ShadowRoot;
  getContext: () => Context | null;
  getSession: () => string;
  acquire: () => boolean;
  release: () => void;
  adoptSession: (sessionId: string) => void;
  subscribe: (onVisible: (visible: boolean) => void, onReset: () => void) => () => void;
}

const PANEL_ID = "infographic";
const DEFAULT_TIMEOUT_MS = 300_000;
const MAX_TIMEOUT_MS = 3_600_000;
const PREVIEW_TIMEOUT_MS = 15_000;
const NO_INFOGRAPHIC_MESSAGE =
  "The agent did not return an infographic. Adjust the instructions or selected widgets and try again.";

function node<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const result = document.createElement(tag);
  if (className !== undefined) result.className = className;
  if (text !== undefined) result.textContent = text;
  return result;
}

function field(label: string, control: HTMLElement): HTMLLabelElement {
  const wrapper = node("label", "infographic-field");
  wrapper.append(node("span", undefined, label), control);
  return wrapper;
}

function contextText(value: Context | null | undefined): string {
  if (value === null) return "";
  if (typeof value !== "object" || typeof value.text !== "string") {
    throw new Error("The dashboard context is invalid.");
  }
  return value.text;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message.trim() !== "" ? error.message : fallback;
}

function safeFilename(artifactId: string): string {
  const stem = artifactId.replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^\.+/, "").slice(0, 120);
  return `${stem || "infographic"}.html`;
}

/** Register the optional panel and return an idempotent disposer. */
export function attachInfographicPanel(
  widget: AgentTalkWidget,
  options: StandaloneInfographicOptions,
  integration: InfographicPanelIntegration,
): () => void {
  if (typeof options.getWidgets !== "function") throw new Error("AgentTalk: infographic.getWidgets is required.");
  if (options.getContext !== undefined && typeof options.getContext !== "function") {
    throw new Error("AgentTalk: invalid infographic context callback.");
  }
  if (options.onSelectionModeChange !== undefined && typeof options.onSelectionModeChange !== "function") {
    throw new Error("AgentTalk: invalid infographic selection callback.");
  }
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0 || timeoutMs > MAX_TIMEOUT_MS) {
    throw new Error("AgentTalk: invalid infographic timeout.");
  }

  let disposed = false;
  let visible = false;
  let container: HTMLElement | null = null;
  let selectedIds = new Set<string>();
  let knownWidgets = new Map<string, InfographicWidget>();
  let hostOff: Array<() => void> = [];
  let catalogController: AbortController | null = null;
  let operation: { controller: AbortController; timer: ReturnType<typeof setTimeout> } | null = null;
  let downloadController: AbortController | null = null;
  let artifact: InfographicArtifact | null = null;
  let previewTimer: ReturnType<typeof setTimeout> | null = null;
  let revokeTimer: ReturnType<typeof setTimeout> | null = null;
  let objectUrl: string | null = null;
  let restoreFocus: HTMLElement | null = null;

  const title = node("input");
  title.type = "text";
  title.placeholder = "Optional title";
  const template = node("select");
  const theme = node("select");
  const language = node("input");
  language.type = "text";
  language.value = document.documentElement.lang;
  language.placeholder = "Agent default";
  const instructions = node("textarea");
  instructions.rows = 3;
  instructions.placeholder = "Optional instructions";
  const widgetList = node("fieldset", "infographic-widgets");
  const widgetLegend = node("legend", undefined, "Dashboard widgets");
  widgetList.append(widgetLegend);
  const catalogStatus = node("p", "infographic-note");
  const status = node("p", "infographic-status");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  const generate = node("button", "btn primary", "Generate Infographic");
  generate.type = "submit";
  const cancel = node("button", "btn", "Cancel");
  cancel.type = "button";
  cancel.hidden = true;

  const dialog = node("dialog", "infographic-preview");
  dialog.setAttribute("aria-labelledby", "agenttalk-infographic-preview-title");
  const dialogHeader = node("div", "infographic-preview-header");
  const dialogTitle = node("h2", undefined, "Infographic preview");
  dialogTitle.id = "agenttalk-infographic-preview-title";
  const previewStatus = node("p", "infographic-preview-status", "Loading preview…");
  previewStatus.setAttribute("role", "status");
  const iframe = node("iframe");
  iframe.title = "Generated infographic preview";
  iframe.setAttribute("sandbox", "allow-scripts");
  iframe.referrerPolicy = "no-referrer";
  const dialogActions = node("div", "infographic-actions");
  const retryPreview = node("button", "btn", "Retry preview");
  // Always offered: a frame blocked by CSP usually still fires `load`, so failure cannot be detected.
  retryPreview.type = "button";
  const save = node("button", "btn primary", "Save");
  save.type = "button";
  const close = node("button", "btn", "Close");
  close.type = "button";
  dialogHeader.append(dialogTitle, close);
  dialogActions.append(retryPreview, save);
  dialog.append(dialogHeader, previewStatus, iframe, dialogActions);
  integration.root.append(dialog);

  function setSelectionMode(active: boolean): void {
    try {
      options.onSelectionModeChange?.(active);
    } catch {
      status.textContent = "The dashboard could not change widget selection mode.";
    }
  }

  function detachHostControls(): void {
    for (const off of hostOff.splice(0)) off();
  }

  function readWidgets(): readonly InfographicWidget[] {
    const value: unknown = options.getWidgets();
    if (!Array.isArray(value)) throw new Error("The dashboard widget list is invalid.");
    const seen = new Set<string>();
    for (const item of value) {
      if (
        typeof item !== "object" ||
        item === null ||
        typeof item.id !== "string" ||
        item.id.trim() === "" ||
        typeof item.title !== "string" ||
        item.title.trim() === "" ||
        seen.has(item.id)
      ) {
        throw new Error("The dashboard widget list is invalid.");
      }
      seen.add(item.id);
      if (
        item.selectionControl !== undefined &&
        (!(item.selectionControl instanceof HTMLInputElement) || item.selectionControl.type !== "checkbox")
      ) {
        throw new Error(`The selection control for ${item.title} is not a checkbox.`);
      }
    }
    return value as readonly InfographicWidget[];
  }

  /** Generate is offered only with a selection; an unreadable widget list keeps it enabled so a click reports why. */
  function updateGenerate(): void {
    generate.disabled = operation !== null || selectedIds.size === 0;
  }

  function refreshWidgets(selectNew = true): void {
    const widgets = readWidgets();
    detachHostControls();
    while (widgetList.children.length > 1) widgetList.lastElementChild?.remove();
    const previous = knownWidgets;
    knownWidgets = new Map();
    const nextSelected = new Set<string>();
    for (const descriptor of widgets) {
      knownWidgets.set(descriptor.id, descriptor);
      const hadWidget = previous.has(descriptor.id);
      const checked = descriptor.selectionControl?.checked ?? (hadWidget ? selectedIds.has(descriptor.id) : selectNew);
      if (checked) nextSelected.add(descriptor.id);
      const checkbox = node("input");
      checkbox.type = "checkbox";
      checkbox.checked = checked;
      const label = node("label", "infographic-widget-choice");
      label.append(checkbox, node("span", undefined, descriptor.title));
      widgetList.append(label);
      const update = (selected: boolean): void => {
        checkbox.checked = selected;
        if (descriptor.selectionControl !== undefined) descriptor.selectionControl.checked = selected;
        if (selected) selectedIds.add(descriptor.id);
        else selectedIds.delete(descriptor.id);
        updateGenerate();
      };
      const onPanelChange = (): void => update(checkbox.checked);
      checkbox.addEventListener("change", onPanelChange);
      hostOff.push(() => checkbox.removeEventListener("change", onPanelChange));
      if (descriptor.selectionControl !== undefined) {
        descriptor.selectionControl.checked = checked;
        const host = descriptor.selectionControl;
        const onHostChange = (): void => update(host.checked);
        host.addEventListener("change", onHostChange);
        hostOff.push(() => host.removeEventListener("change", onHostChange));
      }
    }
    selectedIds = nextSelected;
    updateGenerate();
    if (widgets.length === 0) widgetList.append(node("p", "infographic-note", "No dashboard widgets are available."));
  }

  function populateCatalog(select: HTMLSelectElement, choices: readonly { name: string; description?: string }[]): void {
    const current = select.value;
    select.replaceChildren(new Option("Automatic", ""));
    for (const choice of choices) {
      const option = new Option(choice.name, choice.name);
      if (choice.description !== undefined) option.title = choice.description;
      select.append(option);
    }
    if (Array.from(select.options).some((option) => option.value === current)) select.value = current;
  }

  async function loadCatalogs(): Promise<void> {
    catalogController?.abort();
    const controller = new AbortController();
    catalogController = controller;
    catalogStatus.textContent = "Loading templates and themes…";
    try {
      const catalogs: InfographicCatalogs = await loadInfographicCatalogs(integration.request, controller.signal);
      if (catalogController !== controller || !visible) return;
      populateCatalog(template, catalogs.templates.choices);
      populateCatalog(theme, catalogs.themes.choices);
      const failed = [catalogs.templates.failed && "templates", catalogs.themes.failed && "themes"].filter(Boolean);
      catalogStatus.textContent = failed.length === 0 ? "" : `Could not load ${failed.join(" and ")}; Automatic remains available. Reopen the panel to retry.`;
    } catch (error) {
      if (!controller.signal.aborted) catalogStatus.textContent = errorMessage(error, "Could not load catalogs. Reopen the panel to retry.");
    } finally {
      if (catalogController === controller) catalogController = null;
    }
  }

  function releaseOperation(owner: typeof operation): void {
    if (owner === null || operation !== owner) return;
    clearTimeout(owner.timer);
    operation = null;
    updateGenerate();
    cancel.hidden = true;
    integration.release();
  }

  function cancelOperation(): void {
    const current = operation;
    if (current === null) return;
    current.controller.abort();
    releaseOperation(current);
    status.textContent = "Infographic generation was stopped.";
  }

  function clearPreviewTimer(): void {
    if (previewTimer !== null) clearTimeout(previewTimer);
    previewTimer = null;
  }

  function startPreview(): void {
    if (artifact === null) return;
    clearPreviewTimer();
    previewStatus.textContent = "Loading preview…";
    iframe.src = artifact.htmlUrl.href;
    previewTimer = setTimeout(() => {
      previewTimer = null;
      previewStatus.textContent = "The preview did not load. Check the frame policy, then retry.";
    }, PREVIEW_TIMEOUT_MS);
  }

  function closeDialog(): void {
    clearPreviewTimer();
    if (downloadController !== null) {
      downloadController.abort();
      downloadController = null;
      save.disabled = false;
      integration.release();
    }
    if (revokeTimer !== null) clearTimeout(revokeTimer);
    revokeTimer = null;
    if (objectUrl !== null) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    iframe.removeAttribute("src");
    if (typeof dialog.close === "function" && dialog.open) dialog.close();
    else dialog.removeAttribute("open");
    if (restoreFocus?.isConnected) restoreFocus.focus();
    restoreFocus = null;
    artifact = null;
  }

  function openDialog(result: InfographicArtifact): void {
    closeDialog();
    artifact = result;
    restoreFocus = integration.root.activeElement instanceof HTMLElement ? integration.root.activeElement : generate;
    dialogTitle.textContent = result.template === undefined
      ? "Infographic preview"
      : `Infographic preview — ${result.template}${result.theme === undefined ? "" : ` / ${result.theme}`}`;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    startPreview();
    close.focus();
  }

  async function submit(): Promise<void> {
    if (operation !== null) return;
    const chosen = Array.from(selectedIds);
    try {
      // A widget the user has not seen is never selected on their behalf.
      refreshWidgets(false);
    } catch (error) {
      status.textContent = errorMessage(error, "Could not read dashboard widgets.");
      return;
    }
    if (chosen.some((id) => !knownWidgets.has(id))) {
      status.textContent = "The dashboard widgets changed. Review the selection and generate again.";
      return;
    }
    const widgets = Array.from(knownWidgets.values()).filter((item) => selectedIds.has(item.id));
    if (widgets.length === 0) {
      status.textContent = "Select at least one current dashboard widget.";
      return;
    }
    let context: string;
    try {
      context = contextText(options.getContext === undefined ? integration.getContext() : options.getContext());
    } catch (error) {
      status.textContent = errorMessage(error, "Could not read dashboard filters.");
      return;
    }
    if (!integration.acquire()) {
      status.textContent = "Wait for the current AgentTalk request to finish.";
      return;
    }
    const controller = new AbortController();
    const owner = {
      controller,
      timer: setTimeout(() => controller.abort(new Error("The infographic took too long to generate.")), timeoutMs),
    };
    operation = owner;
    generate.disabled = true;
    cancel.hidden = false;
    status.textContent = "Generating infographic…";
    const config: InfographicConfig = {
      title: title.value,
      template: template.value || null,
      theme: theme.value || null,
      language: language.value,
      instructions: instructions.value,
    };
    try {
      const result = await generateStandaloneInfographic(
        integration.request,
        integration.agent,
        integration.getSession(),
        widgets,
        context,
        config,
        controller.signal,
      );
      if (operation !== owner || controller.signal.aborted || !visible) return;
      integration.adoptSession(result.sessionId);
      status.textContent = "Infographic generated.";
      openDialog(result);
    } catch (error) {
      if (operation === owner && !controller.signal.aborted) {
        // A reply without a rendered infographic surfaces as `malformed`; say what to do about it.
        status.textContent =
          error instanceof AgentTalkError && error.category === "malformed"
            ? NO_INFOGRAPHIC_MESSAGE
            : errorMessage(error, "The infographic could not be generated. Try again.");
      } else if (operation === owner) {
        status.textContent = errorMessage(controller.signal.reason, "Infographic generation was stopped.");
      }
    } finally {
      releaseOperation(owner);
    }
  }

  async function saveArtifact(): Promise<void> {
    if (artifact === null || downloadController !== null) return;
    if (!integration.acquire()) {
      previewStatus.textContent = "Wait for the current AgentTalk request to finish before saving.";
      return;
    }
    const currentArtifact = artifact;
    const controller = new AbortController();
    downloadController = controller;
    save.disabled = true;
    previewStatus.textContent = "Preparing download…";
    try {
      const blob = await downloadInfographicHtml(integration.request, integration.agent, currentArtifact, controller.signal);
      if (downloadController !== controller || controller.signal.aborted || !dialog.open) return;
      objectUrl = URL.createObjectURL(blob);
      const anchor = node("a");
      anchor.href = objectUrl;
      anchor.download = safeFilename(currentArtifact.artifactId);
      dialog.append(anchor);
      anchor.click();
      anchor.remove();
      previewStatus.textContent = "Download started.";
      revokeTimer = setTimeout(() => {
        if (objectUrl !== null) URL.revokeObjectURL(objectUrl);
        objectUrl = null;
        revokeTimer = null;
      }, 0);
    } catch (error) {
      if (!controller.signal.aborted) previewStatus.textContent = errorMessage(error, "The download failed. Try Save again.");
    } finally {
      if (downloadController === controller) {
        downloadController = null;
        save.disabled = false;
        integration.release();
      }
    }
  }

  function deactivate(): void {
    if (!visible) return;
    visible = false;
    setSelectionMode(false);
    detachHostControls();
    catalogController?.abort();
    catalogController = null;
    cancelOperation();
    closeDialog();
  }

  const removePanel = widget.addPanel({
    id: PANEL_ID,
    label: "Create Infographic",
    render(panel) {
      container = panel;
      const heading = node("h2", undefined, "Create Infographic");
      const form = node("form", "infographic-panel");
      const actions = node("div", "infographic-actions");
      actions.append(generate, cancel);
      form.append(
        heading,
        widgetList,
        field("Title", title),
        field("Template", template),
        field("Theme", theme),
        field("Language", language),
        field("Additional instructions", instructions),
        catalogStatus,
        status,
        actions,
      );
      panel.append(form);
      const onSubmit = (event: Event): void => {
        event.preventDefault();
        void submit();
      };
      form.addEventListener("submit", onSubmit);
      cancel.addEventListener("click", cancelOperation);
      return () => {
        form.removeEventListener("submit", onSubmit);
        cancel.removeEventListener("click", cancelOperation);
      };
    },
  });

  const unsubscribe = integration.subscribe(
    (active) => {
      if (disposed || active === visible) return;
      if (!active) {
        deactivate();
        return;
      }
      visible = true;
      setSelectionMode(true);
      try {
        refreshWidgets();
        status.textContent = "";
      } catch (error) {
        status.textContent = errorMessage(error, "Could not read dashboard widgets.");
      }
      void loadCatalogs();
    },
    () => {
      catalogController?.abort();
      cancelOperation();
      closeDialog();
    },
  );

  const onIframeLoad = (): void => {
    clearPreviewTimer();
    previewStatus.textContent = "Preview loaded. If it looks blank, check the frame policy, then retry.";
  };
  const onIframeError = (): void => {
    clearPreviewTimer();
    previewStatus.textContent = "The preview could not load. Check the frame policy, then retry.";
  };
  const onDialogKeydown = (event: KeyboardEvent): void => {
    if (event.key === "Escape") {
      event.preventDefault();
      // The shadow root also listens for Escape and would close the whole panel.
      event.stopPropagation();
      closeDialog();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = [close, retryPreview, save].filter((item) => !item.hidden && !item.disabled);
    const index = focusable.indexOf(integration.root.activeElement as HTMLButtonElement);
    if (event.shiftKey && index <= 0) {
      event.preventDefault();
      focusable.at(-1)?.focus();
    } else if (!event.shiftKey && index === focusable.length - 1) {
      event.preventDefault();
      focusable[0]?.focus();
    }
  };
  const onDialogCancel = (event: Event): void => {
    event.preventDefault();
    closeDialog();
  };
  iframe.addEventListener("load", onIframeLoad);
  iframe.addEventListener("error", onIframeError);
  dialog.addEventListener("keydown", onDialogKeydown);
  dialog.addEventListener("cancel", onDialogCancel);
  close.addEventListener("click", closeDialog);
  retryPreview.addEventListener("click", startPreview);
  save.addEventListener("click", () => void saveArtifact());

  return () => {
    if (disposed) return;
    disposed = true;
    deactivate();
    unsubscribe();
    iframe.removeEventListener("load", onIframeLoad);
    iframe.removeEventListener("error", onIframeError);
    dialog.removeEventListener("keydown", onDialogKeydown);
    dialog.removeEventListener("cancel", onDialogCancel);
    close.removeEventListener("click", closeDialog);
    retryPreview.removeEventListener("click", startPreview);
    dialog.remove();
    container = null;
    removePanel();
  };
}
