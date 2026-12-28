/**
 * Infographic requests for the standalone AgentTalk SDK: catalog discovery and HTML
 * generation. Every call goes through the parent's
 * authenticated request, and every failure is a sanitized `AgentTalkError`.
 */
import {
  AgentTalkError,
  abortFailure,
  agentSegment,
  isNonBlankString,
  isRecord,
  untilAborted,
  type AuthenticatedRequest,
} from "./agenttalk-transport";

/** Semantic description of one host dashboard widget. `selectionControl` never leaves the page. */
export interface InfographicWidget {
  id: string;
  title: string;
  dataset?: string;
  metrics?: readonly string[];
  dimensions?: readonly string[];
  context?: string;
  selectionControl?: HTMLInputElement;
}

/** User choices for one generation. A `null` template or theme uses the handler default. */
export interface InfographicConfig {
  title: string;
  template: string | null;
  theme: string | null;
  language: string;
  instructions: string;
}

/** The document rendered by InfographicTalk. */
export interface InfographicArtifact {
  html: string;
  template?: string;
  theme?: string;
}

type CatalogChoice = { name: string; description?: string };
type CatalogResult = { choices: readonly CatalogChoice[]; failed: boolean };
/** Both configured catalogs; each one can fail on its own. */
export type InfographicCatalogs = { templates: CatalogResult; themes: CatalogResult };

const PROMPT =
  "Create an infographic using the selected widget descriptors, filters, title, language and instructions. " +
  "When widget values are supplied, generate exclusively " +
  "from those values without retrieving additional data. Otherwise analyze only the selected metrics.";

function prefixOf(base: URL): string {
  return base.pathname.replace(/\/+$/, "");
}

function apiUrl(base: URL, path: string): URL {
  return new URL(`${base.origin}${prefixOf(base)}${path}`);
}

function mimeType(response: Response): string {
  return (response.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
}

/** Await a body read, settling at once on abort even when the host adapter ignores the signal. */
async function readBody<T>(response: Response, pending: Promise<T>, signal: AbortSignal): Promise<T> {
  try {
    const value = await untilAborted(pending, signal);
    if (signal.aborted) throw abortFailure(signal, "", null);
    return value;
  } catch {
    if (signal.aborted) {
      response.body?.cancel().catch(() => undefined);
      throw abortFailure(signal, "", null);
    }
    throw new AgentTalkError("network");
  }
}

/** Read a successful response that must be a JSON object. */
async function readJsonRecord(response: Response, signal: AbortSignal): Promise<Record<string, unknown>> {
  if (mimeType(response) !== "application/json") {
    response.body?.cancel().catch(() => undefined);
    throw new AgentTalkError("malformed");
  }
  const raw = await readBody(response, response.text(), signal);
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    throw new AgentTalkError("malformed");
  }
  if (!isRecord(value)) throw new AgentTalkError("malformed");
  return value;
}

function parseChoice(entry: unknown): CatalogChoice {
  if (!isRecord(entry) || !isNonBlankString(entry.name)) throw new AgentTalkError("malformed");
  if (entry.description === undefined) return { name: entry.name };
  if (typeof entry.description !== "string") throw new AgentTalkError("malformed");
  return { name: entry.name, description: entry.description };
}

async function loadCatalog(
  request: AuthenticatedRequest,
  kind: "templates" | "themes",
  signal: AbortSignal,
): Promise<CatalogResult> {
  try {
    const url = apiUrl(request.apiBase, `/api/v1/agents/infographic/${kind}?detailed=true`);
    const response = await request.send(url, { method: "GET", headers: { Accept: "application/json" } }, signal);
    const list = (await readJsonRecord(response, signal))[kind];
    if (!Array.isArray(list)) throw new AgentTalkError("malformed");
    return { choices: list.map(parseChoice), failed: false };
  } catch (error) {
    if (signal.aborted) throw abortFailure(signal, "", null);
    if (!(error instanceof AgentTalkError)) throw error;
    return { choices: [], failed: true };
  }
}

/** Read both configured catalogs, preserving an independently usable result for each. */
export async function loadInfographicCatalogs(
  request: AuthenticatedRequest,
  signal: AbortSignal,
): Promise<InfographicCatalogs> {
  const [templates, themes] = await Promise.all([
    loadCatalog(request, "templates", signal),
    loadCatalog(request, "themes", signal),
  ]);
  return { templates, themes };
}

function optionalString(value: unknown): string | undefined {
  if (value === undefined) return undefined;
  if (typeof value !== "string") throw new AgentTalkError("config");
  return value;
}

function optionalStrings(value: unknown): string[] | undefined {
  if (value === undefined) return undefined;
  if (!Array.isArray(value) || !value.every((item) => typeof item === "string")) {
    throw new AgentTalkError("config");
  }
  return [...value];
}

/** Validate one host descriptor and copy only its semantic fields. */
export function describeWidget(widget: unknown): InfographicWidget {
  if (!isRecord(widget) || !isNonBlankString(widget.id) || !isNonBlankString(widget.title)) {
    throw new AgentTalkError("config");
  }
  return {
    id: widget.id,
    title: widget.title,
    dataset: optionalString(widget.dataset),
    metrics: optionalStrings(widget.metrics),
    dimensions: optionalStrings(widget.dimensions),
    context: optionalString(widget.context),
  };
}

function describeWidgets(widgets: readonly InfographicWidget[]): InfographicWidget[] {
  if (!Array.isArray(widgets) || widgets.length === 0) throw new AgentTalkError("config");
  const described = widgets.map(describeWidget);
  if (new Set(described.map((widget) => widget.id)).size !== described.length) throw new AgentTalkError("config");
  return described;
}

function buildQuery(
  widgets: readonly InfographicWidget[],
  context: string,
  config: InfographicConfig,
): string {
  const texts = [context, config.title, config.language, config.instructions];
  if (!texts.every((value) => typeof value === "string")) throw new AgentTalkError("config");
  const serialized = JSON.stringify({
    title: config.title,
    language: config.language,
    instructions: config.instructions,
    filters: context,
    widgets: describeWidgets(widgets),
  });
  return `${PROMPT}\n${serialized}`;
}

/** Request the rendered HTML for the selected KPI descriptors. */
export async function generateStandaloneInfographic(
  request: AuthenticatedRequest,
  agent: string,
  sessionId: string,
  widgets: readonly InfographicWidget[],
  context: string,
  config: InfographicConfig,
  signal: AbortSignal,
): Promise<InfographicArtifact> {
  if (!isNonBlankString(sessionId)) throw new AgentTalkError("config");
  const url = apiUrl(request.apiBase, `/api/v1/agents/infographic/${agentSegment(agent)}?format=html`);
  if ([config.template, config.theme].some(value => value !== null && !isNonBlankString(value))) {
    throw new AgentTalkError("config");
  }
  const template = config.template ?? "basic";
  const body = JSON.stringify({
    query: buildQuery(widgets, context, config),
    template,
    theme: config.theme ?? undefined,
    use_vector_context: false,
    use_conversation_history: false,
    session_id: sessionId,
  });
  const response = await request.send(
    url,
    { method: "POST", headers: { "Content-Type": "application/json", Accept: "text/html" }, body },
    signal,
  );
  if (mimeType(response) !== "text/html") {
    response.body?.cancel().catch(() => undefined);
    throw new AgentTalkError("malformed");
  }
  const html = await readBody(response, response.text(), signal);
  if (!html.trim()) throw new AgentTalkError("malformed");
  return { html, template, theme: config.theme ?? undefined };
}
