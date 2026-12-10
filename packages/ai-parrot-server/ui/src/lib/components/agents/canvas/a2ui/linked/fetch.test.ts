// FEAT-598 (TASK-3794): fetchSource URL rule (v2 QS by default, v3 MultiQS only for is_multiquery, v1 tenant),
// 404 → SourceUnavailable, 204 → [], refresh boolean, querylimit (AC4/AC10/AC17).
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  DEFAULT_MAX_FETCH_ROWS,
  FrameSelectionError,
  fetchHostSource,
  fetchSource,
  fetchSourceData,
  HostEndpointRejected,
  isHostAllowList,
  SourceUnavailable,
} from './fetch';
import { deriveConditions } from './conditions';
import type { HostDataSource, LinkedDataSource } from './types';

afterEach(() => vi.restoreAllMocks());

type FetchLimitCase = {
  name: string;
  request: Partial<LinkedDataSource['request']>;
  max_fetch_rows: number;
  expected: Record<string, unknown>;
};

const FETCH_LIMIT_CASES = (
  JSON.parse(
    readFileSync(
      resolve(process.cwd(), '../../ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json'),
      'utf8',
    ),
  ) as { cases: FetchLimitCase[] }
).cases;

function makeSource(overrides: Partial<LinkedDataSource> = {}): LinkedDataSource {
  return {
    conditions: {},
    request: {},
    slug: 'sales_by_region',
    tenant: null,
    ...overrides,
  } as LinkedDataSource;
}

