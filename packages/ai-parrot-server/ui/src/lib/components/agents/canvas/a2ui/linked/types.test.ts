// FEAT-598 (TASK-3792): getDataSources — the TS twin of has_data_sources.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import type { CreateSurface } from '../a2ui-types';
import type { LinkedSources } from '$lib/types/generated/LinkedSources';
import { DATA_SOURCES_EXTENSION, getDataSources, isDerived, isQuerySlug, isSafeHostEndpoint } from './types';
import type { PythonTransform, TransformSpec } from './types';

const base: CreateSurface = { surfaceId: 's1', components: [{ id: 'root', component: 'Chart' }] };

const sources: LinkedSources = {
  sales: {
    conditions: {},
    request: {},
    slug: 'sales',
    target: '/sales',
  },
};

describe('getDataSources', () => {
  it('returns null for a baked surface', () => {
    expect(getDataSources(base)).toBeNull();
  });

  it('returns null for an empty mapping', () => {
    expect(
      getDataSources({
        ...base,
        metadata: { extensions: { [DATA_SOURCES_EXTENSION]: {} } },
      }),
    ).toBeNull();
  });

  it('returns null for a non-object value', () => {
    expect(
      getDataSources({
        ...base,
        metadata: { extensions: { [DATA_SOURCES_EXTENSION]: 'invalid' } },
      }),
    ).toBeNull();
  });

  it('returns a linked-source mapping', () => {
    expect(
      getDataSources({
        ...base,
        metadata: { extensions: { [DATA_SOURCES_EXTENSION]: sources } },
      }),
    ).toBe(sources);
  });
});

describe('source kinds', () => {
  const mixed: LinkedSources = {
    ...sources,
    by_region: {
      kind: 'derived',
      from: 'sales',
      transform: { ops: [{ op: 'group_by', by: ['region'], aggregate: { amount: 'sum' } }] },
      target: '/by_region/rows',
    },
  };

  it('a descriptor without kind is a query-slug source; kind=derived is a derived view', () => {
    expect(isQuerySlug(mixed.sales)).toBe(true);
    expect(isDerived(mixed.sales)).toBe(false);
    expect(isQuerySlug(mixed.by_region)).toBe(false);
    expect(isDerived(mixed.by_region)).toBe(true);
    expect(getDataSources({ ...base, metadata: { extensions: { [DATA_SOURCES_EXTENSION]: mixed } } })).toBe(mixed);
  });
});

it('TransformSpec carries the generated python member (FEAT-636)', () => {
  const py: PythonTransform = { transformer: 'division_breakdown', params: { period: 'Q3' }, input_alias: 'source', output: null };
  const spec: TransformSpec = { python: py };
  expect(spec.python?.transformer).toBe('division_breakdown');
});

const HOST_CASES = JSON.parse(
  readFileSync(
    resolve(process.cwd(), '../../ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json'),
    'utf8',
  ),
) as { accept: string[]; reject: string[] };

describe('isSafeHostEndpoint mirrors Python', () => {
  it.each(HOST_CASES.accept)('accepts %j', (endpoint) => {
    expect(isSafeHostEndpoint(endpoint)).toBe(true);
  });
  it.each(HOST_CASES.reject)('rejects %j', (endpoint) => {
    expect(isSafeHostEndpoint(endpoint)).toBe(false);
  });
  it.each(['.attacker.example/collect', '@evil.example/x', '/a\n', 123, null, undefined])(
    'rejects browser extra %j',
    (endpoint) => {
      expect(isSafeHostEndpoint(endpoint)).toBe(false);
    },
  );
});
