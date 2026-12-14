import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderToString } from 'react-dom/server';
import { HOT_LEADS_DATA } from '@/data/hotLeadsData';
import {
  computeHotLeadsMetrics,
  exportHotLeadsCsv,
  exportHotLeadsSummaryReportCsv,
  fetchHotLeads,
  filterHotLeadsInMemory,
  formatInrCurrency,
  hasHotLeadContact,
} from '@/services/hotLeadsService';
import {
  clearCachedBulkStatuses,
  getCachedApproachLatestNote,
  getCachedApproachStatus,
  savePersistedBulkData,
} from '@/services/approachLogService';
import { HotLeadsView } from '@/components/hotLeads/HotLeadsView';
import { HotLeadDetailDrawer } from '@/components/hotLeads/HotLeadDetailDrawer';

describe('HotLeads Data & Service Suite', () => {
  it('computes accurate metrics matching the 59-account tax audit ledger (Rahat Cargo removed) with new taxonomy', () => {
    const metrics = computeHotLeadsMetrics(HOT_LEADS_DATA);
    expect(metrics.totalCount).toBe(59);
    expect(metrics.totalTurnover).toBe(468634460);

    // New labels & sub-splits
    expect(metrics.freshCount).toBe(37);
    expect(metrics.freshWithContactsCount).toBe(21);
    expect(metrics.freshWithoutContactsCount).toBe(16);

    expect(metrics.inactiveCount).toBe(8);
    expect(metrics.inactiveWithContactsCount).toBe(6);
    expect(metrics.inactiveWithoutContactsCount).toBe(2);

    expect(metrics.activeCount).toBe(14);
    expect(metrics.activeWithContactsCount).toBe(12);
    expect(metrics.activeWithoutContactsCount).toBe(2);

    expect(metrics.withContactsCount).toBe(39);
    expect(metrics.withoutContactsCount).toBe(20);

    // Backward compatibility aliases
    expect(metrics.prospectsCount).toBe(37);
    expect(metrics.reactivationsCount).toBe(8);
    expect(metrics.decisionMakersCount).toBe(39);
  });

  it('filters by new taxonomy segments and contact splits correctly', () => {
    // Fresh Data (37 total: 21 with contacts, 16 without)
    const fresh = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'fresh' });
    expect(fresh.totalRecords).toBe(37);

    const freshWithContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'fresh-with-contacts' });
    expect(freshWithContacts.totalRecords).toBe(21);
    expect(freshWithContacts.items.every((i) => i.apolloDecisionMaker && i.apolloDecisionMaker !== '-')).toBe(true);

    const freshWithoutContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'fresh-without-contacts' });
    expect(freshWithoutContacts.totalRecords).toBe(16);
    expect(freshWithoutContacts.items.every((i) => !i.apolloDecisionMaker || i.apolloDecisionMaker === '-')).toBe(true);

    // JFLL Inactive (8 total: 6 with contacts, 2 without)
    const inactive = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'inactive' });
    expect(inactive.totalRecords).toBe(8);

    const inactiveWithContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'inactive-with-contacts' });
    expect(inactiveWithContacts.totalRecords).toBe(6);

    const inactiveWithoutContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'inactive-without-contacts' });
    expect(inactiveWithoutContacts.totalRecords).toBe(2);

    // JFLL Active (14 total: 12 with contacts, 2 without)
    const active = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'active' });
    expect(active.totalRecords).toBe(14);

    const activeWithContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'active-with-contacts' });
    expect(activeWithContacts.totalRecords).toBe(12);

    const activeWithoutContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'active-without-contacts' });
    expect(activeWithoutContacts.totalRecords).toBe(2);

    // Overall With Contacts (39) and Without Contacts (20)
    const allWithContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'with-contacts' });
    expect(allWithContacts.totalRecords).toBe(39);

    const allWithoutContacts = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'without-contacts' });
    expect(allWithoutContacts.totalRecords).toBe(20);

    // Legacy segment aliases
    const legacyProspects = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'prospects' });
    expect(legacyProspects.totalRecords).toBe(37);

    const legacyReactivations = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'reactivations' });
    expect(legacyReactivations.totalRecords).toBe(8);

    const legacyDms = filterHotLeadsInMemory(HOT_LEADS_DATA, { segment: 'with-decision-makers' });
    expect(legacyDms.totalRecords).toBe(39);
  });

  it('searches by company name, GSTIN, and sales rep', () => {
    // Search by name
    const emoSearch = filterHotLeadsInMemory(HOT_LEADS_DATA, { q: 'EMO TRANS' });
    expect(emoSearch.totalRecords).toBe(1);
    expect(emoSearch.items[0].customerName).toContain('EMO TRANS');

    // Search by GSTIN
    const gstinSearch = filterHotLeadsInMemory(HOT_LEADS_DATA, { q: '06AAACR8724R2ZQ' });
    expect(gstinSearch.totalRecords).toBe(1);
    expect(gstinSearch.items[0].customerName).toBe('RICO AUTO INDUSTRIES LIMITED');

    // Search by sales rep
    const repSearch = filterHotLeadsInMemory(HOT_LEADS_DATA, { q: 'Narendra Gupta' });
    expect(repSearch.totalRecords).toBe(2);
  });

  it('formats INR turnover currency accurately', () => {
    expect(formatInrCurrency(61177562)).toBe('₹6.12 Cr');
    expect(formatInrCurrency(25898329)).toBe('₹2.59 Cr');
    expect(formatInrCurrency(2264791)).toBe('₹22.65 L');
    expect(formatInrCurrency(50000)).toBe('₹50,000');
    expect(formatInrCurrency(0)).toBe('₹0');
  });

  it('correctly classifies inactive records with phone or email as with-contacts (e.g. Linkers and Farthest)', () => {
    const linkers = HOT_LEADS_DATA.find((item) => item.srNo === 31);
    expect(linkers).toBeDefined();
    expect(linkers?.apolloDecisionMaker).toBe('-');
    expect(linkers?.phone).toBeTruthy();
    expect(linkers?.email).toBeTruthy();
    expect(hasHotLeadContact(linkers!)).toBe(true);

    const farthest = HOT_LEADS_DATA.find((item) => item.srNo === 34);
    expect(farthest).toBeDefined();
    expect(farthest?.apolloDecisionMaker).toBe('-');
    expect(farthest?.phone).toBeTruthy();
    expect(farthest?.email).toBeTruthy();
    expect(hasHotLeadContact(farthest!)).toBe(true);
  });

  it('supports multi-region filtering and scoped metrics across hubs', () => {
    // Delhi NCR returns 59 active enterprise records (Rahat Cargo removed)
    const delhiRes = filterHotLeadsInMemory(HOT_LEADS_DATA, { region: 'delhi' });
    expect(delhiRes.totalRecords).toBe(59);
    expect(delhiRes.items.every((i) => i.region === 'Delhi NCR')).toBe(true);
    expect(delhiRes.items.some((i) => i.customerName.includes('RAHAT CARGO'))).toBe(false);

    const delhiMetrics = computeHotLeadsMetrics(HOT_LEADS_DATA, 'delhi');
    expect(delhiMetrics.totalCount).toBe(59);
    expect(delhiMetrics.totalTurnover).toBe(468634460);
    expect(delhiMetrics.regionBreakdown?.delhi?.count).toBe(59);
    expect(delhiMetrics.regionBreakdown?.delhi?.turnover).toBe(468634460);

    // Consolidated 'all' returns all accounts
    const allRes = filterHotLeadsInMemory(HOT_LEADS_DATA, { region: 'all' });
    expect(allRes.totalRecords).toBe(59);

    // Upcoming hubs return empty list and zeroed metrics cleanly
    const mumbaiRes = filterHotLeadsInMemory(HOT_LEADS_DATA, { region: 'mumbai' });
    expect(mumbaiRes.totalRecords).toBe(0);
    expect(mumbaiRes.items).toEqual([]);

    const mumbaiMetrics = computeHotLeadsMetrics(HOT_LEADS_DATA, 'mumbai');
    expect(mumbaiMetrics.totalCount).toBe(0);
    expect(mumbaiMetrics.totalTurnover).toBe(0);
  });
});