describe('fetchSource', () => {
  it.each(FETCH_LIMIT_CASES)('applies the shared fetch limit contract: $name', async (testCase) => {
    const request: LinkedDataSource['request'] = {
      placeholders: {},
      filter: {},
      fields: [],
      ordering: [],
      grouping: [],
      ...testCase.request,
    };
    const conditions = deriveConditions(request, {});
    const incomingConditions = { ...conditions, querylimit: 9999 };
    const requestSnapshot = structuredClone(request);
    const conditionsSnapshot = structuredClone(incomingConditions);
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([])));

    await fetchSource(makeSource({ request }), incomingConditions, {
      baseUrl: '',
      headers: {},
      maxFetchRows: testCase.max_fetch_rows,
    });

    const body = JSON.parse((spy.mock.calls[0] as [string, RequestInit])[1].body as string);
    expect(body).toEqual(testCase.expected);
    expect(body).not.toHaveProperty('limit');
    if ('_offset' in testCase.expected) {
      expect(body._offset).toBe(testCase.expected._offset);
    } else {
      expect(body).not.toHaveProperty('_offset');
    }
    expect(request).toEqual(requestSnapshot);
    expect(incomingConditions).toEqual(conditionsSnapshot);
  });

  it('posts to /api/v2/services/queries/{slug} (plain QS, never MultiQS) with querylimit when tenant is null', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([{ a: 1 }])));
    const src = makeSource();
    const rows = await fetchSource(src, { region: 'east' }, {
      baseUrl: '',
      headers: { Authorization: 'Bearer tok123' },
    });
    expect(spy).toHaveBeenCalledTimes(1);
    const [url, init] = spy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/v2/services/queries/sales_by_region');
    expect(init.method).toBe('POST');
    expect(init.headers).toEqual({ Authorization: 'Bearer tok123' });
    const body = JSON.parse(init.body as string);
    expect(body.querylimit).toBe(5000);
    expect(body.region).toBe('east');
    expect(rows).toEqual([{ a: 1 }]);
  });

  it('routes to /api/v1/{tenant}/queries/{slug} when source.tenant is set', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([])));
    const src = makeSource({ tenant: 'acme' });
    await fetchSource(src, {}, { baseUrl: '', headers: {} });
    const [url] = spy.mock.calls[0] as [string];
    expect(url).toBe('/api/v1/acme/queries/sales_by_region');
  });

  it('routes to /api/v3/queries/{slug} (MultiQS) only when is_multiquery is true', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify([])));
    await fetchSource(makeSource({ is_multiquery: true } as never), {}, { baseUrl: '', headers: {} });
    expect((spy.mock.calls[0] as [string])[0]).toBe('/api/v3/queries/sales_by_region');

    spy.mockClear();
    await fetchSource(makeSource({ is_multiquery: false } as never), {}, { baseUrl: '', headers: {} });
    expect((spy.mock.calls[0] as [string])[0]).toBe('/api/v2/services/queries/sales_by_region');
  });

  it('the tenant route wins over is_multiquery (kind-aware tenant handler)', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([])));
    await fetchSource(makeSource({ tenant: 'acme', is_multiquery: true } as never), {}, { baseUrl: '', headers: {} });
    expect((spy.mock.calls[0] as [string])[0]).toBe('/api/v1/acme/queries/sales_by_region');
  });

  it('treats a 204 Empty Result as zero rows, not an error', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 204 }));
    const rows = await fetchSource(makeSource(), {}, { baseUrl: '', headers: {} });
    expect(rows).toEqual([]);
  });

  it('maps a 404 to SourceUnavailable, never "denied"', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('not found', { status: 404 }));
    const src = makeSource();
    await expect(fetchSource(src, {}, { baseUrl: '', headers: {} })).rejects.toBeInstanceOf(SourceUnavailable);
  });

  it('propagates non-404 HTTP errors unchanged', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('boom', { status: 500 }));
    const src = makeSource();
    await expect(fetchSource(src, {}, { baseUrl: '', headers: {} })).rejects.not.toBeInstanceOf(SourceUnavailable);
  });

  it('drops refresh unless it is exactly boolean true', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify([])));
    const src = makeSource();
    await fetchSource(src, { refresh: 'true' }, { baseUrl: '', headers: {} });
    let body = JSON.parse((spy.mock.calls[0] as [string, RequestInit])[1].body as string);
    expect(body).not.toHaveProperty('refresh');

    spy.mockClear();
    await fetchSource(src, { refresh: 1 }, { baseUrl: '', headers: {} });
    body = JSON.parse((spy.mock.calls[0] as [string, RequestInit])[1].body as string);
    expect(body).not.toHaveProperty('refresh');

    spy.mockClear();
    await fetchSource(src, { refresh: true }, { baseUrl: '', headers: {} });
    body = JSON.parse((spy.mock.calls[0] as [string, RequestInit])[1].body as string);
    expect(body.refresh).toBe(true);
  });

  it('caps querylimit at maxFetchRows even when request.limit is larger', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([])));
    const src = makeSource({ request: { limit: 9000 } as never });
    await fetchSource(src, {}, { baseUrl: '', headers: {}, maxFetchRows: 100 });
    const body = JSON.parse((spy.mock.calls[0] as [string, RequestInit])[1].body as string);
    expect(body.querylimit).toBe(100);
  });

  it('selects the multi_output frame from a keyed MultiQuery payload', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ totals: [{ n: 1 }], detail: [{ n: 2 }] })),
    );
    const src = makeSource({ multi_output: 'detail' } as never);
    const rows = await fetchSource(src, {}, { baseUrl: '', headers: {} });
    expect(rows).toEqual([{ n: 2 }]);
  });

  it("falls back to the 'result' key when multi_output is unset", async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ result: [{ n: 3 }], other: [{ n: 4 }] })),
    );
    const src = makeSource();
    const rows = await fetchSource(src, {}, { baseUrl: '', headers: {} });
    expect(rows).toEqual([{ n: 3 }]);
  });

  it('falls back to the sole frame when there is exactly one and no result/multi_output key', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ only_frame: [{ n: 5 }] })));
    const src = makeSource();
    const rows = await fetchSource(src, {}, { baseUrl: '', headers: {} });
    expect(rows).toEqual([{ n: 5 }]);
  });

  it('throws FrameSelectionError when multi_output names a missing frame', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ totals: [{ n: 1 }], detail: [{ n: 2 }] })),
    );
    const src = makeSource({ multi_output: 'zzz' } as never);
    const err = await fetchSource(src, {}, { baseUrl: '', headers: {} }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(FrameSelectionError);
    expect((err as FrameSelectionError).name).toBe('FrameSelectionError');
    expect((err as FrameSelectionError).message).toContain("no output named 'zzz' (available: detail, totals)");
  });

  it('throws FrameSelectionError when multi_output is not result against a bare-array payload', async () => {
    // A bare array is the single `result` frame (Python wraps a bare DataFrame the same way).
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([{ n: 1 }])));
    const src = makeSource({ multi_output: 'detail' } as never);
    await expect(fetchSource(src, {}, { baseUrl: '', headers: {} })).rejects.toBeInstanceOf(FrameSelectionError);
  });

  it('throws FrameSelectionError on several frames with no result/multi_output', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ b: [{ n: 1 }], a: [{ n: 2 }] })));
    const src = makeSource();
    await expect(fetchSource(src, {}, { baseUrl: '', headers: {} })).rejects.toThrow(
      /returned multiple outputs \(a, b\); specify multi_output/,
    );
  });

  it('an empty keyed payload or null yields [] (no error)', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({})));
    expect(await fetchSource(makeSource({ multi_output: 'x' } as never), {}, { baseUrl: '', headers: {} })).toEqual([]);
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('null'));
    expect(await fetchSource(makeSource(), {}, { baseUrl: '', headers: {} })).toEqual([]);
  });

  it('exports SourceUnavailable', () => expect(new SourceUnavailable('x').name).toBe('SourceUnavailable'));
});

