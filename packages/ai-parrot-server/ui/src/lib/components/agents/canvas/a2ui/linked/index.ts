/**
 * Bundled-renderer executor lane (FEAT-598, spec §3 Module 11; linked dashboards).
 * Plain TS: per-source RefreshScheduler → deriveConditions → fetchSource → applyTransform|loadRef,
 * reporting through `onUpdate`; the Svelte surface owns the reactive state.
 *
 * Dependency order (derived `from`, join.with / union.sources) and per-source `locked` enforcement are TS
 * twins of the Python reference executor's `execution_order` / `_conditions_for`
 * (`parrot.outputs.a2ui.linked.executor`, spec §3 M5) — a source that depends on siblings is resolved
 * AFTER them, lazily: whichever source runs first (mount, interval tick, `setParam`, or `refreshAll`)
 * ensures its own dependencies have a frame before it runs, and every run is registered in `inFlight`, so
 * the dashboard fetches each query-slug source exactly once per pass however many widgets read it.
 *
 * A `derived` source is never fetched: it is computed from its parent's FULL frame with the DSL and
 * recomputed (cascade) whenever the parent produces a new frame. It has no scheduler, no params and no
 * refresh of its own — `refreshSource(<derived>)` refreshes its parent.
 */
import { deriveConditions } from './conditions';
import { applyTransform, TransformError } from './dsl';
import { fetchHostSource, fetchSource, fetchSourceData, isHostAllowList, SourceUnavailable } from './fetch';
import { RefreshScheduler } from './scheduler';
import { loadRef } from './ref';
import { isDerived, isHostEndpoint, isQuerySlug } from './types';
import type { HostDataSource, LinkedDataSource, LinkedSource, LinkedSources, Row } from './types';

export const LINKED_LANE_CONTEXT = Symbol('a2ui-linked-lane');

/**
 * A second, deliberately separate Svelte context (FEAT-598, TASK-3795, spec §7.4): a `FilterBar`
 * filter WITHOUT `parrot_param` never touches the lane above — it re-slices whatever rows are
 * already embedded in the surface's `dataModel`. A surface with no `parrot_data_sources` at all
 * (no lane, `LINKED_LANE_CONTEXT` unset) can still carry a FilterBar over its static snapshot, so
 * this must not be folded into `LinkedLane`. `values.length === 0` means "all" (unconstrained),
 * the same convention as the wire's `value: []`.
 */
export const FILTER_CONTEXT = Symbol('a2ui-local-filter');

export interface FilterController {
  setFilter(column: string, values: string[]): void;
  getFilter(column: string): string[];
}

export type SourceStatus = 'loading' | 'ready' | 'unavailable' | 'error' | 'snapshot';

export interface SourceUpdate {
  key: string;
  rows: Row[] | null; // null ⇒ keep the current rows (failure never blanks the snapshot)
  status: SourceStatus;
  snapshotAt: string | null;
}

/** Where one host serves its sources from (FEAT-972) and which endpoint paths it may be asked for (FEAT-1004).
 *  `allowedPrefixes` is a fail-closed allow-list: a non-empty array whose every entry passes `isSafeHostEndpoint`.
 *  An endpoint is admitted when it equals an entry or starts with `entry + '/'`. A host whose list is missing,
 *  empty or malformed is treated as not configured: its sources stay on their snapshot. Host endpoints must be
 *  read-only and POST-safe — every viewer POSTs to them on open and on each refresh. */
export type HostConfig = { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[] };

export interface LinkedLaneOptions {
  baseUrl: string;
  headers: () => HeadersInit;
  transformsBase: string;
  onUpdate: (update: SourceUpdate) => void;
  /** FEAT-636: where python-transformed sources fetch from. Absent/no surfaceId ⇒ those sources stay snapshot-only. */
  surface?: { baseUrl: string; surfaceId?: string; shareToken?: string; headers: () => HeadersInit };
  /** FEAT-972: where host-served sources fetch from, by host id. Own keys only; a baseUrl that is not
   *  absolute https (or http on localhost) and a host without a usable `allowedPrefixes` (FEAT-1004) are
   *  dropped. A source whose id is not here stays snapshot-only. */
  hosts?: Record<string, HostConfig>;
}