describe('HotLeadsView & HotLeadDetailDrawer UI Components', () => {
  it('renders HotLeadsView with updated labels: JFLL Active | JFLL Inactive | Fresh Data split by Contacts and JLL table format', () => {
    const html = renderToString(
      <HotLeadsView />
    );

    expect(html).toContain('Hot High-Turnover Leads');
    expect(html).toContain('59 Enterprise Accounts');
    expect(html).toContain('Verified Monthly');

    // Updated Category Metrics
    expect(html).toContain('JFLL Active');
    expect(html).toContain('JFLL Inactive');
    expect(html).toContain('Fresh Data');
    expect(html).toContain('Contact Coverage');

    // Segment tabs & sub-splits
    expect(html).toContain('All Accounts (59)');
    expect(html).toContain('JFLL Active (14)');
    expect(html).toContain('JFLL Inactive (8)');
    expect(html).toContain('Fresh Data (37)');
    expect(html).toContain('With Contacts (39)');
    expect(html).toContain('Without Contacts (20)');

    // Table headers adopting JLL format with Region / Hub column
    expect(html).toContain('Company Name');
    expect(html).toContain('Region / Hub');
    expect(html).toContain('Monthly');
    expect(html).toContain('Status');
    expect(html).toContain('Contact Person');
    expect(html).toContain('Phone Number');
    expect(html).toContain('Email');
    expect(html).toContain('Action');

    // Region pill in table row
    expect(html).toContain('Delhi NCR');

    // Sourcing hub selector keeps only Delhi NCR button
    expect(html).toContain('Sourcing Hub:');
    expect(html).toContain('Delhi NCR');
    expect(html).not.toContain('All Regions');
    expect(html).not.toContain('Mumbai &amp; Western');
    expect(html).not.toContain('Gujarat Corridor');
    expect(html).not.toContain('South India');
    expect(html).not.toContain('Kolkata &amp; Eastern');

    // Sample company rendered with decision maker and direct contact
    expect(html).toContain('EMO TRANS LOGISTICS INDIA PRIVATE LIMITED)');
    expect(html).toContain('₹6.12 Cr');
    expect(html).toContain('Sven Frigger');
    expect(html).toContain('Director - Export Compliance');
    expect(html).toContain('sven.frigger@emotrans.com');

    // Active customer with phone and email rendered
    expect(html).toContain('BROWN BULL LOGISTICS PRIVATE LIMITED');
    expect(html).toContain('8657554591');
    expect(html).toContain('kambroggio@brownintegratedlogistics.com');
  });

  it('renders HotLeadDetailDrawer with updated labels and contact badges when open', () => {
    const sampleLead = HOT_LEADS_DATA[0]; // EMO TRANS (Fresh Data with Contacts)
    const html = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={sampleLead}
        onClose={() => {}}
      />
    );

    expect(html).toContain(sampleLead.customerName);
    expect(html).toContain(sampleLead.gstin);
    expect(html).toContain('Fresh Data');
    expect(html).toContain('With Contacts');
    expect(html).toContain('Audited Tax Invoice Turnover');
    expect(html).toContain('₹6.12 Cr');
    expect(html).toContain('JFLL CRM Relationship');
    expect(html).toContain('Apollo Freight Intelligence');
    expect(html).toContain(sampleLead.apolloDecisionMaker);
    expect(html).toContain(sampleLead.decisionMakerTitle);
    expect(html).toContain('Generate Client Report');
    expect(html).toContain('Find in Apollo');

    // Modern Web / Accessibility standards
    expect(html).toContain('overscroll-contain');
    expect(html).toContain('h-[100svh] max-h-[100svh]');
    expect(html).toContain('role="status" aria-live="polite" class="sr-only"');
  });

  it('renders HotLeadDetailDrawer with Generate Client Report action button', () => {
    const sampleLead = HOT_LEADS_DATA[0];
    const html = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={sampleLead}
        onClose={() => {}}
        onNavigateToReport={() => {}}
      />
    );
    expect(html).toContain('Generate Client Report');
  });

  it('renders nothing when HotLeadDetailDrawer is closed or lead is null', () => {
    const htmlClosed = renderToString(
      <HotLeadDetailDrawer
        isOpen={false}
        lead={HOT_LEADS_DATA[0]}
        onClose={() => {}}
      />
    );
    expect(htmlClosed).toBe('');

    const htmlNull = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={null}
        onClose={() => {}}
      />
    );
    expect(htmlNull).toBe('');
  });

  it('renders flexible layout controls with Maximize Table toggle and sticky headers', () => {
    const html = renderToString(<HotLeadsView />);

    // Maximize Table toggle button
    expect(html).toContain('aria-label="Maximize table vertical space"');
    expect(html).toContain('Maximize Table');

    // Flexible layout and sticky headers
    expect(html).toContain('overflow-hidden');
    expect(html).toContain('overflow-auto flex-1 min-h-0');
    expect(html).toContain('sticky top-0 z-10');
  });

  it('renders scheduled ingestion pipeline preview for upcoming regional hubs', () => {
    const html = renderToString(<HotLeadsView initialRegion="mumbai" />);

    expect(html).toContain('Mumbai &amp; Western Sourcing Hub');
    expect(html).toContain('Scheduled Ingestion: Q1 Ingestion');
    expect(html).toContain('Target Trade Gateways &amp; Logistics Hubs:');
    expect(html).toContain('JNPT (Nhava Sheva Ocean Port)');
    expect(html).toContain('BOM (Chhatrapati Shivaji Maharaj Air Cargo)');
    expect(html).toContain('View Delhi NCR Accounts (59 Active)');
    expect(html).toContain('View All Regions');
  });

  it('renders region badge in HotLeadDetailDrawer', () => {
    const sampleLead = HOT_LEADS_DATA[0];
    const html = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={sampleLead}
        onClose={() => {}}
      />
    );
    expect(html).toContain('Delhi NCR');
  });

  it('renders inline contact editing triggers: Add Phone button for missing contacts and Edit buttons in table and drawer', () => {
    const html = renderToString(<HotLeadsView />);

    // Add Phone button for accounts with missing phone numbers
    expect(html).toContain('Add Phone');
    expect(html).toContain('Add missing contact number (persists to DB)');

    // Add Contact button for missing contact persons
    expect(html).toContain('Add Contact');

    // Add Email button for missing emails
    expect(html).toContain('Add Email');

    // Drawer renders Edit Contacts button for coordinator database persistence
    const sampleLead = HOT_LEADS_DATA[0];
    const drawerHtml = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={sampleLead}
        onClose={() => {}}
      />
    );
    expect(drawerHtml).toContain('Edit Contacts');
    expect(drawerHtml).toContain('Edit contact details (persists directly to database)');
  });

  it('updateHotLeadContact throws descriptive error on API failure instead of silently failing', async () => {
    const { updateHotLeadContact } = await import('@/services/hotLeadsService');
    const originalFetch = globalThis.fetch;

    try {
      globalThis.fetch = async () =>
        new Response('Internal Server Error', {
          status: 500,
          headers: { 'Content-Type': 'text/plain' },
        });

      await expect(
        updateHotLeadContact(1, { phone: '+91 99999 88888' })
      ).rejects.toThrow('Failed to update hot lead contact (HTTP 500)');
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('updateHotLeadContact updates in-memory record and dispatches update event on success', async () => {
    const { updateHotLeadContact } = await import('@/services/hotLeadsService');
    const originalFetch = globalThis.fetch;

    try {
      const mockResponse = {
        success: true,
        sr_no: 1,
        phone: '+91 98765 00000',
        contact_person: 'Updated Person',
        email: 'person@test.com',
        notes: 'Test note',
        updated_at: '2026-11-30T10:00:00Z',
        updated_by: 'Deepak Naidu',
        message: 'Saved',
      };

      globalThis.fetch = async () =>
        new Response(JSON.stringify(mockResponse), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });

      const res = await updateHotLeadContact(1, {
        phone: '+91 98765 00000',
        contactPerson: 'Updated Person',
        email: 'person@test.com',
      });

      expect(res.success).toBe(true);
      expect(res.phone).toBe('+91 98765 00000');
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('exports Hot Leads full CSV and Summary Report CSV with Sales Log status, notes, and formula sanitization', async () => {
    const sampleLead = {
      ...HOT_LEADS_DATA[0],
      customerName: '=CMD|calc',
    };

    const fullBlob = exportHotLeadsCsv([sampleLead], {
      statusMap: { [String(sampleLead.srNo)]: 'In Progress' },
      notesMap: { [String(sampleLead.srNo)]: 'Shared air + sea tariff matrix' },
    });
    const fullCsv = await fullBlob.text();
    expect(fullCsv).toContain('Sr. No,Customer Name,GSTIN');
    expect(fullCsv).toContain('Sales Status,Latest Sales Note');
    expect(fullCsv).toContain(`"'=CMD|calc"`);
    expect(fullCsv).toContain('In Progress');
    expect(fullCsv).toContain('Shared air + sea tariff matrix');

    const summaryBlob = exportHotLeadsSummaryReportCsv([HOT_LEADS_DATA[0]], {
      statusMap: { [String(HOT_LEADS_DATA[0].srNo)]: 'Report Sent' },
      notesMap: { [String(HOT_LEADS_DATA[0].srNo)]: 'Sent lane comparison deck' },
    });
    const summaryCsv = await summaryBlob.text();
    expect(summaryCsv).toContain('Customer Name & GSTIN,Region & Segment,Turnover & Sales Rep,Sales Status,Additional Note');
    expect(summaryCsv).toContain('Report Sent');
    expect(summaryCsv).toContain('Sent lane comparison deck');

    // Verify approachLogService persistence fallback when localStorage is available
    const memStore: Record<string, string> = {};
    const prevStorage = (globalThis as { localStorage?: Storage }).localStorage;
    Object.defineProperty(globalThis, 'localStorage', {
      configurable: true,
      value: {
        getItem: (k: string) => memStore[k] ?? null,
        setItem: (k: string, v: string) => {
          memStore[k] = v;
        },
        removeItem: (k: string) => {
          delete memStore[k];
        },
      },
    });
    try {
      clearCachedBulkStatuses();
      savePersistedBulkData('hot_leads', {
        statuses: { '1': 'In Progress' },
        notes: { '1': 'Shared air + sea tariff matrix' },
        company_statuses: {},
        company_notes: {},
      });
      expect(getCachedApproachStatus('hot_leads', '1')).toBe('In Progress');
      expect(getCachedApproachLatestNote('hot_leads', '1')).toBe('Shared air + sea tariff matrix');
    } finally {
      clearCachedBulkStatuses();
      if (prevStorage === undefined) {
        delete (globalThis as { localStorage?: Storage }).localStorage;
      } else {
        Object.defineProperty(globalThis, 'localStorage', {
          configurable: true,
          value: prevStorage,
        });
      }
    }
  });

  it('renders Sales Log controls and Export Sheet Action Bar in HotLeadsView and HotLeadDetailDrawer with Viewer guardrails', () => {
    const commercialHtml = renderToString(
      <HotLeadsView
        onLogApproach={() => {}}
        currentUser={{
          email: 'snehal.birje@jfll.com',
          name: 'Snehal Birje',
          role: 'Commercial',
          token: 'test-token',
        }}
      />
    );
    expect(commercialHtml).toContain('Sales Status');
    expect(commercialHtml).toContain('Select all (59)');
    expect(commercialHtml).toContain('Summary Report');
    expect(commercialHtml).toContain('Export Sheet (59)');
    expect(commercialHtml).toContain('Log Sales Activity');

    const viewerHtml = renderToString(
      <HotLeadsView
        onLogApproach={() => {}}
        currentUser={{
          email: 'viewer@jfll.com',
          name: 'Viewer User',
          role: 'Viewer',
          token: 'test-token',
        }}
      />
    );
    expect(viewerHtml).toContain('Viewer Mode: Read-Only');
    expect(viewerHtml).not.toContain('Export Sheet');
    expect(viewerHtml).not.toContain('Log Sales Activity');

    const sampleLead = HOT_LEADS_DATA[0];
    const drawerHtml = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={sampleLead}
        onClose={() => {}}
        onLogApproach={() => {}}
        currentUser={{
          email: 'snehal.birje@jfll.com',
          name: 'Snehal Birje',
          role: 'Commercial',
          token: 'test-token',
        }}
      />
    );
    expect(drawerHtml).toContain('Funnel Status:');
    expect(drawerHtml).toContain('Activity Timeline');
    expect(drawerHtml).toContain('Log Approach');
    expect(drawerHtml).toContain('Log Sales Activity');

    const unsafeViewerDrawerHtml = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={{ ...sampleLead, linkedinProfile: 'javascript:alert(1)' }}
        onClose={() => {}}
        onLogApproach={() => {}}
        currentUser={{
          email: 'viewer@jfll.com',
          name: 'Viewer User',
          role: 'viewer',
          token: 'test-token',
        }}
      />
    );
    expect(unsafeViewerDrawerHtml).not.toContain('Edit Contacts');
    expect(unsafeViewerDrawerHtml).not.toContain('javascript:alert(1)');
    expect(unsafeViewerDrawerHtml).not.toContain('Log Sales Activity');
  });

  it('renders Assign & Track button in HotLeadDetailDrawer for non-viewer when onAssignToTracker is provided', () => {
    const testLead = HOT_LEADS_DATA[0];
    const assignHtml = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={testLead}
        onClose={() => {}}
        onAssignToTracker={() => {}}
        currentUser={{
          email: 'deepak@jfll.com',
          name: 'Deepak',
          role: 'Root Admin',
          token: 'admin-token',
        }}
      />
    );
    expect(assignHtml).toContain('Assign &amp; Track');

    const viewerAssignHtml = renderToString(
      <HotLeadDetailDrawer
        isOpen={true}
        lead={testLead}
        onClose={() => {}}
        onAssignToTracker={() => {}}
        currentUser={{
          email: 'viewer@jfll.com',
          name: 'Viewer User',
          role: 'viewer',
          token: 'viewer-token',
        }}
      />
    );
    expect(viewerAssignHtml).not.toContain('Assign &amp; Track');
  });
});