describe('fetchSourceData', () => {
  it('POSTs {params} to the surface source endpoint, appends ?share=, returns body.rows', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(JSON.stringify({ status: 'success', rows: [{ a: 1 }] })));
    const rows = await fetchSourceData(makeSource(), 'sales', { region: 'e' }, {
      surfaceBaseUrl: 'http://h',
      surfaceId: 's1',
      shareToken: 'tok',
      headers: { Authorization: 'Bearer x' },
    });
    expect(rows).toEqual([{ a: 1 }]);
    const [url, init] = spy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('http://h/api/v1/ui/surfaces/s1/sources/sales/data?share=tok');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body as string)).toEqual({ params: { region: 'e' } });
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer x');
  });

  it('omits ?share= when no token and maps 404 to SourceUnavailable', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('nf', { status: 404 }));
    await expect(
      fetchSourceData(makeSource(), 'sales', {}, { surfaceBaseUrl: '', surfaceId: 's1', headers: {} }),
    ).rejects.toBeInstanceOf(SourceUnavailable);
    expect((spy.mock.calls[0] as [string])[0]).toBe('/api/v1/ui/surfaces/s1/sources/sales/data');
  });

  it('other failures throw with the body code; missing rows yield []', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ status: 'error', code: 'boom' }), { status: 500 }),
    );
    await expect(
      fetchSourceData(makeSource(), 'sales', {}, { surfaceBaseUrl: '', surfaceId: 's1', headers: {} }),
    ).rejects.toThrow(/boom/);
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({ status: 'success' })));
    expect(
      await fetchSourceData(makeSource(), 'sales', {}, { surfaceBaseUrl: '', surfaceId: 's1', headers: {} }),
    ).toEqual([]);
  });
});

