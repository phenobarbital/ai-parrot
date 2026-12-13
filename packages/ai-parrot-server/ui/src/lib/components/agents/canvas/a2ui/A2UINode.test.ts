// ai-parrot (FEAT-527): A2UINode dispatch for the non-Chart/KPICard node
// types — DataTable/Timeline/InfoCard/Text/Image/Divider/CheckBox/List/
// Row/Column/Tabs, and the unsupported/action-bearing placeholder.
import { render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';

const { features } = vi.hoisted(() => ({
  features: {
    voice: false,
    avatar: false,
    maps: false,
    charts: false,
    canvas: true,
    infographic: true,
    datasets: false,
    richEditor: false,
    a2ui: true,
  },
}));
vi.mock('$lib/features', () => ({ features }));
vi.mock('mermaid', () => ({
  default: {
    initialize: vi.fn(),
    parse: vi.fn().mockResolvedValue(true),
    render: vi.fn().mockResolvedValue({ svg: '<svg data-testid="mermaid-svg"></svg>' }),
  },
}));

import A2UINode from './A2UINode.svelte';
import { VIZ_CORE_CATALOG_ID } from './a2ui-types';

describe('A2UINode', () => {
  it('DataTable resolves bound rows into positional cells', () => {
    render(A2UINode, {
      descriptor: {
        component: 'DataTable',
        properties: {
          title: 'Sales',
          columns: [{ name: 'region', title: 'Region' }, { name: 'total' }],
          data: { path: '/tables/t0' },
        },
      },
      dataModel: { tables: { t0: [{ region: 'North', total: 10 }] } },
    });
    expect(screen.getByText('Sales')).toBeInTheDocument();
    expect(screen.getByText('Region')).toBeInTheDocument();
    expect(screen.getByText('North')).toBeInTheDocument();
    expect(screen.getByText('10')).toBeInTheDocument();
  });

  it('DataTable applies columns[].format per cell (FEAT-611: percent = ratio)', () => {
    render(A2UINode, {
      descriptor: {
        component: 'DataTable',
        properties: {
          columns: [{ name: 'program' }, { name: 'attainment', format: 'percent' }],
          data: { path: '/attainment/rows' },
        },
      },
      dataModel: { attainment: { rows: [{ program: 'epson', attainment: 0.57948717948717 }] } },
    });
    expect(screen.getByText('epson')).toBeInTheDocument();
    // The renderer pins 'en-US' (FEAT-623), so the expectation must too — `undefined` would follow the host locale.
    expect(screen.getByText(`${new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 }).format(57.9)}%`)).toBeInTheDocument();
  });

  it('KPICard honours format and unit (FEAT-611)', () => {
    const one = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });
    const { unmount } = render(A2UINode, {
      descriptor: {
        component: 'KPICard',
        properties: { label: '% attainment', value: { path: '/kpis/rows/0/pct' }, format: 'percent' },
      },
      dataModel: { kpis: { rows: [{ pct: 0.57948717948717 }] } },
    });
    expect(screen.getByText(`${one.format(57.9)}%`)).toBeInTheDocument();
    unmount();
    render(A2UINode, {
      descriptor: { component: 'KPICard', properties: { label: 'Visits', value: 1234.56, format: 'number', unit: 'visits' } },
      dataModel: {},
    });
    expect(screen.getByText(`${one.format(1234.6)} visits`)).toBeInTheDocument();
  });

  it('KPICard bound trend and comparisonPeriod', () => {
    // The hero block renders delta and "vs <period>" only when a trend is present.
    const kpi = (properties: Record<string, unknown>, dataModel: Record<string, unknown>) =>
      render(A2UINode, {
        descriptor: { component: 'KPICard', properties: { label: 'V', value: 1, delta: '+2', ...properties } },
        dataModel,
      });
    const bound = kpi({ trend: { path: '/k/t' }, comparisonPeriod: { path: '/k/p' } }, { k: { t: 'up', p: 'Q2' } });
    expect(screen.getByText('+2')).toBeInTheDocument();
    expect(screen.getByText('vs Q2')).toBeInTheDocument();
    bound.unmount();
    // trend with an extra key is not a path-only binding: no trend at all, so no delta row
    const extraTrend = kpi({ trend: { path: '/k/t', extra: 1 } }, { k: { t: 'up' } });
    expect(screen.queryByText('+2')).not.toBeInTheDocument();
    extraTrend.unmount();
    // comparisonPeriod with an extra key is ignored even though its path resolves
    const extraPeriod = kpi({ trend: 'up', comparisonPeriod: { path: '/k/p', extra: 1 } }, { k: { p: 'Q2' } });
    expect(screen.getByText('+2')).toBeInTheDocument();
    expect(screen.queryByText('vs Q2')).not.toBeInTheDocument();
    extraPeriod.unmount();
    // a non-string resolved value is never rendered
    const nonString = kpi({ trend: 'up', comparisonPeriod: { path: '/k/p' } }, { k: { p: { nested: 1 } } });
    expect(screen.queryByText(/object Object/)).not.toBeInTheDocument();
    nonString.unmount();
    // literals still work
    kpi({ trend: 'up', comparisonPeriod: 'Q1' }, {});
    expect(screen.getByText('vs Q1')).toBeInTheDocument();
  });

  it('Timeline maps events to items', () => {
    render(A2UINode, {
      descriptor: {
        component: 'Timeline',
        properties: {
          title: 'Roadmap',
          events: [{ timestamp: '2026-01', title: 'Kickoff', description: 'start' }],
        },
      },
      dataModel: {},
    });
    expect(screen.getByText('Roadmap')).toBeInTheDocument();
    expect(screen.getByText('Kickoff')).toBeInTheDocument();
    expect(screen.getByText('start')).toBeInTheDocument();
  });

  it('InfoCard renders title/subtitle/body/badge/footer', () => {
    render(A2UINode, {
      descriptor: {
        component: 'InfoCard',
        properties: { title: 'T', subtitle: 'S', body: 'B', badge: 'New', footer: 'F' },
      },
      dataModel: {},
    });
    expect(screen.getByText('T')).toBeInTheDocument();
    expect(screen.getByText('S')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.getByText('New')).toBeInTheDocument();
    expect(screen.getByText('F')).toBeInTheDocument();
  });

  it('Text renders resolved bound text', () => {
    render(A2UINode, {
      descriptor: { component: 'Text', properties: { text: { path: '/greeting' } } },
      dataModel: { greeting: 'Hello' },
    });
    expect(screen.getByText('Hello')).toBeInTheDocument();
  });

  it('Image renders url/alt', () => {
    render(A2UINode, {
      descriptor: { component: 'Image', properties: { url: 'https://x/y.png', description: 'desc' } },
      dataModel: {},
    });
    const img = screen.getByAltText('desc') as HTMLImageElement;
    expect(img.src).toBe('https://x/y.png');
  });

  it('CheckBox renders a disabled, read-only checkbox with its label', () => {
    render(A2UINode, {
      descriptor: { component: 'CheckBox', properties: { label: 'Agree', value: true } },
      dataModel: {},
    });
    const checkbox = screen.getByRole('checkbox') as HTMLInputElement;
    expect(checkbox.checked).toBe(true);
    expect(checkbox.disabled).toBe(true);
    expect(screen.getByText('Agree')).toBeInTheDocument();
  });

  it('List renders each child via nested A2UINode dispatch', () => {
    render(A2UINode, {
      descriptor: {
        component: 'List',
        properties: {
          children: [
            { component: 'Text', properties: { text: 'one' } },
            { component: 'Text', properties: { text: 'two' } },
          ],
        },
      },
      dataModel: {},
    });
    expect(screen.getByText('one')).toBeInTheDocument();
    expect(screen.getByText('two')).toBeInTheDocument();
  });

  it('Tabs renders each nested tab child', () => {
    render(A2UINode, {
      descriptor: {
        component: 'Tabs',
        properties: {
          tabs: [
            { title: 'Tab A', child: { component: 'Text', properties: { text: 'content A' } } },
          ],
        },
      },
      dataModel: {},
    });
    expect(screen.getByText('Tab A')).toBeInTheDocument();
    expect(screen.getByText('content A')).toBeInTheDocument();
  });

  it.each(['Button', 'TextField', 'FilterBar', 'Map', 'NotARealComponent'])(
    'action-bearing/unknown component %s degrades to a visible placeholder, never throws',
    (component) => {
      expect(() =>
        render(A2UINode, { descriptor: { component, properties: {} }, dataModel: {} }),
      ).not.toThrow();
      expect(screen.getByText(/not supported/i)).toBeInTheDocument();
    },
  );

  it('Chart with features.charts off shows a disabled placeholder, not the real chart', () => {
    render(A2UINode, {
      descriptor: { component: 'Chart', properties: { type: 'bar', x: 'label', y: ['v'] } },
      dataModel: {},
    });
    expect(screen.getByText(/chart feature disabled/i)).toBeInTheDocument();
  });

  it('Chart with features.charts off still renders title/description', () => {
    // Code-review regression guard: A2UINode used to gate the ENTIRE Chart
    // branch (including title/description) behind features.charts with its
    // own duplicate placeholder — skipping title/description whenever the
    // flag was off, unlike InfographicChartBlock's own internal gate (which
    // only hides the chart drawing, not the surrounding title/description).
    render(A2UINode, {
      descriptor: {
        component: 'Chart',
        properties: { title: 'Revenue', description: 'By month', type: 'bar', x: 'label', y: ['v'] },
      },
      dataModel: {},
    });
    expect(screen.getByText('Revenue')).toBeInTheDocument();
    expect(screen.getByText('By month')).toBeInTheDocument();
    expect(screen.getByText(/chart feature disabled/i)).toBeInTheDocument();
  });

  // FEAT-529: catalog-aware Graph dispatch.
  it('dispatches viz-core Graph via its own catalogId', () => {
    render(A2UINode, {
      descriptor: {
        component: 'Graph',
        catalogId: VIZ_CORE_CATALOG_ID,
        properties: {
          nodes: [{ id: 'a' }, { id: 'b' }],
          edges: [{ from: 'a', to: 'b' }],
          accessibleDescription: 'Tiny graph',
        },
      },
      dataModel: {},
    });
    expect(screen.getByRole('img', { name: 'Tiny graph' })).toBeInTheDocument();
    expect(screen.queryByText(/not supported/i)).not.toBeInTheDocument();
  });

  it('dispatches viz-core Graph via the surface default catalogId', () => {
    render(A2UINode, {
      descriptor: {
        component: 'Graph',
        properties: {
          nodes: [{ id: 'a' }, { id: 'b' }],
          edges: [{ from: 'a', to: 'b' }],
          accessibleDescription: 'Surface-scoped graph',
        },
      },
      dataModel: {},
      surfaceCatalogId: VIZ_CORE_CATALOG_ID,
    });
    expect(screen.getByRole('img', { name: 'Surface-scoped graph' })).toBeInTheDocument();
  });

  it('dispatches MermaidDiagram', async () => {
    const source = 'flowchart TD\n a --> b\n';
    const { container } = render(A2UINode, {
      descriptor: {
        component: 'MermaidDiagram',
        properties: { source, diagramType: 'flowchart' },
      },
      dataModel: {},
    });
    expect(await screen.findByTestId('mermaid-svg')).toBeInTheDocument();
    expect(screen.getByText('Mermaid source')).toBeInTheDocument();
    expect(container.querySelector('details code')?.textContent).toBe(source);
    expect(screen.queryByText(/not supported/i)).toBeNull();
  });

  it('rejects a bare Graph on a Parrot-default surface (unsupported placeholder)', () => {
    render(A2UINode, {
      descriptor: {
        component: 'Graph',
        properties: { nodes: [{ id: 'a' }, { id: 'b' }], edges: [{ from: 'a', to: 'b' }] },
      },
      dataModel: {},
      // No surfaceCatalogId override — resolves to nothing (undefined !==
      // VIZ_CORE_CATALOG_ID), same as a Parrot-default surface.
    });
    expect(screen.getByText(/not supported/i)).toBeInTheDocument();
  });
});
