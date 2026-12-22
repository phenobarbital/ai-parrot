/**
 * Infographic requests for the standalone AgentTalk SDK: catalog discovery, one-turn
 * generation and canonical HTML download. Every call goes through the parent's
 * authenticated request, and every failure is a sanitized `AgentTalkError`.
 */
import {
  AgentTalkError,
  abortFailure,
  agentSegment,
  categoryForErrorPayload,
  isNonBlankString,
  isRecord,
  randomId,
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

/** User choices for one generation. A `null` template or theme lets the agent choose. */
export interface InfographicConfig {
  title: string;
  template: string | null;
  theme: string | null;
  language: string;
  instructions: string;
}

/** A persisted artifact whose signed preview URL has been verified. */
export interface InfographicArtifact {
  artifactId: string;
  sessionId: string;
  htmlUrl: URL;
  template?: string;
  theme?: string;
}

type CatalogChoice = { name: string; description?: string };
type CatalogResult = { choices: readonly CatalogChoice[]; failed: boolean };
/** Both configured catalogs; each one can fail on its own. */
export type InfographicCatalogs = { templates: CatalogResult; themes: CatalogResult };

const PUBLIC_ROUTE = "/api/v1/artifacts/public/";
const PROMPT =
  "Create an infographic using the provided widget descriptors, active filters, title, requested " +
  "template/theme, language and instructions. When widget values are supplied, generate exclusively " +
  "from those values without retrieving additional data. Otherwise analyze only the selected metrics " +
  "using your authorized datasets. " +
  "Complete the turn with the infographic render tool.";

function prefixOf(base: URL): string {
  return base.pathname.replace(/\/+$/, "");
}

function apiUrl(base: URL, path: string): URL {
  return new URL(`${base.origin}${prefixOf(base)}${path}`);
}

/** Encode one path segment, refusing values the URL parser would treat as navigation. */
function segment(value: string): string {
  if (!isNonBlankString(value) || value === "." || value === "..") throw new AgentTalkError("config");
  return encodeURIComponent(value);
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
  const choice = (value: string | null): string | undefined => {
    if (value === null) return undefined;
    if (!isNonBlankString(value)) throw new AgentTalkError("config");
    return value;
  };
  const texts = [context, config.title, config.language, config.instructions];
  if (!texts.every((value) => typeof value === "string")) throw new AgentTalkError("config");
  const serialized = JSON.stringify({
    title: config.title,
    template: choice(config.template),
    theme: choice(config.theme),
    language: config.language,
    instructions: config.instructions,
    filters: context,
    widgets: describeWidgets(widgets),
  });
  return `${PROMPT}\n${serialized}`;
}

/** The server returned an artifact whose preview link this page must not load. */
export class PreviewUrlError extends AgentTalkError {
  constructor() {
    super("malformed");
    this.message = "The server returned a preview link this page cannot use. Check the configured API base.";
  }
}

/** Accept only the signed public-HTML route of this artifact on the configured API origin. */
function verifyHtmlUrl(raw: unknown, base: URL, artifactId: string, sessionId: string): URL {
  const fail = (): AgentTalkError => new PreviewUrlError();
  if (!isNonBlankString(raw) || raw.includes("#")) throw fail();
  let url: URL;
  try {
    url = new URL(raw, base.origin);
  } catch {
    throw fail();
  }
  if (url.origin !== base.origin || url.username !== "" || url.password !== "") throw fail();
  // A proxied API may or may not include its path prefix in the relative URL it signs.
  const route = [`${prefixOf(base)}${PUBLIC_ROUTE}`, PUBLIC_ROUTE].find((value) => url.pathname.startsWith(value));
  if (route === undefined) throw fail();
  const parts = url.pathname.slice(route.length).split("/");
  if (parts.length !== 2 || !/^\d+\.[A-Za-z0-9_-]+$/.test(parts[0])) throw fail();
  let file: string;
  try {
    file = decodeURIComponent(parts[1]);
  } catch {
    throw fail();
  }
  if (file !== `${artifactId}.html`) throw fail();
  if (url.searchParams.getAll("session_id").some((value) => value !== sessionId)) throw fail();
  // A relative link signed without the proxy prefix must still be fetched through it.
  if (raw.startsWith("/") && route === PUBLIC_ROUTE) url.pathname = `${prefixOf(base)}${url.pathname}`;
  return url;
}

/** Turn a JSON generation envelope into a verified artifact, or fail. */
function parseArtifact(envelope: Record<string, unknown>, base: URL): InfographicArtifact {
  if (envelope.type === "auth_required" || "auth_required" in envelope) {
    throw new AgentTalkError("auth-required", { retrySafe: envelope.retry_safe === true });
  }
  if ("error" in envelope && !("output" in envelope)) {
    throw new AgentTalkError(categoryForErrorPayload(envelope));
  }
  const artifactId = envelope.artifact_id;
  const metadata = envelope.metadata;
  if (envelope.output_mode !== "infographic" || !isNonBlankString(artifactId) || !isRecord(metadata)) {
    throw new AgentTalkError("malformed");
  }
  if (artifactId === "." || artifactId === ".." || /[/\\]/.test(artifactId)) throw new AgentTalkError("malformed");
  if (metadata.artifact_id !== undefined && metadata.artifact_id !== artifactId) {
    throw new AgentTalkError("malformed");
  }
  const sessionId = metadata.session_id;
  if (!isNonBlankString(sessionId) || sessionId === "." || sessionId === "..") {
    throw new AgentTalkError("malformed");
  }
  const artifact: InfographicArtifact = {
    artifactId,
    sessionId,
    htmlUrl: verifyHtmlUrl(metadata.html_url, base, artifactId, sessionId),
  };
  if (isNonBlankString(metadata.template_name)) artifact.template = metadata.template_name;
  if (isNonBlankString(metadata.theme)) artifact.theme = metadata.theme;
  return artifact;
}

/** Generate one persisted artifact for the selected semantic descriptors. Never replays the POST. */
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
  const url = apiUrl(request.apiBase, `/api/v1/agents/chat/${agentSegment(agent)}`);
  // Serialized before the first await, so later host mutations cannot change the request.
  const body = JSON.stringify({
    query: buildQuery(widgets, context, config),
    output_mode: "infographic",
    output_format: "json",
    stream: false,
    use_conversation_history: false,
    session_id: sessionId,
    message_id: randomId(),
  });
  const response = await request.send(
    url,
    { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body },
    signal,
  );
  return parseArtifact(await readJsonRecord(response, signal), request.apiBase);
}

/** Return validated canonical document bytes from the authenticated owner route. */
export async function downloadInfographicHtml(
  request: AuthenticatedRequest,
  agent: string,
  artifact: InfographicArtifact,
  signal: AbortSignal,
): Promise<Blob> {
  const url = apiUrl(
    request.apiBase,
    `/api/v1/threads/${segment(artifact.sessionId)}/artifacts/${segment(artifact.artifactId)}`,
  );
  agentSegment(agent); // validation only: `searchParams` does its own encoding
  // The artifact is filed under the agent id in its signed link, which can differ from the route name.
  url.searchParams.set("agent_id", artifact.htmlUrl.searchParams.get("agent_id") || agent);
  url.searchParams.set("download", "1");
  const response = await request.send(url, { method: "GET", headers: { Accept: "text/html" } }, signal);
  if (mimeType(response) !== "text/html") {
    response.body?.cancel().catch(() => undefined);
    throw new AgentTalkError("malformed");
  }
  const bytes = await readBody(response, response.arrayBuffer(), signal);
  if (bytes.byteLength === 0) throw new AgentTalkError("malformed");
  return new Blob([new Uint8Array(bytes)], { type: "text/html" });
}
