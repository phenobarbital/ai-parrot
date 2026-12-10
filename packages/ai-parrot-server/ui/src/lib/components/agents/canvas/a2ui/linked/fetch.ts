/** fetchSource — one linked source against QuerySource (FEAT-598, spec M11 skeleton, AC4/AC10/AC17). */
import { postQuery, queryUrl, QuerySourceHttpError } from '$lib/api/querysource';
import { isSafeHostEndpoint } from './types';
import type { HostDataSource, LinkedDataSource, Row } from './types';

/** Raised for every QuerySource 404 — the UI says "unavailable", NEVER "denied" (spec §7 risks). */
export class SourceUnavailable extends Error {
  constructor(public readonly slug: string) {
    super(`source '${slug}' unavailable`);
    this.name = 'SourceUnavailable';
  }
}

export const DEFAULT_MAX_FETCH_ROWS = 5000;

/** Raised when a keyed MultiQuery payload cannot be reduced to ONE frame — TS twin of the RuntimeError raised by
 *  `QuerySlugSource._select_multi_frame` (query_slug.py:238). The lane reports status 'error' and keeps rows. */
export class FrameSelectionError extends Error {
  constructor(public readonly slug: string, message: string) {
    super(message);
    this.name = 'FrameSelectionError';
  }
}

/**
 * Normalise a QuerySource payload to one row array, rule-for-rule with `_select_multi_frame` (S4/S7):
 * `null`/`undefined` → `[]`; a plain array is the single frame, wrapped as `{result: array}` exactly as Python
 * wraps a bare DataFrame; `{}` → `[]`; `src.multi_output` must name a present frame (else FrameSelectionError);
 * otherwise `'result'`, else the sole frame, else FrameSelectionError (ambiguous). A non-array frame → `[]`.
 */
function selectFrame(payload: unknown, src: LinkedDataSource): Row[] {
  if (payload === null || payload === undefined) return [];
  const frames: Record<string, unknown> = Array.isArray(payload)
    ? { result: payload }
    : typeof payload === 'object'
      ? (payload as Record<string, unknown>)
      : {};
  const keys = Object.keys(frames);
  if (keys.length === 0) return [];
  let selected: unknown;
  if (src.multi_output) {
    if (!Object.prototype.hasOwnProperty.call(frames, src.multi_output)) {
      throw new FrameSelectionError(
        src.slug,
        `multi-query slug '${src.slug}' has no output named '${src.multi_output}' (available: ${[...keys].sort().join(', ')})`,
      );
    }
    selected = frames[src.multi_output];
  } else if (Object.prototype.hasOwnProperty.call(frames, 'result')) {
    selected = frames['result'];
  } else if (keys.length === 1) {
    selected = frames[keys[0]];
  } else {
    throw new FrameSelectionError(
      src.slug,
      `multi-query slug '${src.slug}' returned multiple outputs (${[...keys].sort().join(', ')}); specify multi_output`,
    );
  }
  return Array.isArray(selected) ? (selected as Row[]) : [];
}

export async function fetchSource(
  src: LinkedDataSource,
  conditions: Record<string, unknown>,
  opts: { baseUrl: string; headers: HeadersInit; maxFetchRows?: number },
): Promise<Row[]> {
  const cap = opts.maxFetchRows ?? DEFAULT_MAX_FETCH_ROWS;
  // deriveConditions never emits `limit` (conditions.py:17-37 parity); the lane re-applies request.limit as
  // querylimit, bounded by the cap (S8/AC17). Missing, null, and zero select the cap, matching
  // executor._conditions_for.
  const body: Record<string, unknown> = { ...conditions, querylimit: Math.min(src.request.limit || cap, cap) };
  if (body.refresh !== true) delete body.refresh;
  let payload: unknown;
  try {
    payload = await postQuery(
      queryUrl(opts.baseUrl, src.slug, src.tenant ?? null, src.is_multiquery === true),
      body,
      opts.headers,
    );
  } catch (err) {
    if (err instanceof QuerySourceHttpError && err.status === 404) throw new SourceUnavailable(src.slug);
    throw err;
  }
  return selectFrame(payload, src);
}

/**
 * Fetch one python-transformed source through parrot-server (FEAT-636): the server executes the slug and the
 * registered transformer; rows come back final. Only `params` are sent — conditions are rebuilt server-side.
 * A 404 is "unavailable", never "denied" (same rule as fetchSource).
 */
export async function fetchSourceData(
  src: LinkedDataSource,
  key: string,
  params: Record<string, unknown>,
  opts: { surfaceBaseUrl: string; surfaceId: string; shareToken?: string; headers: HeadersInit },
): Promise<Row[]> {
  const share = opts.shareToken ? `?share=${encodeURIComponent(opts.shareToken)}` : '';
  const url = `${opts.surfaceBaseUrl}/api/v1/ui/surfaces/${encodeURIComponent(opts.surfaceId)}/sources/${encodeURIComponent(key)}/data${share}`;
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(opts.headers as Record<string, string>) },
    body: JSON.stringify({ params }),
  });
  if (res.status === 404) throw new SourceUnavailable(src.slug);
  if (!res.ok) {
    let code = '';
    try {
      const body = (await res.json()) as { code?: unknown };
      if (typeof body?.code === 'string') code = body.code;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(`source '${key}' data request failed (${res.status})${code ? `: ${code}` : ''}`);
  }
  const body = (await res.json()) as { rows?: unknown };
  return Array.isArray(body?.rows) ? (body.rows as Row[]) : [];
}

