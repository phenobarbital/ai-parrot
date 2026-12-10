// FEAT-972 (TASK-6133): the host descriptor of contract/fixtures/envelopes/linked_host_endpoint.json compiles
// against the generated types with no cast — Python ↔ TS drift on HostDataSource is a type error.
import { expectTypeOf } from 'vitest';
import type { HostDataSource, LinkedSources } from '$lib/types/generated/LinkedSources';
import type { HostConfig } from './index';

const host = {
  kind: 'host_endpoint',
  host: 'reportbuilder',
  name: 'entity:sales',
  endpoint: '/reports/42/sources/sales/data',
  params: { region: { type: 'string', editable: true, required: false } },
  locked: [],
  transform: { ops: [{ op: 'group_by', by: ['region'], aggregate: { amount: 'sum' } }] },
  target: '/sales/rows',
  snapshot_at: '2026-09-26T12:00:00Z',
  snapshot_truncated: false,
  refresh: { policy: 'on_mount', interval_seconds: null },
} satisfies HostDataSource;

const sources = { sales: host } satisfies LinkedSources;

expectTypeOf<HostDataSource['kind']>().toEqualTypeOf<'host_endpoint'>();

// @ts-expect-error — endpoint is required
const missing: HostDataSource = { kind: 'host_endpoint', name: 'x', target: '/x/rows' };

// @ts-expect-error — allowedPrefixes is required (FEAT-1004: fail-closed per-host allow-list)
const noAllowList: HostConfig = { baseUrl: 'https://host.example/api', headers: () => ({}) };

void sources;
void missing;
void noAllowList;