export interface LinkedLane {
  start(): void;
  stop(): void;
  /** Re-fetch `source` with `name` overridden (FilterBar parrot_param). Locked or undeclared (∉ src.params) names, and derived sources, are ignored. */
  setParam(source: string, name: string, value: unknown): Promise<void>;
  /** Manual refresh of every source (policy manual / user button). Derived views are recomputed through the cascade. */
  refreshAll(): Promise<void>;
  /** Current per-source param overrides (a copy), shaped for POST /refresh {params} (service.py:162-171). Never lists derived keys. */
  getParams(): Record<string, Record<string, unknown>>;
  /** Manual refresh of ONE source (per-widget refresh button). Unknown/failed keys are a no-op; a derived key refreshes its parent. */
  refreshSource(key: string): Promise<void>;
}

/** `{name: value}` for every locked name present in `source.conditions` — TS twin of the Python
 * reference executor's `locked_values`/`_conditions_for` (spec §3 M5, S5). */
function lockedValues(source: LinkedDataSource): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const name of source.locked ?? []) {
    if (name in source.conditions) out[name] = source.conditions[name];
  }
  return out;
}

/** The sibling keys a source needs first: `from` (derived) plus `join.with` / `union.sources` — TS twin of `dependencies_of`. */
export function dependenciesOf(source: LinkedSource): string[] {
  const refs: string[] = [];
  if (isDerived(source)) refs.push(source.from);
  const ops = source.transform?.ops;
  if (!ops) return refs;
  for (const op of ops) {
    if (op.op === 'join') refs.push((op as { with: string }).with);
    else if (op.op === 'union') refs.push(...((op as { sources: string[] }).sources));
  }
  return refs;
}

/**
 * Topological order (dependencies first) + the set of sources that can never
 * succeed (a missing sibling, or part of a dependency cycle) — TS twin of the Python reference
 * executor's `execution_order`. Used only to proactively surface a stable 'error' status for a
 * structurally-broken descriptor; `runSource` itself resolves dependencies lazily (see below).
 */
export function executionOrder(
  sources: LinkedSources,
  deps: Record<string, string[]>,
): { order: string[]; failed: Set<string> } {
  const keys = Object.keys(sources);
  const failed = new Set<string>();
  for (const key of keys) {
    if (deps[key].some((ref) => !(ref in sources))) failed.add(key);
  }
  let changed = true;
  while (changed) {
    changed = false;
    for (const key of keys) {
      if (failed.has(key)) continue;
      if (deps[key].some((ref) => failed.has(ref))) {
        failed.add(key);
        changed = true;
      }
    }
  }
  const pending = keys.filter((key) => !failed.has(key));
  const indegree: Record<string, number> = {};
  const dependents: Record<string, string[]> = {};
  for (const key of pending) {
    indegree[key] = deps[key].filter((ref) => !failed.has(ref)).length;
    dependents[key] = [];
  }
  for (const key of pending) {
    for (const ref of deps[key]) {
      if (ref in dependents) dependents[ref].push(key);
    }
  }
  const order: string[] = [];
  let ready = pending.filter((key) => indegree[key] === 0);
  while (ready.length > 0) {
    ready.sort((a, b) => pending.indexOf(a) - pending.indexOf(b)); // stable: earliest-inserted first
    const key = ready.shift() as string;
    order.push(key);
    for (const dependent of dependents[key]) {
      indegree[dependent] -= 1;
      if (indegree[dependent] === 0) ready.push(dependent);
    }
  }
  for (const key of pending) {
    if (!order.includes(key)) failed.add(key); // part of a cycle
  }
  return { order, failed };
}

/** Fixed point: `seed` plus every key that (transitively) depends on a member — the shared closure rule. */
function closeOverDependents(seed: Set<string>, sources: LinkedSources, deps: Record<string, string[]>): Set<string> {
  const closed = new Set(seed);
  let changed = closed.size > 0;
  while (changed) {
    changed = false;
    for (const key of Object.keys(sources)) {
      if (!closed.has(key) && deps[key].some((ref) => closed.has(ref))) {
        closed.add(key);
        changed = true;
      }
    }
  }
  return closed;
}

