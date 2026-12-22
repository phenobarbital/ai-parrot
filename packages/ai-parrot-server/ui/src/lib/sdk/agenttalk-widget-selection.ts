import type { StandaloneInfographicOptions } from "./agenttalk-infographic-panel";
import { describeWidget, type InfographicWidget } from "./agenttalk-infographic-api";
import { element } from "./agenttalk-dom";

/** A failure whose message a panel wrote itself, so it is safe to show. */
export class PanelError extends Error {}

/** Panel-side KPI chooser: the choice list, its tri-state control and the host checkbox bindings. */
export interface WidgetChooser {
  /**
   * Re-read the widgets and rebuild the choices. A host checkbox supplies its own state; `restore`
   * overrides it. A failed read throws and leaves the current choices untouched.
   */
  refresh(selectNew?: boolean, restore?: ReadonlySet<string>): void;
  /** Whether the last successful read listed this ID. */
  has(id: string): boolean;
  /** IDs selected now. */
  selectedIds(): Set<string>;
  /** Selected descriptors in report order. */
  selected(): InfographicWidget[];
  /** Detach every choice and host checkbox listener, keeping the selection. */
  release(): void;
  /** Release, then forget the choices and the selection. */
  reset(): void;
}

/** Read the host widgets, rejecting invalid descriptors, duplicate IDs and non-checkbox controls. */
function readWidgets(getWidgets: () => readonly InfographicWidget[]): readonly InfographicWidget[] {
  const value: unknown = getWidgets();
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

/** Build a chooser inside `list`, after whatever the caller already put there (a legend). */
export function createWidgetChooser(
  list: HTMLElement,
  getWidgets: () => readonly InfographicWidget[],
  onChange: () => void,
): WidgetChooser {
  let selectedIds = new Set<string>();
  let knownWidgets = new Map<string, InfographicWidget>();
  let hostOff: Array<() => void> = [];
  const all = element("input");
  all.type = "checkbox";
  const allLabel = element("label", "infographic-widget-choice");
  allLabel.append(all, document.createTextNode("Select all widgets"));
  list.append(allLabel);
  const fixedChildren = list.children.length;
  all.addEventListener("change", () => {
    const checked = all.checked;
    for (const input of list.querySelectorAll<HTMLInputElement>("input")) {
      if (input === all || input.checked === checked) continue;
      input.checked = checked;
      input.dispatchEvent(new Event("change"));
    }
  });

  function sync(): void {
    all.checked = knownWidgets.size > 0 && selectedIds.size === knownWidgets.size;
    all.indeterminate = selectedIds.size > 0 && selectedIds.size < knownWidgets.size;
    all.disabled = knownWidgets.size === 0;
    onChange();
  }

  function release(): void {
    for (const off of hostOff.splice(0)) off();
  }

  function removeChoices(): void {
    while (list.children.length > fixedChildren) list.lastElementChild?.remove();
  }

  function refresh(selectNew = true, restore?: ReadonlySet<string>): void {
    const widgets = readWidgets(getWidgets);
    release();
    removeChoices();
    const previous = knownWidgets;
    knownWidgets = new Map();
    const nextSelected = new Set<string>();
    for (const descriptor of widgets) {
      knownWidgets.set(descriptor.id, descriptor);
      const hadWidget = previous.has(descriptor.id);
      const checked = restore
        ? restore.has(descriptor.id)
        : (descriptor.selectionControl?.checked ?? (hadWidget ? selectedIds.has(descriptor.id) : selectNew));
      if (checked) nextSelected.add(descriptor.id);
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.checked = checked;
      const label = element("label", "infographic-widget-choice");
      label.append(checkbox, element("span", undefined, descriptor.title));
      list.append(label);
      const update = (selected: boolean): void => {
        checkbox.checked = selected;
        if (descriptor.selectionControl !== undefined) descriptor.selectionControl.checked = selected;
        if (selected) selectedIds.add(descriptor.id);
        else selectedIds.delete(descriptor.id);
        sync();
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
    sync();
    if (widgets.length === 0) list.append(element("p", "infographic-note", "No dashboard widgets are available."));
  }

  return {
    refresh,
    has: (id) => knownWidgets.has(id),
    selectedIds: () => new Set(selectedIds),
    selected: () => Array.from(knownWidgets.values()).filter((item) => selectedIds.has(item.id)),
    release,
    reset() {
      release();
      removeChoices();
      knownWidgets = new Map();
      selectedIds = new Set();
      sync();
    },
  };
}

/**
 * Bind FEAT-1070 to explicitly marked .widget elements within one report.
 * Each widget declares data-widget-id, data-widget-title and data-widget-value
 * (plain text or serialized chart data). A table can supply its rendered cells
 * instead. Call refresh() after replacing report content.
 */
export function createWidgetSelection(root: HTMLElement): StandaloneInfographicOptions & { refresh(): void } {
  const controls = new Map<HTMLElement, HTMLInputElement>();
  let refreshPanel: (() => void) | undefined;

  function clearDetached(): void {
    for (const [node, control] of controls) {
      if (!refreshPanel || !root.contains(node)) {
        control.remove();
        controls.delete(node);
      }
    }
  }

  return {
    onWidgetsChanged(refresh) {
      refreshPanel = refresh;
      return () => {
        refreshPanel = undefined;
        clearDetached();
      };
    },
    refresh() {
      refreshPanel?.();
    },
    getWidgets() {
      clearDetached();
      return Array.from(root.querySelectorAll<HTMLElement>(".widget")).map((node) => {
        const { widgetId: id, widgetTitle: title, widgetValue } = node.dataset;
        if (!id || !title) throw new Error("Missing widget ID or title.");
        let context = widgetValue;
        if (context === undefined) {
          const table = node.querySelector("table");
          if (!table) throw new Error("Missing widget data.");
          context = JSON.stringify(Array.from(table.rows, row =>
            Array.from(row.cells, cell => cell.textContent?.trim() ?? "")
          ));
        }
        let control = controls.get(node);
        if (!control && refreshPanel) {
          control = document.createElement("input");
          control.type = "checkbox";
          control.className = "agenttalk-widget-select";
          control.setAttribute("aria-label", `Select ${title}`);
          node.prepend(control);
          controls.set(node, control);
        }
        return { id, title, context, selectionControl: control };
      });
    },
  };
}