/** Raised before any request when the endpoint or the resolved URL fails the G3 checks (FEAT-972). */
export class HostEndpointRejected extends Error {
  constructor(public readonly endpoint: unknown) {
    super('host endpoint rejected');
    this.name = 'HostEndpointRejected';
  }
}

/**
 * True when `value` is a usable host allow-list (FEAT-1004): a non-empty array whose every entry passes
 * `isSafeHostEndpoint`. Anything else — undefined, a string, `[]`, `['/']`, `['reports']`, `['/a/../b']` — is false,
 * so a host without a usable list is never fetched (fail-closed).
 */
export function isHostAllowList(value: unknown): value is readonly string[] {
  return Array.isArray(value) && value.length > 0 && value.every((entry) => isSafeHostEndpoint(entry));
}

/** True when `endpoint` equals one of `prefixes` or continues it at a segment boundary (`prefix + '/'`). */
function endpointAllowed(endpoint: string, prefixes: readonly string[]): boolean {
  return prefixes.some((prefix) => endpoint === prefix || endpoint.startsWith(`${prefix}/`));
}

/** A HeadersInit as a plain record: a `Headers` instance or a pairs array would otherwise spread as `{}`
 * (the request would silently go out unauthenticated). Plain objects keep their key casing. */
function headerRecord(init: HeadersInit): Record<string, string> {
  if (init instanceof Headers) {
    const out: Record<string, string> = {};
    init.forEach((value, key) => {
      out[key] = value;
    });
    return out;
  }
  if (Array.isArray(init)) return Object.fromEntries(init);
  return init as Record<string, string>;
}

/**
 * Fetch one host-served source (FEAT-972): POST `{params}` to the configured host base URL + `src.endpoint`.
 * The descriptor is untrusted, so — in this order and BEFORE `headers()` is called — the endpoint must pass the
 * allow-list, the host's `allowedPrefixes` must be usable and admit it (FEAT-1004), the URL is built with the
 * URL parser, and its origin and exact pathname must equal base + endpoint.
 * The request never follows a redirect and a response from another origin is not read. 404 is "unavailable".
 * At most `DEFAULT_MAX_FETCH_ROWS` rows are returned (the first ones), with a warning beyond that.
 */
export async function fetchHostSource(
  src: HostDataSource,
  params: Record<string, unknown>,
  opts: { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[]; refresh?: boolean },
): Promise<Row[]> {
  if (!isSafeHostEndpoint(src.endpoint)) throw new HostEndpointRejected(src.endpoint);
  if (!isHostAllowList(opts.allowedPrefixes) || !endpointAllowed(src.endpoint, opts.allowedPrefixes)) {
    throw new HostEndpointRejected(src.endpoint);
  }
  let base: URL;
  let url: URL;
  const expected = (basePath: string) => basePath.replace(/\/$/, '') + src.endpoint;
  try {
    base = new URL(opts.baseUrl);
    url = new URL(expected(base.pathname), base.origin);
  } catch {
    throw new HostEndpointRejected(src.endpoint);
  }
  if (url.origin !== base.origin || url.pathname !== expected(base.pathname)) {
    throw new HostEndpointRejected(src.endpoint);
  }
  const headers = opts.headers();
  const res = await fetch(url, {
    method: 'POST',
    redirect: 'error',
    headers: { 'Content-Type': 'application/json', ...headerRecord(headers) },
    body: JSON.stringify(opts.refresh ? { params, refresh: true } : { params }),
  });
  // Defence in depth (FEAT-972 §2 step 3, kept by FEAT-1004): `redirect: 'error'` already refuses a redirect, but a
  // platform, polyfill or test double that does not honour it must still never have another origin's body read.
  if (res.url && new URL(res.url).origin !== base.origin) throw new HostEndpointRejected(src.endpoint);
  if (res.status === 404) throw new SourceUnavailable(src.name);
  if (res.status === 204) return [];
  if (!res.ok) throw new Error(`host source '${src.name}' request failed (${res.status})`);
  const body = (await res.json()) as { rows?: unknown };
  const rows = Array.isArray(body?.rows) ? (body.rows as Row[]) : [];
  if (rows.length > DEFAULT_MAX_FETCH_ROWS) {
    console.warn(
      `a2ui linked lane: host source '${src.name}' returned ${rows.length} rows; capped at ${DEFAULT_MAX_FETCH_ROWS}`,
    );
    return rows.slice(0, DEFAULT_MAX_FETCH_ROWS);
  }
  return rows;
}
