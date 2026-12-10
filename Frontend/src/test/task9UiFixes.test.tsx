import React from 'react';
import fs from 'fs';
import path from 'path';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderToString } from 'react-dom/server';
import { DatamyneView } from '@/components/views/DatamyneView';
import { ApolloDetailDrawer } from '@/components/apollo/ApolloDetailDrawer';
import { SalesApproachTimeline } from '@/components/approach/SalesApproachTimeline';
import { SalesStatusBadge } from '@/components/approach/SalesStatusBadge';
import { EmailRevealDialog } from '@/components/leads/EmailRevealDialog';
import { ApolloLead } from '@/types/apolloLead';
import { Lead } from '@/types/lead';
import { DatamyneFilterParams, DatamyneResponse } from '@/types/datamyneLead';
import * as AppModule from '@/App';

const useQueryRecordedCalls: Array<{ queryKey?: unknown[]; enabled?: boolean }> = [];

vi.mock('@tanstack/react-query', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>();
  return {
    ...actual,
    useQuery: (options: { queryKey?: unknown[]; enabled?: boolean }) => {
      useQueryRecordedCalls.push(options);
      return { data: undefined, isLoading: false, isError: false, error: null, refetch: vi.fn() };
    },
  };
});

function renderInteractive<P>(Component: React.FC<P>, initialProps: P) {
  const hooks: any[] = [];
  let hookIndex = 0;
  let cleanups: (((() => void) | void)[]) = [];
  let pendingEffects: Array<{ idx: number; effect: () => (() => void) | void }> = [];
  let currentProps = initialProps;
  let lastTree: React.ReactNode = null;
  let isRendering = false;
  let needsRerender = false;

  const dispatcher: any = {
    useState<S>(initialState: S | (() => S)) {
      const idx = hookIndex++;
      if (hooks[idx] === undefined) {
        hooks[idx] = typeof initialState === 'function' ? (initialState as () => S)() : initialState;
      }
      const setState = (action: S | ((prevState: S) => S)) => {
        const next = typeof action === 'function' ? (action as (prev: S) => S)(hooks[idx]) : action;
        if (!Object.is(next, hooks[idx])) {
          hooks[idx] = next;
          if (isRendering) needsRerender = true;
          else render(currentProps);
        }
      };
      return [hooks[idx], setState];
    },
    useRef<T>(initialValue: T) {
      const idx = hookIndex++;
      if (hooks[idx] === undefined) hooks[idx] = { current: initialValue };
      return hooks[idx];
    },
    useEffect(effect: () => (() => void) | void, deps?: readonly any[]) {
      const idx = hookIndex++;
      const prev = hooks[idx];
      const hasChanged = !prev || !deps || !deps.every((dep, i) => Object.is(dep, prev.deps[i]));
      if (hasChanged) {
        hooks[idx] = { deps };
        pendingEffects.push({ idx, effect });
      }
    },
    useLayoutEffect(effect: () => (() => void) | void, deps?: readonly any[]) {
      dispatcher.useEffect(effect, deps);
    },
    useCallback<T extends Function>(callback: T, deps?: readonly any[]): T {
      const idx = hookIndex++;
      const prev = hooks[idx];
      const hasChanged = !prev || !deps || !deps.every((dep, i) => Object.is(dep, prev.deps[i]));
      if (hasChanged) {
        hooks[idx] = { callback, deps };
        return callback;
      }
      return prev.callback;
    },
    useMemo<T>(factory: () => T, deps?: readonly any[]): T {
      const idx = hookIndex++;
      const prev = hooks[idx];
      const hasChanged = !prev || !deps || !deps.every((dep, i) => Object.is(dep, prev.deps[i]));
      if (hasChanged) {
        const value = factory();
        hooks[idx] = { value, deps };
        return value;
      }
      return prev.value;
    },
    useContext<T>(context: any): T {
      return (context?._currentValue as T) || ({ showToast: () => {} } as unknown as T);
    },
  };

  function runOnce(props: P) {
    currentProps = props;
    hookIndex = 0;
    pendingEffects = [];
    const reactInternals = (React as any).__SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED;
    const prevDispatcher = reactInternals.ReactCurrentDispatcher.current;
    reactInternals.ReactCurrentDispatcher.current = dispatcher;
    isRendering = true;
    try {
      lastTree = Component(props);
      const effects = [...pendingEffects];
      pendingEffects = [];
      for (const item of effects) {
        if (cleanups[item.idx]) cleanups[item.idx]!();
        cleanups[item.idx] = item.effect();
      }
    } finally {
      isRendering = false;
      reactInternals.ReactCurrentDispatcher.current = prevDispatcher;
    }
  }

  function render(props: P) {
    runOnce(props);
    let guard = 0;
    while (needsRerender && guard++ < 25) {
      needsRerender = false;
      runOnce(currentProps);
    }
  }

  render(currentProps);
  return {
    getTree: () => lastTree,
    rerender: (nextProps: P) => render(nextProps),
    unmount: () => {
      cleanups.forEach((c) => {
        if (typeof c === 'function') c();
      });
      cleanups = [];
    },
  };
}

