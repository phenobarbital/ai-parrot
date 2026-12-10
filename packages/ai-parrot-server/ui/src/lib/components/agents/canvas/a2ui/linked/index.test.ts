// FEAT-610 (TASK-3844): LinkedLane per-source refresh behaviour.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HostEndpointRejected, SourceUnavailable } from './fetch';
import type { CreateSurface } from '../a2ui-types';
import { createLinkedLane, staticSourceKeys } from './index';
import { getDataSources } from './types';
import type { HostDataSource, LinkedDataSource, LinkedSources, Row } from './types';

const { fetchSourceMock, fetchSourceDataMock, fetchHostSourceMock } = vi.hoisted(() => ({
  fetchSourceMock: vi.fn(),
  fetchSourceDataMock: vi.fn(),
  fetchHostSourceMock: vi.fn(),
}));

vi.mock('./fetch', async importOriginal => {
  const actual = await importOriginal<typeof import('./fetch')>();
  return {
    ...actual,
    fetchSource: fetchSourceMock,
    fetchSourceData: fetchSourceDataMock,
    fetchHostSource: fetchHostSourceMock,
  };
});

afterEach(() => vi.resetAllMocks());

function source(slug: string, overrides: Partial<LinkedDataSource> = {}): LinkedDataSource {
  return {
    conditions: {},
    request: {},
    slug,
    tenant: null,
    ...overrides,
  } as LinkedDataSource;
}

function lane(sources: LinkedSources) {
  return createLinkedLane(sources, {
    baseUrl: '',
    headers: () => ({}),
    transformsBase: '',
    onUpdate: vi.fn(),
  });
}

describe('LinkedLane.refreshSource', () => {
  it('re-fetches only that key with refresh=true', async () => {
    fetchSourceMock.mockResolvedValue([] satisfies Row[]);
    const linkedLane = lane({ alpha: source('alpha'), beta: source('beta') } as LinkedSources);

    await linkedLane.refreshSource('alpha');

    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchSourceMock.mock.calls[0][0].slug).toBe('alpha');
    expect(fetchSourceMock.mock.calls[0][1]).toEqual({ refresh: true });
  });

  it('is a no-op for an unknown key', async () => {
    fetchSourceMock.mockResolvedValue([] satisfies Row[]);
    const linkedLane = lane({ alpha: source('alpha') } as LinkedSources);

    await linkedLane.refreshSource('unknown');

    expect(fetchSourceMock).not.toHaveBeenCalled();
  });

  it('re-runs transform dependents after the key', async () => {
    fetchSourceMock.mockResolvedValue([] satisfies Row[]);
    const linkedLane = lane({
      base: source('base'),
      derived: source('derived', { transform: { ops: [{ op: 'union', sources: ['base'] }] } }),
    } as LinkedSources);

    await linkedLane.refreshSource('base');

    expect(fetchSourceMock.mock.calls.map(([src]) => src.slug)).toEqual(['base', 'derived']);
    expect(fetchSourceMock.mock.calls.map(([, conditions]) => conditions)).toEqual([
      { refresh: true },
      { refresh: true },
    ]);
  });

  it('dedups concurrent calls for the same key', async () => {
    let resolveFetch: (rows: Row[]) => void;
    fetchSourceMock.mockImplementation(
      () =>
        new Promise<Row[]>(resolve => {
          resolveFetch = resolve;
        }),
    );
    const linkedLane = lane({ alpha: source('alpha') } as LinkedSources);

    const first = linkedLane.refreshSource('alpha');
    const second = linkedLane.refreshSource('alpha');
    expect(first).toBe(second);
    expect(fetchSourceMock).toHaveBeenCalledTimes(1);

    resolveFetch!([]);
    await Promise.all([first, second]);
  });

  it('refreshAll still fetches every source in order', async () => {
    fetchSourceMock.mockResolvedValue([] satisfies Row[]);
    const linkedLane = lane({ beta: source('beta'), alpha: source('alpha') } as LinkedSources);

    await linkedLane.refreshAll();

    expect(fetchSourceMock.mock.calls.map(([src]) => src.slug)).toEqual(['beta', 'alpha']);
    expect(fetchSourceMock.mock.calls.map(([, conditions]) => conditions)).toEqual([
      { refresh: true },
      { refresh: true },
    ]);
  });
});

// Linked dashboards: dashboard-owned sources shared by widgets + `kind: "derived"` views.
const ROWS: Row[] = [
  { program: 'epson', visits: 10 },
  { program: 'pokemon', visits: 20 },
  { program: 'epson', visits: 30 },
];

