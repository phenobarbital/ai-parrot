import type { AgentTalkWidget, Context } from "./agenttalk-widget";
import { element } from "./agenttalk-dom";
import { AgentTalkError, type AuthenticatedRequest } from "./agenttalk-transport";
import {
  downloadInfographicHtml,
  generateStandaloneInfographic,
  loadInfographicCatalogs,
  type InfographicArtifact,
  type InfographicCatalogs,
  type InfographicConfig,
  type InfographicWidget,
  describeWidget,
  PreviewUrlError,
} from "./agenttalk-infographic-api";

export interface StandaloneInfographicOptions {
  getWidgets: () => readonly InfographicWidget[];
  getContext?: () => Context | null;
  onSelectionModeChange?: (active: boolean) => void;
  /** Report render notifications, subscribed only while the panel is visible. */
  onWidgetsChanged?: (refresh: () => void) => () => void;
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
const PREVIEW_TIMEOUT_MS = 15_000;
const NO_INFOGRAPHIC_MESSAGE =
  "The agent did not return an infographic. Adjust the instructions or selected widgets and try again.";

/** A failure whose message the panel wrote itself, so it is safe to show. */
class PanelError extends Error {}

function field(label: string, control: HTMLElement): HTMLLabelElement {
  const wrapper = element("label", "infographic-field");
  wrapper.append(element("span", undefined, label), control);
  return wrapper;
}

function contextText(value: Context | null | undefined): string {
  if (value === null) return "";
  if (typeof value !== "object" || typeof value.text !== "string") {
    throw new PanelError("The dashboard context is invalid.");
  }
  return value.text;
}

function errorMessage(error: unknown, fallback: string): string {
  return (error instanceof AgentTalkError || error instanceof PanelError) && error.message !== "" ? error.message : fallback;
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
  // The callbacks and the timeout are validated by the widget's `resolveConfig`.
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;

  let disposed = false;
  let visible = false;
  let container: HTMLElement | null = null;
  let selectedIds = new Set<string>();
  let knownWidgets = new Map<string, InfographicWidget>();
  let unsubscribeWidgets: (() => void) | undefined;
  let hostOff: Array<() => void> = [];
  let catalogController: AbortController | null = null;
  let operation: { controller: AbortController; timer: ReturnType<typeof setTimeout> } | null = null;
  let downloadController: AbortController | null = null;
  let artifact: InfographicArtifact | null = null;
  let previewTimer: ReturnType<typeof setTimeout> | null = null;
  let revokeTimer: ReturnType<typeof setTimeout> | null = null;
  let objectUrl: string | null = null;
  let restoreFocus: HTMLElement | null = null;

  const title = element("input");
  title.type = "text";
  title.placeholder = "Optional title";
  const template = element("select");
  const theme = element("select");
  const language = element("input");
  language.type = "text";
  language.value = document.documentElement.lang;
  language.placeholder = "Agent default";
  const instructions = element("textarea");
  instructions.rows = 3;
  instructions.placeholder = "Optional instructions";
  const widgetList = element("fieldset", "infographic-widgets");
  const widgetLegend = element("legend", undefined, "Dashboard widgets");
  const all = element("input");
  all.type = "checkbox";
  const allLabel = element("label", "infographic-widget-choice");
  allLabel.append(all, document.createTextNode("Select all widgets"));
  widgetList.append(widgetLegend, allLabel);
  all.addEventListener("change", () => {
    const checked = all.checked;
    for (const input of widgetList.querySelectorAll<HTMLInputElement>("input")) {
      if (input === all || input.checked === checked) continue;
      input.checked = checked;
      input.dispatchEvent(new Event("change"));
    }
  });
  const catalogStatus = element("p", "infographic-note");
  const status = element("p", "infographic-status");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  const generate = element("button", "btn primary", "Generate Infographic");
  generate.type = "submit";
  const cancel = element("button", "btn", "Cancel");
  cancel.type = "button";
  cancel.hidden = true;

  const dialog = element("dialog", "infographic-preview");
  dialog.setAttribute("aria-labelledby", "agenttalk-infographic-preview-title");
  const dialogHeader = element("div", "infographic-preview-header");
  const dialogTitle = element("h2", undefined, "Infographic preview");
  dialogTitle.id = "agenttalk-infographic-preview-title";
  const previewStatus = element("p", "infographic-preview-status", "Loading preview…");
  previewStatus.setAttribute("role", "status");
  const iframe = element("iframe");
  iframe.title = "Generated infographic preview";
  iframe.setAttribute("sandbox", "allow-scripts");
  iframe.referrerPolicy = "no-referrer";
  const dialogActions = element("div", "infographic-actions");
  const retryPreview = element("button", "btn", "Retry preview");
  // Always offered: a frame blocked by CSP usually still fires `load`, so failure cannot be detected.
  retryPreview.type = "button";
  const save = element("button", "btn primary", "Save");
  save.type = "button";
  const close = element("button", "btn", "Close");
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

  function refreshCurrentWidgets(): void {
    if (!visible || disposed) return;
    try {
      refreshWidgets(false);
      status.textContent = "";
    } catch (error) {
      status.textContent = errorMessage(error, "Could not read dashboard widgets.");
    }
  }

  function detachHostControls(): void {
    for (const off of hostOff.splice(0)) off();
  }

  function readWidgets(): readonly InfographicWidget[] {
    const value: unknown = options.getWidgets();
    if (!Array.isArray(value)) throw new PanelError("The dashboard widget list is invalid.");
    const seen = new Set<string>();
    for (const item of value) {
      let id: string;
      try {
        id = describeWidget(item).id;
      } catch {
        throw new PanelError("The dashboard widget list is invalid.");
      }
      if (seen.has(id)) throw new PanelError("The dashboard widget list is invalid.");
      seen.add(id);
      const { selectionControl: control, title } = item as InfographicWidget;
      if (control !== undefined && (!(control instanceof HTMLInputElement) || control.type !== "checkbox")) {
        throw new PanelError(`The selection control for ${title} is not a checkbox.`);
      }
    }
    return value as readonly InfographicWidget[];
  }

  /** Generate is offered only with a selection; an unreadable widget list keeps it enabled so a click reports why. */
  function updateGenerate(): void {
    all.checked = knownWidgets.size > 0 && selectedIds.size === knownWidgets.size;
    all.indeterminate = selectedIds.size > 0 && selectedIds.size < knownWidgets.size;
    all.disabled = knownWidgets.size === 0;
    generate.disabled = operation !== null || selectedIds.size === 0;
  }

  function refreshWidgets(selectNew = true): void {
    const widgets = readWidgets();
    detachHostControls();
    while (widgetList.children.length > 2) widgetList.lastElementChild?.remove();
    const previous = knownWidgets;
    knownWidgets = new Map();
    const nextSelected = new Set<string>();
    for (const descriptor of widgets) {
      knownWidgets.set(descriptor.id, descriptor);
      const hadWidget = previous.has(descriptor.id);
      const checked = descriptor.selectionControl?.checked ?? (hadWidget ? selectedIds.has(descriptor.id) : selectNew);
      if (checked) nextSelected.add(descriptor.id);
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.checked = checked;
      const label = element("label", "infographic-widget-choice");
      label.append(checkbox, element("span", undefined, descriptor.title));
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
    if (widgets.length === 0) widgetList.append(element("p", "infographic-note", "No dashboard widgets are available."));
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
      timer: setTimeout(() => controller.abort(new PanelError("The infographic took too long to generate.")), timeoutMs),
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
          error instanceof AgentTalkError && error.category === "malformed" && !(error instanceof PreviewUrlError)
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
      const anchor = element("a");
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
    unsubscribeWidgets?.();
    unsubscribeWidgets = undefined;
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
      const heading = element("h2", undefined, "Create Infographic");
      const form = element("form", "infographic-panel");
      const actions = element("div", "infographic-actions");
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
        unsubscribeWidgets = options.onWidgetsChanged?.(refreshCurrentWidgets);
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