function findElements(
  node: React.ReactNode,
  predicate: (el: React.ReactElement<any>) => boolean
): React.ReactElement<any>[] {
  const results: React.ReactElement<any>[] = [];
  const visit = (n: React.ReactNode) => {
    if (!n || typeof n === 'boolean' || typeof n === 'string' || typeof n === 'number') return;
    if (Array.isArray(n)) {
      n.forEach(visit);
      return;
    }
    if (React.isValidElement(n)) {
      const el = n as React.ReactElement<any>;
      if (predicate(el)) results.push(el);
      if (el.props?.children) visit(el.props.children);
    }
  };
  visit(node);
  return results;
}

function extractText(node: React.ReactNode): string {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(extractText).join(' ');
  if (React.isValidElement(node)) return extractText((node as React.ReactElement<any>).props?.children);
  return '';
}

const flush = async () => {
  await Promise.resolve();
  await Promise.resolve();
  await new Promise((r) => setTimeout(r, 0));
};

describe('Task 9: DatamyneView, Drawers, Timeline & App State Fixes', () => {
  const originalWindow = (globalThis as any).window;
  const originalDocument = (globalThis as any).document;
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    useQueryRecordedCalls.length = 0;
    (globalThis as any).window = {
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
      location: { href: 'http://localhost/' },
    };
    (globalThis as any).document = {
      body: { style: { overflow: '' } },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    (globalThis as any).window = originalWindow;
    (globalThis as any).document = originalDocument;
  });

  it('disables tierCounts query until DatamyneView perspective switches to tiers', () => {
    const filters: DatamyneFilterParams = {
      dataset: 'valid',
      tab: 'all',
      countries: [],
      transportModes: [],
      categories: [],
      subcategories: [],
      roles: [],
      cities: [],
      tradeLanes: [],
      contactStatus: [],
      approachStatuses: [],
      page: 1,
      limit: 25,
    };
    const query: DatamyneResponse = {
      items: [],
      totalEstimate: 0,
      totalFormatted: '0',
      page: 1,
      limit: 25,
      totalPages: 0,
      audienceCounts: {
        all: 0,
        perishables: 0,
        pharma: 0,
        chemicals: 0,
        textiles: 0,
        engineering: 0,
        electronics: 0,
        automotive: 0,
        general: 0,
        validTotal: 0,
        missingTotal: 0,
      },
      datasetCounts: {
        valid: 0,
        missing: 0,
        all: 0,
      },
    };

    const view = renderInteractive(DatamyneView, {
      filters,
      query,
      rowSelection: {},
      onRowSelectionChange: vi.fn(),
      selectedCount: 0,
      isAllOnPageSelected: false,
      isSomeOnPageSelected: false,
      onToggleSelectAllPage: vi.fn(),
      onDeselectAll: vi.fn(),
      onExport: vi.fn(),
      isExporting: false,
      onSearchChange: vi.fn(),
      onDatasetChange: vi.fn(),
      onTabChange: vi.fn(),
      onPageChange: vi.fn(),
      toggleTransportMode: vi.fn(),
      toggleCategory: vi.fn(),
      toggleSubcategory: vi.fn(),
      toggleRole: vi.fn(),
      toggleCity: vi.fn(),
      toggleTradeLane: vi.fn(),
      toggleContactStatus: vi.fn(),
      toggleHasDirectors: vi.fn(),
      setMinShipments: vi.fn(),
      setMinTradedValueUsd: vi.fn(),
      clearAllFilters: vi.fn(),
      activeFilterCount: 0,
      onLeadClick: vi.fn(),
      isMobileOpen: false,
      onCloseMobile: vi.fn(),
    });

    const initialTierCountsCalls = useQueryRecordedCalls.filter(
      (c) => Array.isArray(c.queryKey) && c.queryKey[0] === 'tierCounts'
    );
    expect(initialTierCountsCalls.length).toBeGreaterThan(0);
    expect(initialTierCountsCalls[initialTierCountsCalls.length - 1].enabled).toBe(false);

    // Click SOP Scoring Tiers perspective button
    const tiersBtn = findElements(
      view.getTree(),
      (el) => el.type === 'button' && extractText(el).includes('SOP Tier')
    )[0] || findElements(
      view.getTree(),
      (el) => el.type === 'button' && el.props['aria-pressed'] === false
    )[0];
    expect(tiersBtn).toBeDefined();
    tiersBtn.props.onClick();

    const tierModeCalls = useQueryRecordedCalls.filter(
      (c) => Array.isArray(c.queryKey) && c.queryKey[0] === 'tierCounts'
    );
    expect(tierModeCalls[tierModeCalls.length - 1].enabled).toBe(true);
    view.unmount();
  });

  it('refetches ApolloDetailDrawer contacts when isOpen flips true and resets filters on organization_id change', async () => {
    const leadA: ApolloLead = {
      organization_id: 'org-a',
      organization_name: 'Alpha Cargo',
      domain: 'alphacargo.com',
      website_url: 'https://alphacargo.com',
      phone: '+91 98200 11111',
      employee_count: 100,
      revenue_usd: 1000000,
      founded_year: 2010,
      industry: 'logistics',
      specialties: 'Air freight',
      job_functions_json: null,
      linkedin_url: null,
      hq_city: 'Mumbai',
      hq_state: 'MH',
      hq_country: 'India',
      hq_postal_code: '400001',
    };
    const leadB: ApolloLead = {
      ...leadA,
      organization_id: 'org-b',
      organization_name: 'Beta Shipping',
    };

    const fetchUrls: string[] = [];
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      fetchUrls.push(url);
      return Promise.resolve(
        new Response(JSON.stringify({ items: [], total: 0 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );
    });

    // Mount closed with leadA -> must not fetch
    const drawer = renderInteractive(ApolloDetailDrawer, {
      isOpen: false,
      lead: leadA,
      onClose: vi.fn(),
    });
    await flush();
    expect(fetchUrls.length).toBe(0);

    // Flip isOpen true on SAME leadA -> must fetch now because isOpen is in deps
    drawer.rerender({
      isOpen: true,
      lead: leadA,
      onClose: vi.fn(),
    });
    await flush();
    expect(fetchUrls.length).toBe(1);

    // Apply contacts filter & search
    const emailFilterBtn = findElements(
      drawer.getTree(),
      (el) => el.type === 'button' && extractText(el).trim() === 'Email'
    )[0];
    expect(emailFilterBtn).toBeDefined();
    emailFilterBtn.props.onClick();

    const searchInput = findElements(
      drawer.getTree(),
      (el) => el.type === 'input' && el.props.placeholder?.toLowerCase().includes('search')
    )[0];
    expect(searchInput).toBeDefined();
    searchInput.props.onChange({ target: { value: 'Director' } });

    // Switch to leadB -> contactsFilter and contactsSearch must reset
    drawer.rerender({
      isOpen: true,
      lead: leadB,
      onClose: vi.fn(),
    });
    await flush();

    const resetSearchInput = findElements(
      drawer.getTree(),
      (el) => el.type === 'input' && el.props.placeholder?.toLowerCase().includes('search')
    )[0];
    expect(resetSearchInput.props.value).toBe('');
    expect(fetchUrls[fetchUrls.length - 1]).not.toContain('has_email_only=true');
    drawer.unmount();
  });

  it('fetches Org B contacts when switching lead during whitespace-only or pre-debounce contactsSearch', async () => {
    const leadA: ApolloLead = {
      organization_id: 'org-a',
      organization_name: 'Alpha Cargo',
      domain: 'alphacargo.com',
      website_url: 'https://alphacargo.com',
      phone: '+91 98200 11111',
      employee_count: 100,
      revenue_usd: 1000000,
      founded_year: 2010,
      industry: 'logistics',
      specialties: 'Air freight',
      job_functions_json: null,
      linkedin_url: null,
      hq_city: 'Mumbai',
      hq_state: 'MH',
      hq_country: 'India',
      hq_postal_code: '400001',
    };
    const leadB: ApolloLead = {
      ...leadA,
      organization_id: 'org-b',
      organization_name: 'Beta Shipping',
    };
    const leadC: ApolloLead = {
      ...leadA,
      organization_id: 'org-c',
      organization_name: 'Gamma Logistics',
    };

    const fetchUrls: string[] = [];
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      fetchUrls.push(url);
      return Promise.resolve(
        new Response(JSON.stringify({ items: [], total: 0 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );
    });

    const drawer = renderInteractive(ApolloDetailDrawer, {
      isOpen: true,
      lead: leadA,
      onClose: vi.fn(),
    });
    await flush();
    expect(fetchUrls.length).toBe(1);

    // 1. Type whitespace-only search on Org A, then switch to Org B
    const searchInputA = findElements(
      drawer.getTree(),
      (el) => el.type === 'input' && el.props.placeholder?.toLowerCase().includes('search')
    )[0];
    searchInputA.props.onChange({ target: { value: '   ' } });

    drawer.rerender({
      isOpen: true,
      lead: leadB,
      onClose: vi.fn(),
    });
    await flush();

    expect(fetchUrls.some((u) => u.includes('/companies/org-b/contacts'))).toBe(true);

    // 2. Type 'alice' inside the 250ms debounce window on Org B, then immediately switch to Org C
    const searchInputB = findElements(
      drawer.getTree(),
      (el) => el.type === 'input' && el.props.placeholder?.toLowerCase().includes('search')
    )[0];
    searchInputB.props.onChange({ target: { value: 'alice' } });

    drawer.rerender({
      isOpen: true,
      lead: leadC,
      onClose: vi.fn(),
    });
    await flush();

    const orgCFetch = fetchUrls.find((u) => u.includes('/companies/org-c/contacts'));
    expect(orgCFetch).toBeDefined();
    expect(orgCFetch).not.toContain('search=alice');
    drawer.unmount();
  });

  it('ignores stale SalesApproachTimeline loadHistory response after entityId change or unmount', async () => {
    let resolveFirst!: (res: Response) => void;
    let callCount = 0;

    globalThis.fetch = vi.fn().mockImplementation(() => {
      callCount++;
      if (callCount === 1) {
        return new Promise<Response>((resolve) => {
          resolveFirst = resolve;
        });
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            entity_type: 'datamyne',
            entity_id: 'dm-new',
            company_name: 'New Co',
            current_status: 'Contacted',
            is_active_converted: false,
            logs: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );
    });

    const timeline = renderInteractive(SalesApproachTimeline, {
      entityType: 'datamyne',
      entityId: 'dm-old',
      companyName: 'Old Co',
      onOpenLogModal: vi.fn(),
    });

    // Switch entity before first request resolves
    timeline.rerender({
      entityType: 'datamyne',
      entityId: 'dm-new',
      companyName: 'New Co',
      onOpenLogModal: vi.fn(),
    });
    await flush();

    // Now resolve stale first request with 'Converted to Active'
    resolveFirst(
      new Response(
        JSON.stringify({
          entity_type: 'datamyne',
          entity_id: 'dm-old',
          company_name: 'Old Co',
          current_status: 'Converted to Active',
          is_active_converted: true,
          logs: [],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );
    await flush();

    // Must still display Contacted for dm-new, NOT Converted to Active from stale dm-old
    const badge = findElements(timeline.getTree(), (el) => el.type === SalesStatusBadge)[0];
    expect(badge).toBeDefined();
    expect(badge.props.status).toBe('Contacted');
    timeline.unmount();
  });

  it('removes no-op handlers from EmailRevealDialog in App.tsx and preserves mailto fallback', () => {
    const appSource = fs.readFileSync(path.resolve(__dirname, '../App.tsx'), 'utf8');
    const dialogMatch = appSource.match(/<EmailRevealDialog[\s\S]*?\/>/);
    expect(dialogMatch).not.toBeNull();
    expect(dialogMatch![0]).not.toContain('onCopy=');
    expect(dialogMatch![0]).not.toContain('onComposeEmail=');
    expect(dialogMatch![0]).not.toContain('onAddToSequence=');

    const sampleLead: Lead = {
      id: 'lead-1',
      name: 'Priya Menon',
      title: 'Head of Supply Chain',
      company: 'Apex Exports',
      companyLogo: '',
      industry: 'Logistics',
      status: 'NET NEW',
      location: 'Mumbai, India',
      email: 'priya@apexexports.com',
      phone: '+91 98200 12345',
      workPhone: '',
      employees: '250',
      revenue: '$10M',
      funding: 'Private',
      linkedin: '',
      createdAt: '2026-01-01T00:00:00Z',
    };

    const html = renderToString(
      <EmailRevealDialog isOpen={true} lead={sampleLead} onClose={vi.fn()} />
    );
    expect(html).not.toContain('Add to Sequence');
    expect(html).toContain('Compose Email');

    const dialog = renderInteractive(EmailRevealDialog, {
      isOpen: true,
      lead: sampleLead,
      onClose: vi.fn(),
    });
    const composeBtn = findElements(
      dialog.getTree(),
      (el) => el.type === 'button' && extractText(el).includes('Compose Email')
    )[0];
    expect(composeBtn).toBeDefined();
    composeBtn.props.onClick();
    expect((globalThis as any).window.location.href).toBe('mailto:priya%40apexexports.com');
    dialog.unmount();
  });

  it('builds tracker assign payload from currentUser, throttles bulk statuses, and caps selection maps', () => {
    const buildPayload = (AppModule as any).buildTrackerAssignPayload;
    expect(typeof buildPayload).toBe('function');

    const payload = buildPayload(
      {
        id: 'dm-100',
        company_name: 'Gujarat Organics Ltd',
        country: 'India',
        role: 'Exporter',
        transport_mode: 'Ocean',
        category: 'Chemicals',
        subcategory: 'Organic',
        contact_type: 'Email',
        phone: '+91 98111 22222',
        email: 'ops@gujaratorganics.in',
        tax_id: '123',
        city: 'Ahmedabad',
        address: 'GIDC',
        pin_code: '380001',
        directors: 'Ramesh Patel',
        trade_lanes: 'India-EU',
        top_hs_codes: '2901',
        total_shipments: 25,
        total_value_usd: 150000,
        total_weight_kg: 12000,
        website: '',
        linked_partners: '',
        latest_activity_date: '2026-10-01',
        dataset_type: 'valid',
      },
      {
        name: 'Sidhart Ji',
        email: 'sidhart@jfll.com',
        role: 'Sales Representative',
        token: 'tok',
      }
    );
    expect(payload.assigned_to).toBe('Sidhart Ji');
    expect(payload.assigned_to_email).toBe('sidhart@jfll.com');
    expect(payload.branch).toBe('Gujarat');
    expect(payload.assigned_by).toBe('Sidhart Ji');

    const shouldRefresh = (AppModule as any).shouldRefreshBulkStatus;
    expect(typeof shouldRefresh).toBe('function');
    const timestamps: Record<string, number> = {};
    expect(shouldRefresh(timestamps, 'datamyne', 1000, 60000)).toBe(true);
    timestamps.datamyne = 1000;
    expect(shouldRefresh(timestamps, 'datamyne', 5000, 60000)).toBe(false);
    expect(shouldRefresh(timestamps, 'datamyne', 62000, 60000)).toBe(true);

    const updateBoundedSelectionMap = (AppModule as any).updateBoundedSelectionMap;
    expect(typeof updateBoundedSelectionMap).toBe('function');
    const map = new Map<string, { id: string }>();
    const items = Array.from({ length: 12 }, (_, i) => ({ id: `id-${i}` }));
    updateBoundedSelectionMap(map, items, new Set(['id-0']), 5);
    expect(map.size).toBeLessThanOrEqual(5);
    expect(map.has('id-0')).toBe(true); // actively selected row preserved
  });
});