describe('Task 9: HotLeadsView Debounce, AbortController & Pagination Suite', () => {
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
      } finally {
        isRendering = false;
        reactInternals.ReactCurrentDispatcher.current = prevDispatcher;
      }
      const effects = [...pendingEffects];
      pendingEffects = [];
      for (const item of effects) {
        if (cleanups[item.idx]) cleanups[item.idx]!();
        cleanups[item.idx] = item.effect();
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
      unmount: () => {
        cleanups.forEach((c) => {
          if (typeof c === 'function') c();
        });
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

  const originalWindow = (globalThis as any).window;
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vi.useFakeTimers();
    (globalThis as any).window = {
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    };
  });

  afterEach(() => {
    vi.useRealTimers();
    globalThis.fetch = originalFetch;
    (globalThis as any).window = originalWindow;
  });

  it('fetchHotLeads forwards signal/page/pageSize and rethrows AbortError instead of falling back', async () => {
    const controller = new AbortController();
    let capturedUrl = '';
    let capturedSignal: AbortSignal | undefined;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      capturedUrl = url;
      capturedSignal = init?.signal as AbortSignal | undefined;
      controller.abort();
      const abortErr = new Error('The operation was aborted');
      abortErr.name = 'AbortError';
      return Promise.reject(abortErr);
    });

    await expect(
      fetchHotLeads({ q: 'RICO', page: 2, pageSize: 25, signal: controller.signal } as any)
    ).rejects.toThrow();

    expect(capturedUrl).toContain('page=2');
    expect(capturedUrl).toContain('page_size=25');
    expect(capturedSignal).toBe(controller.signal);
  });

  const flushMicrotasks = async () => {
    for (let i = 0; i < 12; i++) {
      await Promise.resolve();
    }
  };

  it('debounces searchQuery by 300ms, aborts prior request, and ignores out-of-order responses', async () => {
    type Deferred = { resolve: (r: Response) => void; signal?: AbortSignal; url: string };
    const requests: Deferred[] = [];

    const makeApiPayload = (name: string) => ({
      page: 1,
      page_size: 100,
      total_records: 1,
      data: [
        {
          sr_no: name === 'NEW_CO' ? 999 : 888,
          gstin: '07AAAAA0000A1Z5',
          customer_name: name,
          taxable_turnover_inr: 50000000,
          jfll_crm_status: 'Fresh Data',
          jfll_sales_rep: 'Edward',
          jfll_contact_person: '-',
          jfll_direct_phone: '-',
          jfll_direct_email: '-',
          datamyne_trade_activity: '-',
          apollo_matched_entity: '-',
          apollo_corporate_domain: '-',
          apollo_employees: '-',
          apollo_decision_maker: '-',
          decision_maker_title: '-',
          decision_maker_direct_email: '-',
          email_status: '-',
          linkedin_profile: '-',
        },
      ],
      metrics: { total_count: 1, total_turnover: 50000000, fresh_count: 1 },
    });

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      return new Promise<Response>((resolve) => {
        requests.push({ resolve, signal: init?.signal as AbortSignal | undefined, url });
      });
    });

    const view = renderInteractive(HotLeadsView, {});
    expect(requests.length).toBe(1); // initial load

    // Resolve initial request cleanly
    requests[0].resolve(
      new Response(JSON.stringify(makeApiPayload('INITIAL_CO')), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    await flushMicrotasks();

    const searchInput = findElements(
      view.getTree(),
      (el) => el.type === 'input' && el.props.placeholder?.includes('Search company')
    )[0];
    expect(searchInput).toBeDefined();

    // Type query 1 -> must NOT fire immediately (300ms debounce)
    searchInput.props.onChange({ target: { value: 'stale_query' } });
    expect(requests.length).toBe(1);

    vi.advanceTimersByTime(299);
    expect(requests.length).toBe(1);

    vi.advanceTimersByTime(1);
    expect(requests.length).toBe(2);
    const staleReq = requests[1];
    expect(staleReq.url).toContain('search=stale_query');

    // Type query 2 before query 1 finishes
    const searchInput2 = findElements(
      view.getTree(),
      (el) => el.type === 'input' && el.props.placeholder?.includes('Search company')
    )[0];
    searchInput2.props.onChange({ target: { value: 'fresh_query' } });
    vi.advanceTimersByTime(300);

    expect(requests.length).toBe(3);
    expect(staleReq.signal?.aborted).toBe(true);
    const freshReq = requests[2];
    expect(freshReq.url).toContain('search=fresh_query');

    // Resolve fresh request first
    freshReq.resolve(
      new Response(JSON.stringify(makeApiPayload('NEW_CO')), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    await flushMicrotasks();

    // Now resolve stale request late -> must NOT overwrite NEW_CO
    staleReq.resolve(
      new Response(JSON.stringify(makeApiPayload('STALE_CO')), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    await flushMicrotasks();

    const tableText = extractText(view.getTree());
    expect(tableText).toContain('NEW_CO');
    expect(tableText).not.toContain('STALE_CO');
    view.unmount();
  });

  it('displays pagination indicator and controls when totalRecords exceeds pageSize', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      const parsed = new URL(url, 'http://localhost');
      const page = Number(parsed.searchParams.get('page') || '1');
      return Promise.resolve(
        new Response(
          JSON.stringify({
            page,
            page_size: 25,
            total_records: 60,
            total_pages: 3,
            has_next: page < 3,
            data: HOT_LEADS_DATA.slice((page - 1) * 25, page * 25).map((l) => ({
              sr_no: l.srNo,
              gstin: l.gstin,
              customer_name: l.customerName,
              taxable_turnover_inr: l.taxableTurnover,
              jfll_crm_status: l.crmStatus,
              jfll_sales_rep: l.salesRep,
              jfll_contact_person: l.contactPerson,
              jfll_direct_phone: l.phone,
              jfll_direct_email: l.email,
              datamyne_trade_activity: l.datamyneTradeActivity,
              apollo_matched_entity: l.apolloMatchedEntity,
              apollo_corporate_domain: l.apolloDomain,
              apollo_employees: l.apolloEmployees,
              apollo_decision_maker: l.apolloDecisionMaker,
              decision_maker_title: l.decisionMakerTitle,
              decision_maker_direct_email: l.decisionMakerEmail,
              email_status: l.emailStatus,
              linkedin_profile: l.linkedinProfile,
            })),
            metrics: { total_count: 60, total_turnover: 476606748, fresh_count: 38, active_count: 14, inactive_count: 8, with_contacts_count: 39 },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );
    });

    const view = renderInteractive(HotLeadsView, {});
    await flushMicrotasks();

    const text = extractText(view.getTree()).replace(/\s+/g, ' ');
    expect(text).toContain('1–25 of 60');
    const nextBtn = findElements(
      view.getTree(),
      (el) => el.type === 'button' && el.props['aria-label'] === 'Next hot leads page'
    )[0];
    expect(nextBtn).toBeDefined();
    expect(nextBtn.props.disabled).toBe(false);

    nextBtn.props.onClick();
    await flushMicrotasks();

    const page2Text = extractText(view.getTree()).replace(/\s+/g, ' ');
    expect(page2Text).toContain('26–50 of 60');
    view.unmount();
  });
});