/** TS twin of `static_source_keys`: every host source plus its transitive dependents (via `dependenciesOf`). */
export function staticSourceKeys(sources: LinkedSources): Set<string> {
  const deps: Record<string, string[]> = {};
  const seed = new Set<string>();
  for (const key of Object.keys(sources)) {
    deps[key] = dependenciesOf(sources[key]);
    if (isHostEndpoint(sources[key])) seed.add(key);
  }
  return closeOverDependents(seed, sources, deps);
}

/** Keep only usable host configs: own keys, an absolute https base URL (http only on localhost), a headers function,
 *  and a usable `allowedPrefixes` (FEAT-1004, warned when missing). A kept host holds a frozen copy of its list. */
function normalizeHosts(hosts: Record<string, HostConfig> | undefined): Map<string, HostConfig> {
  const out = new Map<string, HostConfig>();
  if (!hosts || typeof hosts !== 'object') return out;
  for (const id of Object.keys(hosts)) {
    const cfg = hosts[id];
    if (!cfg || typeof cfg.baseUrl !== 'string' || typeof cfg.headers !== 'function') continue;
    try {
      const url = new URL(cfg.baseUrl);
      const ok = url.protocol === 'https:' || (url.protocol === 'http:' && url.hostname === 'localhost');
      if (!ok) continue;
      if (!isHostAllowList(cfg.allowedPrefixes)) {
        console.warn(`a2ui linked lane: host '${id}' has no usable allowedPrefixes; its sources stay on their snapshot`);
        continue;
      }
      // Field by field: a spread would drop a class instance's getters and prototype methods.
      const allowedPrefixes = Object.freeze([...cfg.allowedPrefixes]);
      out.set(id, { baseUrl: cfg.baseUrl, headers: cfg.headers, allowedPrefixes });
    } catch {
      /* not an absolute URL: dropped */
    }
  }
  return out;
}

/** Overrides to send with a server-side refresh, `{<sourceKey>: {name: value}}` — never the stored placeholders. */
export function currentParams(lane: LinkedLane): Record<string, Record<string, unknown>> {
  return lane.getParams();
}