function derived(from: string, ops: unknown[] = [{ op: 'group_by', by: ['program'], aggregate: { visits: 'sum' } }]) {
  return { kind: 'derived', from, transform: { ops }, target: `/${from}_view/rows` } as unknown as LinkedDataSource;
}

function dashboard() {
  const updates: Array<{ key: string; status: string; rows: Row[] | null }> = [];
  const sources = {
    by_program: derived('rows'),
    rows: source('rows', { kind: 'query_slug', refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
    top: derived('by_program', [{ op: 'limit', n: 1 }]),
  } as unknown as LinkedSources;
  const linkedLane = createLinkedLane(sources, {
    baseUrl: '',
    headers: () => ({}),
    transformsBase: '',
    onUpdate: (u) => updates.push({ key: u.key, status: u.status, rows: u.rows }),
  });
  return { linkedLane, updates };
}

const ready = (updates: Array<{ key: string; status: string; rows: Row[] | null }>) =>
  updates.filter((u) => u.status === 'ready');

describe('LinkedLane derived sources', () => {
  it('fetches the parent ONCE on mount and computes every derived view from its full frame', async () => {
    fetchSourceMock.mockResolvedValue(ROWS);
    const { linkedLane, updates } = dashboard();

    linkedLane.start();
    await vi.waitFor(() => expect(ready(updates).map((u) => u.key)).toEqual(['rows', 'by_program', 'top']));

    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(ready(updates)[1].rows).toEqual([
      { program: 'epson', visits: 40 },
      { program: 'pokemon', visits: 20 },
    ]);
    expect(ready(updates)[2].rows).toEqual([{ program: 'epson', visits: 40 }]);
    linkedLane.stop();
  });

  it('refreshSource(parent) re-fetches once and recomputes the derived chain; refreshSource(derived) refreshes the parent', async () => {
    fetchSourceMock.mockResolvedValue(ROWS);
    const { linkedLane, updates } = dashboard();

    await linkedLane.refreshSource('rows');
    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchSourceMock.mock.calls[0][1]).toEqual({ refresh: true });
    expect(ready(updates).map((u) => u.key)).toEqual(['rows', 'by_program', 'top']);

    updates.length = 0;
    await linkedLane.refreshSource('top');
    expect(fetchSourceMock).toHaveBeenCalledTimes(2);
    expect(ready(updates).map((u) => u.key)).toEqual(['rows', 'by_program', 'top']);
  });

  it('refreshAll fetches only query-slug sources; derived views follow through the cascade', async () => {
    fetchSourceMock.mockResolvedValue(ROWS);
    const { linkedLane, updates } = dashboard();

    await linkedLane.refreshAll();

    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(ready(updates).map((u) => u.key)).toEqual(['rows', 'by_program', 'top']);
  });

  it('setParam on a derived key is a no-op and getParams never lists derived keys', async () => {
    fetchSourceMock.mockResolvedValue(ROWS);
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    const { linkedLane } = dashboard();

    await linkedLane.setParam('by_program', 'firstdate', '2026-01-01');

    expect(fetchSourceMock).not.toHaveBeenCalled();
    expect(linkedLane.getParams()).toEqual({});
  });

  it('a parent failure leaves every derived view on its snapshot with status error', async () => {
    fetchSourceMock.mockRejectedValue(new Error('network'));
    const { linkedLane, updates } = dashboard();

    await linkedLane.refreshSource('rows');

    const errors = updates.filter((u) => u.status === 'error');
    expect(errors.map((u) => u.key).sort()).toEqual(['by_program', 'rows', 'top']);
    expect(errors.every((u) => u.rows === null)).toBe(true);
    expect(ready(updates)).toEqual([]);
  });

  it('a derived transform error is isolated: the parent stays ready', async () => {
    fetchSourceMock.mockResolvedValue(ROWS);
    const sources = {
      rows: source('rows'),
      bad: derived('rows', [{ op: 'select', columns: ['missing'] }]),
    } as unknown as LinkedSources;
    const updates: Array<{ key: string; status: string }> = [];
    const linkedLane = createLinkedLane(sources, {
      baseUrl: '',
      headers: () => ({}),
      transformsBase: '',
      onUpdate: (u) => updates.push({ key: u.key, status: u.status }),
    });

    await linkedLane.refreshSource('rows');

    expect(updates.filter((u) => u.status === 'ready').map((u) => u.key)).toEqual(['rows']);
    expect(updates.filter((u) => u.status === 'error').map((u) => u.key)).toEqual(['bad']);
  });

  it('a descriptor without `kind` is still a query-slug source', async () => {
    fetchSourceMock.mockResolvedValue(ROWS);
    const linkedLane = lane({ legacy: source('legacy') } as LinkedSources);

    await linkedLane.refreshSource('legacy');

    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
  });
});

// Adversarial topologies: a dependent that joins a parent whose cascade waits on that dependent, derived views
// that join siblings, dependents declared before their parents, failing parents shared by several dependents.
function joinOps(withKey: string) {
  return { ops: [{ op: 'join', with: withKey, how: 'left', on: [{ left: 'k', right: 'k' }] }] };
}

function recorder() {
  const updates: Array<{ key: string; status: string; rows: Row[] | null }> = [];
  const opts = {
    baseUrl: '',
    headers: () => ({}),
    transformsBase: '',
    onUpdate: (u: { key: string; status: string; rows: Row[] | null }) => updates.push({ key: u.key, status: u.status, rows: u.rows }),
  };
  const readyKeys = () => updates.filter((u) => u.status === 'ready').map((u) => u.key);
  const latest = (key: string) => updates.filter((u) => u.status === 'ready' && u.key === key).at(-1)?.rows;
  return { updates, opts, readyKeys, latest };
}

const withTimeout = <T,>(p: Promise<T>, ms = 500) =>
  Promise.race([p, new Promise<never>((_, reject) => setTimeout(() => reject(new Error(`timed out after ${ms}ms`)), ms))]);

describe('LinkedLane dependency graphs', () => {
  it('never deadlocks when a query-slug source joins a derived view of a source whose cascade waits on it', async () => {
    // P (query) → D (derived from P); J (query) joins D. Mount: P and J are scheduled, D is computed by P's cascade.
    fetchSourceMock.mockImplementation(async (src: LinkedDataSource) => [{ k: 1, v: src.slug }]);
    const { opts, readyKeys, latest } = recorder();
    const sources = {
      P: source('P', { refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
      J: source('J', { refresh: { policy: 'on_mount' }, transform: joinOps('D') } as Partial<LinkedDataSource>),
      D: derived('P', [{ op: 'rename', mapping: { v: 'pv' } }]),
    } as unknown as LinkedSources;
    const linkedLane = createLinkedLane(sources, opts);

    linkedLane.start();
    await withTimeout(vi.waitFor(() => expect([...new Set(readyKeys())].sort()).toEqual(['D', 'J', 'P'])));

    expect(fetchSourceMock).toHaveBeenCalledTimes(2); // P once, J once
    expect(latest('J')).toEqual([{ k: 1, v: 'J', pv: 'P' }]);
    linkedLane.stop();
  });

  it('never deadlocks when a derived view joins a query-slug sibling that itself joins the parent', async () => {
    // P, Q (joins P), D (derived from P, joins Q)
    fetchSourceMock.mockImplementation(async (src: LinkedDataSource) => [{ k: 1, v: src.slug }]);
    const { opts, readyKeys } = recorder();
    const sources = {
      P: source('P', { refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
      Q: source('Q', { refresh: { policy: 'on_mount' }, transform: joinOps('P') } as Partial<LinkedDataSource>),
      D: derived('P', [{ op: 'join', with: 'Q', how: 'left', on: [{ left: 'k', right: 'k' }] }]),
    } as unknown as LinkedSources;
    const linkedLane = createLinkedLane(sources, opts);

    linkedLane.start();
    await withTimeout(vi.waitFor(() => expect([...new Set(readyKeys())].sort()).toEqual(['D', 'P', 'Q'])));

    expect(fetchSourceMock).toHaveBeenCalledTimes(2);
    linkedLane.stop();
  });

  it('recomputes a derived view when a sibling it joins changes, and never serves a stale joined frame', async () => {
    let qVersion = 0;
    fetchSourceMock.mockImplementation(async (src: LinkedDataSource) =>
      src.slug === 'Q' ? [{ k: 1, qv: ++qVersion }] : [{ k: 1, v: 'P' }],
    );
    const { opts, latest } = recorder();
    const sources = {
      P: source('P'),
      Q: source('Q'),
      D: derived('P', [{ op: 'join', with: 'Q', how: 'left', on: [{ left: 'k', right: 'k' }] }]),
    } as unknown as LinkedSources;
    const linkedLane = createLinkedLane(sources, opts);

    await linkedLane.refreshAll();
    expect(latest('D')).toEqual([{ k: 1, v: 'P', qv: 1 }]);
    await linkedLane.refreshSource('Q');
    expect(latest('D')).toEqual([{ k: 1, v: 'P', qv: 2 }]);
    await linkedLane.refreshAll();
    expect(latest('D')).toEqual([{ k: 1, v: 'P', qv: 3 }]);
    expect(fetchSourceMock).toHaveBeenCalledTimes(5); // P×2 (refreshAll×2) + Q×3
  });

  it('a derived view declared before the derived sibling it joins sees the fresh sibling after a parent refresh', async () => {
    let pVersion = 0;
    fetchSourceMock.mockImplementation(async () => [{ k: 1, pv: ++pVersion }]);
    const { opts, latest } = recorder();
    const sources = {
      P: source('P'),
      D: derived('P', [{ op: 'join', with: 'Q', how: 'left', on: [{ left: 'k', right: 'k' }] }]),
      Q: derived('P', [{ op: 'rename', mapping: { pv: 'qv' } }]),
    } as unknown as LinkedSources;
    const linkedLane = createLinkedLane(sources, opts);

    await linkedLane.refreshSource('P');
    expect(latest('D')).toEqual([{ k: 1, pv: 1, qv: 1 }]);
    await linkedLane.refreshSource('P');
    expect(latest('D')).toEqual([{ k: 1, pv: 2, qv: 2 }]);
    expect(fetchSourceMock).toHaveBeenCalledTimes(2);
  });

  it('fetches a parent once on mount even when its dependent is declared first', async () => {
    fetchSourceMock.mockImplementation(async (src: LinkedDataSource) => [{ k: 1, v: src.slug }]);
    const { opts, readyKeys } = recorder();
    const sources = {
      J: source('J', { refresh: { policy: 'on_mount' }, transform: joinOps('P') } as Partial<LinkedDataSource>),
      P: source('P', { refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
    } as unknown as LinkedSources;
    const linkedLane = createLinkedLane(sources, opts);

    linkedLane.start();
    await withTimeout(vi.waitFor(() => expect([...new Set(readyKeys())].sort()).toEqual(['J', 'P'])));

    expect(fetchSourceMock.mock.calls.map(([src]) => src.slug)).toEqual(['P', 'J']);
    linkedLane.stop();
  });

  it('a failing parent is fetched once per pass however many dependents join it', async () => {
    fetchSourceMock.mockImplementation(async (src: LinkedDataSource) => {
      if (src.slug === 'P') throw new Error('boom');
      return [{ k: 1 }];
    });
    const { opts, updates } = recorder();
    const sources = {
      P: source('P', { refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
      A: source('A', { refresh: { policy: 'on_mount' }, transform: joinOps('P') } as Partial<LinkedDataSource>),
      B: source('B', { refresh: { policy: 'on_mount' }, transform: joinOps('P') } as Partial<LinkedDataSource>),
      D: derived('P'),
    } as unknown as LinkedSources;
    const linkedLane = createLinkedLane(sources, opts);

    linkedLane.start();
    await withTimeout(
      vi.waitFor(() => expect(updates.filter((u) => u.status === 'error').map((u) => u.key).sort()).toEqual(['A', 'B', 'D', 'P'])),
    );

    expect(fetchSourceMock.mock.calls.filter(([src]) => src.slug === 'P')).toHaveLength(1);
    linkedLane.stop();
  });
});

describe('python-transformed sources (FEAT-636)', () => {
  const PY = { python: { name: 'x' } } as unknown as LinkedDataSource['transform'];

  it('persisted surface: fetches through the endpoint, never QuerySource, rows untouched', async () => {
    const endpointRows = [{ a: 1 }, { a: 2 }];
    fetchSourceDataMock.mockResolvedValue(endpointRows);
    const { opts, updates } = recorder();
    const linkedLane = createLinkedLane(
      { py: source('py', { refresh: { policy: 'on_mount' }, transform: PY } as Partial<LinkedDataSource>) } as unknown as LinkedSources,
      { ...opts, surface: { baseUrl: 'http://h', surfaceId: 's1', shareToken: 'tok', headers: () => ({ A: 'b' }) } },
    );
    linkedLane.start();
    await withTimeout(vi.waitFor(() => expect(updates.some((u) => u.status === 'ready')).toBe(true)));
    expect(fetchSourceMock).not.toHaveBeenCalled();
    expect(fetchSourceDataMock).toHaveBeenCalledTimes(1);
    const [, key, , o] = fetchSourceDataMock.mock.calls[0];
    expect(key).toBe('py');
    expect(o).toMatchObject({ surfaceBaseUrl: 'http://h', surfaceId: 's1', shareToken: 'tok' });
    expect(updates.find((u) => u.status === 'ready')?.rows).toEqual(endpointRows);
    linkedLane.stop();
  });

  it('non-persisted surface: no fetch at all, reports snapshot', async () => {
    const { opts, updates } = recorder();
    const linkedLane = createLinkedLane(
      { py: source('py', { refresh: { policy: 'on_mount' }, transform: PY } as Partial<LinkedDataSource>) } as unknown as LinkedSources,
      opts,
    );
    linkedLane.start();
    await withTimeout(vi.waitFor(() => expect(updates.some((u) => u.status === 'snapshot')).toBe(true)));
    expect(fetchSourceMock).not.toHaveBeenCalled();
    expect(fetchSourceDataMock).not.toHaveBeenCalled();
    linkedLane.stop();
  });

  it('an ops source in the same lane still uses fetchSource + applyTransform', async () => {
    fetchSourceMock.mockResolvedValue([{ k: 1 }, { k: 1 }]);
    const { opts, updates } = recorder();
    const linkedLane = createLinkedLane(
      {
        ops: source('ops', {
          refresh: { policy: 'on_mount' },
          transform: { ops: [{ op: 'group_by', by: ['k'], aggregate: { k: 'count' } }] },
        } as Partial<LinkedDataSource>),
      } as unknown as LinkedSources,
      opts,
    );
    linkedLane.start();
    await withTimeout(vi.waitFor(() => expect(updates.some((u) => u.status === 'ready')).toBe(true)));
    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchSourceDataMock).not.toHaveBeenCalled();
    linkedLane.stop();
  });
});

describe('host sources (FEAT-972)', () => {
  type Upd = { key: string; status: string; rows: Row[] | null };
  const HOSTS = { default: { baseUrl: 'https://host.example/api', headers: () => ({ Authorization: 'Bearer t' }), allowedPrefixes: ['/reports'] } };

  function host(overrides: Partial<HostDataSource> = {}): HostDataSource {
    return {
      kind: 'host_endpoint',
      name: 'entity:b',
      endpoint: '/reports/1/b',
      target: '/b/rows',
      refresh: { policy: 'on_mount' },
      ...overrides,
    } as HostDataSource;
  }
  const view = (from: string, extra: Record<string, unknown> = {}) =>
    ({ kind: 'derived', from, transform: { ops: [{ op: 'limit', n: 5 }] }, target: `/${from}_v/rows`, ...extra }) as never;

  function make(sources: Record<string, unknown>, hosts: Record<string, never> | null = HOSTS as never) {
    const updates: Upd[] = [];
    const linkedLane = createLinkedLane(sources as LinkedSources, {
      baseUrl: '',
      headers: () => ({}),
      transformsBase: '',
      hosts: hosts ?? undefined,
      onUpdate: (u) => updates.push({ key: u.key, status: u.status, rows: u.rows }),
    });
    return { linkedLane, updates };
  }
  const statuses = (updates: Upd[], key: string) => updates.filter((u) => u.key === key).map((u) => u.status);
  const settle = () => new Promise((r) => setTimeout(r, 20));

  it('host source without its host configured stays on snapshot', async () => {
    for (const [id, hosts] of [
      [undefined, null],
      ['constructor', {}],
      ['__proto__', {}],
      ['missing', HOSTS],
      ['default', { default: { baseUrl: 'http://not-local.example/api', headers: () => ({}), allowedPrefixes: ['/reports'] } }],
      ['default', { default: { baseUrl: '/relative', headers: () => ({}), allowedPrefixes: ['/reports'] } }],
    ] as Array<[string | undefined, never]>) {
      const { linkedLane, updates } = make({ b: host({ host: id } as Partial<HostDataSource>) }, hosts);
      linkedLane.start();
      await settle();
      expect(statuses(updates, 'b')).toEqual(['snapshot']);
      expect(fetchHostSourceMock).not.toHaveBeenCalled();
      linkedLane.stop();
    }
    // http on localhost is accepted
    fetchHostSourceMock.mockResolvedValue([]);
    const { linkedLane } = make({ b: host() }, { default: { baseUrl: 'http://localhost:8080', headers: () => ({}), allowedPrefixes: ['/reports'] } } as never);
    linkedLane.start();
    await vi.waitFor(() => expect(fetchHostSourceMock).toHaveBeenCalledTimes(1));
  });

  it('snapshot-only subgraph', async () => {
    const { linkedLane, updates } = make(
      {
        b: host({ host: 'nope' } as Partial<HostDataSource>),
        c: view('b'),
        d: view('c'),
        e: source('e', { transform: { ops: [{ op: 'union', sources: ['b'] }] } } as Partial<LinkedDataSource>),
      },
      HOSTS as never,
    );
    expect([...staticSourceKeys({ b: host(), c: view('b'), d: view('c'), e: source('e', { transform: { ops: [{ op: 'union', sources: ['b'] }] } } as Partial<LinkedDataSource>), a: source('a') } as never)].sort()).toEqual(['b', 'c', 'd', 'e']);
    linkedLane.start();
    await settle();
    for (const key of ['b', 'c', 'd', 'e']) expect(statuses(updates, key)).toEqual(['snapshot']);
    await linkedLane.refreshSource('b');
    await linkedLane.refreshSource('d');
    await linkedLane.setParam('b', 'region', 'US');
    await linkedLane.refreshAll();
    expect(updates.every((u) => u.status === 'snapshot')).toBe(true);
    expect(fetchHostSourceMock).not.toHaveBeenCalled();
    expect(fetchSourceMock).not.toHaveBeenCalled();
    expect(fetchSourceDataMock).not.toHaveBeenCalled();
  });

  it('snapshot-only cascade from an executable parent', async () => {
    const sources = {
      a: source('a', { refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
      b: host({ host: 'nope' } as Partial<HostDataSource>),
      d: view('a', { transform: { ops: [{ op: 'union', sources: ['b'] }] } }),
    };
    fetchSourceMock.mockResolvedValue([{ k: 1 }]);
    const ok = make(sources);
    ok.linkedLane.start();
    await vi.waitFor(() => expect(statuses(ok.updates, 'a')).toContain('ready'));
    await ok.linkedLane.refreshAll();
    await ok.linkedLane.refreshSource('a');
    expect(statuses(ok.updates, 'd')).toEqual(['snapshot']); // never recomputed, never errored
    ok.linkedLane.stop();

    fetchSourceMock.mockRejectedValue(new Error('boom'));
    const bad = make(sources);
    bad.linkedLane.start();
    await vi.waitFor(() => expect(statuses(bad.updates, 'a')).toContain('error'));
    expect(statuses(bad.updates, 'd')).toEqual(['snapshot']);
    expect(statuses(bad.updates, 'b')).toEqual(['snapshot']);
    bad.linkedLane.stop();
  });

  it('host id selects the base URL', async () => {
    fetchHostSourceMock.mockResolvedValue([]);
    const hosts = {
      default: { baseUrl: 'https://default.example', headers: () => ({}), allowedPrefixes: ['/reports'] },
      reportbuilder: { baseUrl: 'https://rb.example/api', headers: () => ({}), allowedPrefixes: ['/reports'] },
    };
    const { linkedLane } = make(
      { x: host({ host: 'reportbuilder' } as Partial<HostDataSource>), y: host({ target: '/y/rows' }) },
      hosts as never,
    );
    linkedLane.start();
    await vi.waitFor(() => expect(fetchHostSourceMock).toHaveBeenCalledTimes(2));
    const byEndpoint = fetchHostSourceMock.mock.calls.map(([src, , o]) => [src.host ?? 'default', o.baseUrl]);
    expect(byEndpoint).toEqual(expect.arrayContaining([['reportbuilder', 'https://rb.example/api'], ['default', 'https://default.example']]));
    linkedLane.stop();
  });

  it('host without a usable allow-list stays snapshot-only and is warned', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    for (const allowedPrefixes of [undefined, '/reports', [], ['/'], ['reports']]) {
      warn.mockClear();
      const { linkedLane, updates } = make(
        { b: host() },
        { default: { baseUrl: 'https://host.example/api', headers: () => ({}), allowedPrefixes } } as never,
      );
      linkedLane.start();
      await settle();
      expect(statuses(updates, 'b')).toEqual(['snapshot']);
      expect(fetchHostSourceMock).not.toHaveBeenCalled();
      expect(warn).toHaveBeenCalledTimes(1);
      expect(warn.mock.calls[0][0]).toContain("host 'default'");
      linkedLane.stop();
    }
    warn.mockRestore();
  });

  it('endpoint outside the host allow-list reports error and keeps rows', async () => {
    const actual = await vi.importActual<typeof import('./fetch')>('./fetch');
    fetchHostSourceMock.mockImplementation(actual.fetchHostSource);
    const net = vi.spyOn(globalThis, 'fetch');
    const { linkedLane, updates } = make({ b: host({ endpoint: '/orders/1/cancel' } as Partial<HostDataSource>) });
    linkedLane.start();
    await vi.waitFor(() => expect(statuses(updates, 'b')).toContain('error'));
    expect(updates.filter((u) => u.key === 'b').every((u) => u.rows === null)).toBe(true);
    expect(net).not.toHaveBeenCalled();
    linkedLane.stop();
  });

  it('a host config that is a class instance keeps its getter and prototype method', async () => {
    class Host {
      readonly allowedPrefixes = ['/reports'];
      get baseUrl() {
        return 'https://host.example/api';
      }
      headers() {
        return { Authorization: 'Bearer c' };
      }
    }
    fetchHostSourceMock.mockResolvedValue([]);
    const { linkedLane } = make({ b: host() }, { default: new Host() } as never);
    linkedLane.start();
    await vi.waitFor(() => expect(fetchHostSourceMock).toHaveBeenCalledTimes(1));
    const opts = fetchHostSourceMock.mock.calls[0][2];
    expect(opts.baseUrl).toBe('https://host.example/api');
    expect(opts.headers()).toEqual({ Authorization: 'Bearer c' });
    linkedLane.stop();
  });

  it('the lane forwards a copy of the allow-list', async () => {
    const list = ['/reports'];
    fetchHostSourceMock.mockResolvedValue([]);
    const { linkedLane } = make(
      { b: host() },
      { default: { baseUrl: 'https://host.example/api', headers: () => ({}), allowedPrefixes: list } } as never,
    );
    linkedLane.start();
    await vi.waitFor(() => expect(fetchHostSourceMock).toHaveBeenCalledTimes(1));
    const opts = fetchHostSourceMock.mock.calls[0][2];
    expect(opts.allowedPrefixes).toEqual(['/reports']);
    expect(opts.allowedPrefixes).not.toBe(list);
    list.push('/orders');
    expect(opts.allowedPrefixes).toEqual(['/reports']);
    linkedLane.stop();
  });

  it('host source applies ops and feeds a derived view', async () => {
    fetchHostSourceMock.mockResolvedValue([
      { region: 'EU', amount: 1 },
      { region: 'EU', amount: 2 },
      { region: 'US', amount: 5 },
    ]);
    const { linkedLane, updates } = make({
      b: host({ transform: { ops: [{ op: 'group_by', by: ['region'], aggregate: { amount: 'sum' } }] } } as Partial<HostDataSource>),
      c: view('b', { transform: { ops: [{ op: 'limit', n: 1 }] } }),
    });
    linkedLane.start();
    await vi.waitFor(() => expect(statuses(updates, 'c')).toContain('ready'));
    expect(updates.find((u) => u.key === 'b' && u.status === 'ready')?.rows).toEqual([
      { region: 'EU', amount: 3 },
      { region: 'US', amount: 5 },
    ]);
    expect(updates.find((u) => u.key === 'c' && u.status === 'ready')?.rows).toEqual([{ region: 'EU', amount: 3 }]);
    linkedLane.stop();
  });

  it('host source never calls QuerySource and a slug source never reaches the host', async () => {
    fetchHostSourceMock.mockResolvedValue([]);
    fetchSourceMock.mockResolvedValue([]);
    const { linkedLane, updates } = make({
      a: source('a', { refresh: { policy: 'on_mount' } } as Partial<LinkedDataSource>),
      b: host(),
    });
    linkedLane.start();
    await vi.waitFor(() => expect(updates.filter((u) => u.status === 'ready')).toHaveLength(2));
    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchSourceMock.mock.calls[0][0].slug).toBe('a');
    expect(fetchHostSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchHostSourceMock.mock.calls[0][0].name).toBe('entity:b');
    expect(fetchSourceDataMock).not.toHaveBeenCalled();
    linkedLane.stop();
  });

  it('host source is scheduled', async () => {
    fetchHostSourceMock.mockResolvedValue([]);
    const mount = make({ b: host() });
    mount.linkedLane.start();
    await vi.waitFor(() => expect(fetchHostSourceMock).toHaveBeenCalledTimes(1));
    mount.linkedLane.stop();

    fetchHostSourceMock.mockClear();
    const manual = make({ b: host({ refresh: { policy: 'manual' } } as Partial<HostDataSource>) });
    manual.linkedLane.start();
    await settle();
    expect(fetchHostSourceMock).not.toHaveBeenCalled();
    await manual.linkedLane.refreshSource('b');
    expect(fetchHostSourceMock.mock.calls[0][2].refresh).toBe(true);

    vi.useFakeTimers();
    try {
      fetchHostSourceMock.mockClear();
      const timed = make({ b: host({ refresh: { policy: 'interval', interval_seconds: 30 } } as Partial<HostDataSource>) });
      timed.linkedLane.start();
      await vi.advanceTimersByTimeAsync(0);
      expect(fetchHostSourceMock).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(30_000);
      expect(fetchHostSourceMock).toHaveBeenCalledTimes(2);
      timed.linkedLane.stop();
    } finally {
      vi.useRealTimers();
    }
  });

  it('setParam re-fetches a host source', async () => {
    fetchHostSourceMock.mockResolvedValue([]);
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const { linkedLane } = make({
      b: host({
        refresh: { policy: 'manual' },
        params: {
          region: { type: 'string', editable: true },
          fixed: { type: 'string', editable: true },
          frozen: { type: 'string', editable: false },
        },
        locked: ['fixed'],
      } as Partial<HostDataSource>),
    });
    linkedLane.start();
    await linkedLane.setParam('b', 'region', 'US');
    expect(fetchHostSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchHostSourceMock.mock.calls[0][1]).toEqual({ region: 'US' });
    for (const name of ['fixed', 'frozen', 'undeclared']) await linkedLane.setParam('b', name, 'x');
    expect(fetchHostSourceMock).toHaveBeenCalledTimes(1);
    expect(linkedLane.getParams()).toEqual({ b: { region: 'US' } });
    warn.mockRestore();
  });

  it('refreshSource reaches host dependents', async () => {
    fetchSourceMock.mockResolvedValue([{ k: 1 }]);
    fetchHostSourceMock.mockResolvedValue([{ k: 2 }]);
    const { linkedLane } = make({
      a: source('a', { refresh: { policy: 'manual' } } as Partial<LinkedDataSource>),
      b: host({ refresh: { policy: 'manual' }, transform: { ops: [{ op: 'union', sources: ['a'] }] } } as Partial<HostDataSource>),
    });
    await linkedLane.refreshSource('a');
    expect(fetchSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchHostSourceMock).toHaveBeenCalledTimes(1);
    expect(fetchHostSourceMock.mock.calls[0][2].refresh).toBe(true);
  });

  it('a rejected endpoint is status error and a 404 is unavailable; rows are never blanked', async () => {
    fetchHostSourceMock.mockRejectedValueOnce(new HostEndpointRejected('/a/../b'));
    const rejected = make({ b: host() });
    rejected.linkedLane.start();
    await vi.waitFor(() => expect(statuses(rejected.updates, 'b')).toContain('error'));
    expect(rejected.updates.filter((u) => u.key === 'b').every((u) => u.rows === null)).toBe(true);

    fetchHostSourceMock.mockRejectedValueOnce(new SourceUnavailable('entity:b'));
    const missing = make({ b: host() });
    missing.linkedLane.start();
    await vi.waitFor(() => expect(statuses(missing.updates, 'b')).toContain('unavailable'));
    expect(missing.updates.filter((u) => u.key === 'b').every((u) => u.rows === null)).toBe(true);
  });
});

describe('shared fixture drives the lane (FEAT-972)', () => {
  it('host + derived keys reach ready', async () => {
    const path = resolve(
      process.cwd(),
      '../../ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes/linked_host_endpoint.json',
    );
    const surface = JSON.parse(readFileSync(path, 'utf8')) as CreateSurface;
    const sources = getDataSources(surface) as LinkedSources;
    fetchSourceMock.mockResolvedValue([{ day: 'd', program: 'p', visits: 1 }]);
    fetchHostSourceMock.mockResolvedValue([
      { region: 'EU', amount: 1 },
      { region: 'EU', amount: 2 },
      { region: 'US', amount: 5 },
    ]);
    const updates: Array<{ key: string; status: string; rows: Row[] | null }> = [];
    const linkedLane = createLinkedLane(sources, {
      baseUrl: '',
      headers: () => ({}),
      transformsBase: '',
      hosts: { reportbuilder: { baseUrl: 'https://rb.example/api', headers: () => ({}), allowedPrefixes: ['/reports'] } },
      onUpdate: (u) => updates.push({ key: u.key, status: u.status, rows: u.rows }),
    });
    linkedLane.start();
    await vi.waitFor(() => {
      const ready = updates.filter((u) => u.status === 'ready').map((u) => u.key);
      expect(ready).toEqual(expect.arrayContaining(['activity', 'sales', 'sales_top']));
    });
    expect(updates.find((u) => u.key === 'sales_top' && u.status === 'ready')?.rows).toEqual([
      { region: 'EU', amount: 3 },
    ]);
    linkedLane.stop();
  });
});