describe('fetchHostSource', () => {
  const HOST_REJECT = (
    JSON.parse(
      readFileSync(
        resolve(process.cwd(), '../../ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json'),
        'utf8',
      ),
    ) as { reject: string[] }
  ).reject;
  const hostSource = (endpoint: unknown = '/reports/42/sources/sales/data'): HostDataSource =>
    ({ kind: 'host_endpoint', name: 'entity:sales', endpoint, target: '/sales/rows' }) as HostDataSource;
  const BASE = 'https://trusted.example/api';
  const ALLOW = ['/reports'];

  it('encoded traversal never reaches fetch', async () => {
    const spy = vi.spyOn(globalThis, 'fetch');
    const headers = vi.fn(() => ({ Authorization: 'Bearer t' }));
    for (const endpoint of ['/.%2e%2fadmin', '/%2e%2e/admin', '/a%2f..%2fadmin', '/%252e%252e/admin']) {
      await expect(
        fetchHostSource(hostSource(endpoint), {}, { baseUrl: BASE, headers, allowedPrefixes: ALLOW }),
      ).rejects.toBeInstanceOf(HostEndpointRejected);
    }
    expect(spy).not.toHaveBeenCalled();
    expect(headers).not.toHaveBeenCalled();
  });

  it('rejects when a URL parser normalises the pathname away from base + endpoint', async () => {
    const RealURL = URL;
    class NormalisingURL extends RealURL {
      get pathname(): string {
        return super.pathname.replace(/\/api\//, '/');
      }
    }
    vi.stubGlobal('URL', NormalisingURL);
    try {
      const spy = vi.spyOn(globalThis, 'fetch');
      const headers = vi.fn(() => ({}));
      await expect(
        fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers, allowedPrefixes: ALLOW }),
      ).rejects.toBeInstanceOf(HostEndpointRejected);
      expect(spy).not.toHaveBeenCalled();
      expect(headers).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('host endpoint rejected in the browser', async () => {
    const spy = vi.spyOn(globalThis, 'fetch');
    const headers = vi.fn(() => ({ Authorization: 'Bearer t' }));
    for (const endpoint of [...HOST_REJECT, '.attacker.example/collect', '@evil.example/x', 7, null]) {
      await expect(
        fetchHostSource(hostSource(endpoint), {}, { baseUrl: BASE, headers, allowedPrefixes: ALLOW }),
      ).rejects.toBeInstanceOf(HostEndpointRejected);
    }
    expect(spy).not.toHaveBeenCalled();
    expect(headers).not.toHaveBeenCalled();
  });

  it('host final URL origin checked', async () => {
    const res = new Response(JSON.stringify({ rows: [{ a: 1 }] }));
    Object.defineProperty(res, 'url', { value: 'https://evil.example/x' });
    const json = vi.spyOn(res, 'json');
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(res);
    await expect(
      fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers: () => ({}), allowedPrefixes: ALLOW }),
    ).rejects.toBeInstanceOf(HostEndpointRejected);
    expect(json).not.toHaveBeenCalled();
    const [url, init] = spy.mock.calls[0] as [URL, RequestInit];
    expect(url.href).toBe('https://trusted.example/api/reports/42/sources/sales/data');
    expect(init.redirect).toBe('error');
  });

  it('a Headers instance or pairs array still authenticates the host request', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify({ rows: [] })));
    await fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers: () => new Headers({ Authorization: 'Bearer h' }), allowedPrefixes: ALLOW });
    await fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers: () => [['Authorization', 'Bearer p']], allowedPrefixes: ALLOW });
    const sent = spy.mock.calls.map((c) => new Headers((c as [URL, RequestInit])[1].headers).get('authorization'));
    expect(sent).toEqual(['Bearer h', 'Bearer p']);
  });

  it('fetchHostSource posts params only', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify({ rows: [{ a: 1 }] })));
    const rows = await fetchHostSource(hostSource(), { region: 'EU' }, { baseUrl: `${BASE}/`, headers: () => ({ Authorization: 'Bearer t' }), allowedPrefixes: ALLOW });
    expect(rows).toEqual([{ a: 1 }]);
    const [url, init] = spy.mock.calls[0] as [URL, RequestInit];
    expect(url.href).toBe('https://trusted.example/api/reports/42/sources/sales/data');
    expect(init.method).toBe('POST');
    expect(init.headers).toEqual({ 'Content-Type': 'application/json', Authorization: 'Bearer t' });
    expect(JSON.parse(init.body as string)).toEqual({ params: { region: 'EU' } });
    await fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers: () => ({}), allowedPrefixes: ALLOW, refresh: true });
    expect(JSON.parse((spy.mock.calls[1] as [URL, RequestInit])[1].body as string)).toEqual({ params: {}, refresh: true });
  });

  it('fetchHostSource 204 and 404', async () => {
    const opts = { baseUrl: BASE, headers: () => ({}), allowedPrefixes: ALLOW };
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(null, { status: 204 }));
    expect(await fetchHostSource(hostSource(), {}, opts)).toEqual([]);
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('', { status: 404 }));
    await expect(fetchHostSource(hostSource(), {}, opts)).rejects.toBeInstanceOf(SourceUnavailable);
  });

  it('caps host rows at DEFAULT_MAX_FETCH_ROWS', async () => {
    const rows = Array.from({ length: DEFAULT_MAX_FETCH_ROWS + 1 }, (_, i) => ({ i }));
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ rows })));
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const result = await fetchHostSource(hostSource(), {}, {
      baseUrl: BASE,
      headers: () => ({}),
      allowedPrefixes: ALLOW,
    });
    expect(result).toHaveLength(DEFAULT_MAX_FETCH_ROWS);
    expect(result[0]).toEqual({ i: 0 });
    expect(result[DEFAULT_MAX_FETCH_ROWS - 1]).toEqual({ i: DEFAULT_MAX_FETCH_ROWS - 1 });
    expect(warn).toHaveBeenCalledTimes(1);
    const message = warn.mock.calls[0][0] as string;
    expect(message).toContain('entity:sales');
    expect(message).toContain(String(DEFAULT_MAX_FETCH_ROWS + 1));
    expect(message).toContain(String(DEFAULT_MAX_FETCH_ROWS));
  });

  it('host rows at or under the cap are untouched', async () => {
    const rows = Array.from({ length: DEFAULT_MAX_FETCH_ROWS }, (_, i) => ({ i }));
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ rows })));
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const result = await fetchHostSource(hostSource(), {}, {
      baseUrl: BASE,
      headers: () => ({}),
      allowedPrefixes: ALLOW,
    });
    expect(result).toEqual(rows);
    expect(warn).not.toHaveBeenCalled();
  });

  it('an endpoint outside allowedPrefixes never reaches headers() or fetch', async () => {
    const spy = vi.spyOn(globalThis, 'fetch');
    const headers = vi.fn(() => ({ Authorization: 'Bearer t' }));
    await expect(
      fetchHostSource(hostSource('/orders/1/cancel'), {}, { baseUrl: BASE, headers, allowedPrefixes: ALLOW }),
    ).rejects.toBeInstanceOf(HostEndpointRejected);
    expect(spy).not.toHaveBeenCalled();
    expect(headers).not.toHaveBeenCalled();
  });

  it('allowedPrefixes matches at a segment boundary', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(async () => new Response(JSON.stringify({ rows: [] })));
    const headers = vi.fn(() => ({}));
    for (const endpoint of ['/reports', '/reports/42/sources/sales/data']) {
      await fetchHostSource(hostSource(endpoint), {}, { baseUrl: BASE, headers, allowedPrefixes: ALLOW });
    }
    expect(spy).toHaveBeenCalledTimes(2);
    spy.mockClear();
    headers.mockClear();
    for (const endpoint of ['/reportsX/1', '/report']) {
      await expect(
        fetchHostSource(hostSource(endpoint), {}, { baseUrl: BASE, headers, allowedPrefixes: ALLOW }),
      ).rejects.toBeInstanceOf(HostEndpointRejected);
    }
    expect(spy).not.toHaveBeenCalled();
    expect(headers).not.toHaveBeenCalled();
  });

  it('an unusable allowedPrefixes admits nothing', async () => {
    const spy = vi.spyOn(globalThis, 'fetch');
    const headers = vi.fn(() => ({}));
    for (const allowedPrefixes of [undefined, '/reports', [], ['/'], ['reports'], ['/a/../b'], ['/%2e']]) {
      await expect(
        fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers, allowedPrefixes: allowedPrefixes as never }),
      ).rejects.toBeInstanceOf(HostEndpointRejected);
    }
    expect(spy).not.toHaveBeenCalled();
    expect(headers).not.toHaveBeenCalled();
  });

  it('isHostAllowList', () => {
    expect(isHostAllowList(['/reports'])).toBe(true);
    expect(isHostAllowList(['/a', '/b/c'])).toBe(true);
    for (const value of [undefined, '/reports', [], ['/'], ['reports'], ['/a/../b'], ['/%2e']]) {
      expect(isHostAllowList(value)).toBe(false);
    }
  });
});