export function createLinkedLane(sources: LinkedSources, opts: LinkedLaneOptions): LinkedLane {
  const deps: Record<string, string[]> = {};
  for (const key of Object.keys(sources)) deps[key] = dependenciesOf(sources[key]);
  const { order: topological, failed } = executionOrder(sources, deps);
  // FEAT-972: host sources whose host is not configured, and everything depending on them, stay on their snapshot.
  const hostConfigs = normalizeHosts(opts.hosts);
  const hostFor = (src: HostDataSource): HostConfig | undefined =>
    hostConfigs.get(typeof src.host === 'string' ? src.host : 'default');
  const unconfigured = new Set<string>();
  for (const key of Object.keys(sources)) {
    const src = sources[key];
    if (isHostEndpoint(src) && !hostFor(src)) unconfigured.add(key);
  }
  const snapshotOnly = closeOverDependents(unconfigured, sources, deps);

  /**
   * Every derived key that (transitively, through derived keys only) depends on `key` — via `from`, `join.with`
   * or `union.sources` — in topological order. These are recomputed after every run of `key`; a query-slug
   * dependent is re-fetched only by an explicit refresh, exactly like the Python executor's `execute_sources`.
   */
  function derivedDependents(key: string): string[] {
    const affected = new Set<string>();
    let changed = true;
    while (changed) {
      changed = false;
      for (const d of Object.keys(sources)) {
        if (affected.has(d) || failed.has(d) || snapshotOnly.has(d) || !isDerived(sources[d])) continue;
        if (deps[d].some((ref) => ref === key || affected.has(ref))) {
          affected.add(d);
          changed = true;
        }
      }
    }
    return topological.filter((d) => affected.has(d));
  }

  const overrides: Record<string, Record<string, unknown>> = {};
  // Last known snapshot per source: seeded from the descriptor, advanced on every 'ready' update, and reported
  // with every error/unavailable update so the notice says "data as of <snapshot>", not "never".
  const lastSnapshotAt: Record<string, string | null> = {};
  for (const key of Object.keys(sources)) lastSnapshotAt[key] = sources[key].snapshot_at ?? null;
  const frames: Record<string, Row[]> = {};
  const schedulers: Record<string, RefreshScheduler> = {};
  /** The frame phase (fetch/transform → `frames[key]`) of the run in flight per key — NEVER its cascade. */
  const inFlight: Record<string, Promise<void> | undefined> = {};
  /** Keys whose last frame phase failed: a dependent joins/awaits it, but never retries it on its own. */
  const lastFailed = new Set<string>();
  const refreshing: Record<string, Promise<void> | undefined> = {};

  /**
   * Ensure `key` has a frame before a dependent runs — cycle-safe via `resolving`. A frame phase already in
   * flight for `key` (its own mount-time scheduler, typically) is JOINED, never duplicated, and a key that just
   * failed is not retried by each of its dependents: a parent shared by N views is fetched once per pass.
   */
  async function ensureFrame(key: string, resolving: Set<string>): Promise<void> {
    const active = inFlight[key];
    if (active) await active; // a refresh in flight: wait for the fresh frame rather than reading the stale one
    if (frames[key] !== undefined || lastFailed.has(key)) return;
    await framePhase(key, false, resolving);
  }

  /**
   * The joinable part of a run: produce `frames[key]` (always a fresh execution — an explicit refresh or a param
   * change must hit QuerySource again), serialised after any frame phase of the same key still in flight.
   */
  function framePhase(key: string, forceRefresh: boolean, resolving: Set<string>): Promise<boolean> {
    const previous = inFlight[key];
    let outcome = false;
    const started = previous
      ? previous.then(() => execute(key, forceRefresh, resolving))
      : execute(key, forceRefresh, resolving);
    const run: Promise<void> = started
      .then((ready) => {
        outcome = ready;
      })
      .finally(() => {
        if (inFlight[key] === run) delete inFlight[key];
      });
    inFlight[key] = run;
    return run.then(() => outcome);
  }

  /**
   * Run `key` and then its derived dependents (the cascade). The cascade runs OUTSIDE the joinable frame phase, so a
   * dependent that joins `key` while `key`'s cascade waits on that very dependent can never deadlock.
   */
  async function runSource(key: string, forceRefresh: boolean, resolving: Set<string> = new Set()): Promise<void> {
    const ready = await framePhase(key, forceRefresh, resolving);
    const dependents = derivedDependents(key).filter((d) => !resolving.has(d));
    if (!ready) {
      // A source that produced no frame takes its derived views down with it (Python: error propagation).
      for (const d of dependents) opts.onUpdate({ key: d, rows: null, status: 'error', snapshotAt: lastSnapshotAt[d] });
      return;
    }
    // Recompute (overwrite) each view in topological order; a consumer that joins a view mid-cascade waits for the
    // in-flight recompute in `ensureFrame` instead of reading a deleted frame.
    for (const d of dependents) await framePhase(d, false, resolving);
  }

  /** Fetch/transform (query_slug) or compute (derived) `frames[key]`; reports through onUpdate; never throws. */
  async function execute(key: string, forceRefresh: boolean, resolving: Set<string>): Promise<boolean> {
    const src = sources[key];
    if (!src) return false;
    if (resolving.has(key) || failed.has(key)) {
      // A real cycle, or a sibling reference that names nothing: never fetch, never blank the
      // snapshot — just report the error (TS twin of the Python executor's failed-source outcome).
      opts.onUpdate({ key, rows: null, status: 'error', snapshotAt: lastSnapshotAt[key] });
      return false;
    }
    if (snapshotOnly.has(key)) {
      // No host configured (or it depends on such a source): keep the snapshot, no request, no frame, no error.
      opts.onUpdate({ key, rows: null, status: 'snapshot', snapshotAt: lastSnapshotAt[key] ?? null });
      return false;
    }
    resolving.add(key);
    opts.onUpdate({ key, rows: null, status: 'loading', snapshotAt: null });
    try {
      for (const ref of deps[key]) {
        if (ref in sources) await ensureFrame(ref, resolving);
      }
      let rows: Row[];
      if (isQuerySlug(src)) {
        if (src.transform?.python) {
          const surface = opts.surface;
          if (!surface?.surfaceId) {
            // S4: no persisted record ⇒ no server lane. Keep the snapshot; never fall back to direct QuerySource.
            opts.onUpdate({ key, rows: null, status: 'snapshot', snapshotAt: lastSnapshotAt[key] ?? null });
            return true;
          }
          // Rows are final: no applyTransform/loadRef, and `refresh` is not forwarded (no cache flag on the endpoint).
          rows = await fetchSourceData(src, key, { ...(overrides[key] ?? {}) }, {
            surfaceBaseUrl: surface.baseUrl,
            surfaceId: surface.surfaceId,
            shareToken: surface.shareToken,
            headers: surface.headers(),
          });
        } else {
          const placeholders = { ...(src.request.placeholders ?? {}), ...(overrides[key] ?? {}) };
          const request = { ...src.request, placeholders };
          const conditions: Record<string, unknown> = deriveConditions(request, lockedValues(src));
          if (forceRefresh) conditions.refresh = true;
          const rawRows = await fetchSource(src, conditions, { baseUrl: opts.baseUrl, headers: opts.headers() });
          rows = rawRows;
          if (src.transform?.ops) {
            rows = applyTransform(rawRows, src.transform, frames);
          } else if (src.transform?.ref) {
            const transformFn = await loadRef(src.transform.ref, { transformsBase: opts.transformsBase });
            // AC9: an SRI mismatch / unknown ref never executes — the raw fetched snapshot stands.
            rows = transformFn ? transformFn(rawRows) : rawRows;
          }
        }
      } else if (isHostEndpoint(src)) {
        // Host-served (FEAT-972): fetched by the renderer from the configured host, never through QuerySource
        // nor the parrot-server data endpoint. Only overrides accepted by setParam are sent.
        const host = hostFor(src) as HostConfig; // snapshotOnly.has(key) is false ⇒ configured
        const rawRows = await fetchHostSource(src, { ...(overrides[key] ?? {}) }, {
          baseUrl: host.baseUrl,
          headers: host.headers,
          allowedPrefixes: host.allowedPrefixes,
          refresh: forceRefresh || undefined,
        });
        rows = rawRows;
        if (src.transform?.ops) {
          rows = applyTransform(rawRows, src.transform, frames);
        } else if (src.transform?.ref) {
          const transformFn = await loadRef(src.transform.ref, { transformsBase: opts.transformsBase });
          rows = transformFn ? transformFn(rawRows) : rawRows;
        }
      } else {
        // Derived: the parent's FULL frame (never its ≤500-row snapshot) through the DSL; a parent that failed
        // to produce a frame leaves this view on its last snapshot with an 'error' status (Python: data_stage).
        const base = frames[src.from];
        if (base === undefined) throw new TransformError(`parent source '${src.from}' has no frame`, key, 0);
        rows = applyTransform(base, src.transform, frames);
      }
      frames[key] = rows;
      lastFailed.delete(key);
      const stamp = new Date().toISOString();
      lastSnapshotAt[key] = stamp;
      opts.onUpdate({ key, rows, status: 'ready', snapshotAt: stamp });
      return true;
    } catch (err) {
      // A 404 (SourceUnavailable) is the only outcome the UI must word differently ("unavailable",
      // never "denied" — AC10); every other failure (a TransformError from `applyTransform`, a
      // FrameSelectionError from `fetchSource` (missing/ambiguous MultiQuery frame, §9 S7), a
      // network error, …) reports the same generic 'error' status — the snapshot is never blanked
      // either way (rows stays null).
      lastFailed.add(key);
      const status: SourceStatus = err instanceof SourceUnavailable ? 'unavailable' : 'error';
      opts.onUpdate({ key, rows: null, status, snapshotAt: lastSnapshotAt[key] });
      return false;
    } finally {
      resolving.delete(key);
    }
  }

  function refreshSource(key: string): Promise<void> {
    if (!(key in sources) || failed.has(key) || snapshotOnly.has(key)) return Promise.resolve();
    const src = sources[key];
    if (isDerived(src)) return refreshSource(src.from); // a derived view refreshes through its parent
    if (refreshing[key]) return refreshing[key];

    refreshing[key] = (async () => {
      lastFailed.delete(key);
      await runSource(key, true); // the cascade recomputes this key's derived views
      // Then every query-slug source that (transitively, through any kind) depends on `key`, dependencies first;
      // each of those runs cascades its own derived views again.
      const affected = new Set<string>([key]);
      let changed = true;
      while (changed) {
        changed = false;
        for (const k of topological) {
          if (!affected.has(k) && deps[k].some((ref) => affected.has(ref))) {
            affected.add(k);
            changed = true;
          }
        }
      }
      for (const dependent of topological) {
        if (
          dependent !== key &&
          affected.has(dependent) &&
          !isDerived(sources[dependent]) &&
          !snapshotOnly.has(dependent)
        ) {
          lastFailed.delete(dependent);
          await runSource(dependent, true);
        }
      }
    })().finally(() => {
      delete refreshing[key];
    });
    return refreshing[key];
  }

  return {
    start() {
      // Dependencies first: a parent's frame phase is registered before any dependent's scheduler can ask for it,
      // so a dependent declared before its parent still joins that one fetch instead of issuing its own.
      for (const key of [...topological, ...Object.keys(sources).filter((k) => failed.has(k))]) {
        if (failed.has(key)) {
          opts.onUpdate({ key, rows: null, status: 'error', snapshotAt: lastSnapshotAt[key] });
          continue;
        }
        const src = sources[key];
        if (snapshotOnly.has(key)) {
          opts.onUpdate({ key, rows: null, status: 'snapshot', snapshotAt: lastSnapshotAt[key] ?? null });
          continue;
        }
        if (isDerived(src)) continue; // derived: computed by the parent's cascade, never scheduled
        const scheduler = new RefreshScheduler(src.refresh ?? {}, () => runSource(key, false));
        schedulers[key] = scheduler;
        scheduler.start();
      }
    },
    stop() {
      for (const scheduler of Object.values(schedulers)) scheduler.stop();
    },
    async setParam(source, name, value) {
      const src = sources[source];
      if (!src || failed.has(source)) return;
      if (snapshotOnly.has(source)) {
        console.warn(`a2ui linked lane: ignoring param '${name}' for snapshot-only source '${source}'`);
        return;
      }
      if (isDerived(src)) {
        // Same rule as service.refresh / executor: a derived view takes no params.
        console.warn(`a2ui linked lane: ignoring param '${name}' for derived source '${source}'`);
        return;
      }
      if ((src.locked ?? []).includes(name) || !Object.prototype.hasOwnProperty.call(src.params ?? {}, name)) {
        // Same rule as executor._conditions_for (executor.py:153-177): locked or undeclared → ignored, no fetch.
        console.warn(`a2ui linked lane: ignoring param '${name}' for source '${source}' (locked or undeclared)`);
        return;
      }
      if (isHostEndpoint(src) && src.params?.[name]?.editable === false) {
        console.warn(`a2ui linked lane: ignoring param '${name}' for host source '${source}' (not editable)`);
        return;
      }
      overrides[source] = { ...(overrides[source] ?? {}), [name]: value };
      lastFailed.delete(source);
      delete frames[source]; // force a re-fetch even if a sibling already cached this frame
      await runSource(source, false);
    },
    async refreshAll() {
      // Sequential, in dependency order — a single deterministic pass, same shape as the Python
      // reference executor's `execute_sources` loop (dependencies first). Derived views are recomputed by
      // their parents' cascades, so they are skipped here.
      // Every query-slug source is fetched exactly once (dependencies first, no cascade yet), then every derived
      // view is recomputed once in topological order — one fetch per source per pass.
      for (const key of topological) {
        if (isDerived(sources[key]) || failed.has(key) || snapshotOnly.has(key)) continue;
        lastFailed.delete(key);
        await framePhase(key, true, new Set());
      }
      for (const key of topological) {
        if (!isDerived(sources[key]) || failed.has(key) || snapshotOnly.has(key)) continue;
        const parent = (sources[key] as { from: string }).from;
        if (frames[parent] === undefined) {
          opts.onUpdate({ key, rows: null, status: 'error', snapshotAt: lastSnapshotAt[key] });
          continue;
        }
        await framePhase(key, false, new Set());
      }
    },
    getParams() {
      // A deep copy: callers (the /refresh body) must never be able to mutate lane state. Values are
      // JSON-serialisable FilterBar selections (string | string[] | null), so structuredClone is safe.
      return structuredClone(overrides);
    },
    refreshSource,
  };
}
