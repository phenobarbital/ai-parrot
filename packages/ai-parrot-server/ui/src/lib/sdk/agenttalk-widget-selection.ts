import type { StandaloneInfographicOptions } from "./agenttalk-infographic-panel";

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
