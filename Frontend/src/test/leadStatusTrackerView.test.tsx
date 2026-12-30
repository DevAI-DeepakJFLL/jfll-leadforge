import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderToString } from 'react-dom/server';
import {
  LeadStatusTrackerView,
  LeadTrackerFilterSidebar,
  LeadTrackerTable,
  LeadTrackerPipelineTable,
  LeadTrackerDrawer,
  QuickAddLeadModal,
  renderReportRecipientBranchFields,
  getStatusStyle,
} from '@/components/tracker';
import { LogApproachModal } from '@/components/approach/LogApproachModal';
import { ToastProvider } from '@/components/ui';
import {
  exportTrackedLeadsCsv,
  filterTrackedLeadsInMemory,
  computeTrackerKPIsInMemory,
  resolvePipelineSummary,
  resetTrackerLocalCache,
  seedTrackerLocalCacheForTesting,
} from '@/services/leadTrackerService';
import { MOCK_TRACKER_STARTER_LEADS } from '@/test/fixtures/leadTrackerFixtures';
import {
  getAssigneesForReportBranch,
  JET_FREIGHT_REPORT_BRANCHES,
  JET_FREIGHT_REPORT_DIRECTORY,
  LeadTrackerItem,
  resolveReportBranchForAssignee,
  resolveUniqueAssigneeForBranch,
  splitReportBranch,
  splitReportRecipient,
} from '@/types/leadTracker';

describe('Lead Status Tracker (Phase 2) Component Suite', () => {
  beforeEach(() => {
    resetTrackerLocalCache();
    seedTrackerLocalCacheForTesting(MOCK_TRACKER_STARTER_LEADS);
    vi.restoreAllMocks();
  });

  describe('LeadTrackerTable Component', () => {
    const mockLeads: LeadTrackerItem[] = [
      {
        id: 'trk_test_001',
        company_name: 'Royal Arc Steels',
        contact_person: 'Trith Amrania',
        contact_phone: '+91 98200 11223',
        contact_email: 'trith@royalarc.com',
        branch: 'Mumbai',
        assigned_to: 'Edward',
        assigned_to_email: 'edward@jfll.com',
        assigned_by: 'Tyra Theknath',
        assigned_date: '2026-07-29',
        status: 'Quoted',
        transport_mode: 'Ocean FCL',
        routing_type: 'Freehand',
        feedback_notes: 'Competitive rate required for 25 containers per month',
        next_followup_date: '2026-08-16',
        next_action: 'Send revised quotation with volume discount',
        linked_entity_type: 'custom',
        linked_entity_id: null,
        history: [],
        created_at: '2026-07-29T10:00:00Z',
        updated_at: '2026-07-29T10:00:00Z',
      },
      {
        id: 'trk_test_002',
        company_name: 'TITAN LABORATORIES PVT LTD',
        contact_person: 'Sanjay Gupta',
        contact_phone: '+91 98333 44556',
        contact_email: 'sanjay@titanlab.com',
        branch: 'Mumbai',
        assigned_to: 'Tasneem',
        assigned_to_email: 'tasneem@jfll.com',
        assigned_by: 'Tyra Theknath',
        assigned_date: '2026-03-09',
        status: 'Contacted',
        transport_mode: 'Air Freight',
        routing_type: 'Nominated',
        feedback_notes: 'Most shipments are nominated by overseas consignee',
        next_followup_date: '2026-09-18',
        next_action: 'Connect overseas branch to pitch European consignee',
        linked_entity_type: 'datamyne',
        linked_entity_id: 'dm_titan_01',
        history: [],
        created_at: '2026-03-09T10:00:00Z',
        updated_at: '2026-03-09T10:00:00Z',
      },
    ];

    it('renders sticky header with all designated columns', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          onSelectLead={vi.fn()}
        />
      );

      expect(html).toContain('Company Name');
      expect(html).toContain('Country');
      expect(html).toContain('Rep &amp; Branch');
      expect(html).toContain('<span>Mode</span>');
      expect(html).not.toContain('Mode &amp; Routing');
      expect(html).not.toContain('Contact Person');
      expect(html).toContain('Status');
      expect(html).toContain('Report Sent To');
      expect(html).toContain('Report Sent Branch');
      expect(html).toContain('Follow-up &amp; Cadence');
      expect(html).toContain('Actions');
    });

    it('renders company rows with entity badges and transport mode without routing or contact column', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          onSelectLead={vi.fn()}
        />
      );

      // Company 1
      expect(html).toContain('Royal Arc Steels');
      expect(html).toContain('Custom');
      expect(html).toContain('Edward');
      expect(html).toContain('Mumbai');
      expect(html).toContain('Ocean FCL');
      expect(html).not.toContain('Freehand');
      expect(html).not.toContain('Trith Amrania');
      expect(html).toContain('Send revised quotation with volume discount');

      // Company 2
      expect(html).toContain('TITAN LABORATORIES PVT LTD');
      expect(html).toContain('Datamyne');
      expect(html).toContain('Tasneem');
      expect(html).toContain('Air Freight');
      expect(html).not.toContain('Nominated');
      expect(html).not.toContain('Sanjay Gupta');
    });

    it('renders overdue badge in red when followup date is prior to today', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          onSelectLead={vi.fn()}
          todayStr="2026-09-15"
        />
      );

      // Royal Arc followup is 2026-08-16 (< 2026-09-15 -> Overdue)
      expect(html).toContain('Overdue');
      expect(html).toContain('bg-rose-50');
      expect(html).toContain('text-rose-700');
    });

    it('renders scheduled upcoming badge in neutral slate when followup is in future', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          onSelectLead={vi.fn()}
          todayStr="2026-09-15"
        />
      );

      // Titan Laboratories followup is 2026-09-18 (> 2026-09-15 -> Upcoming)
      expect(html).toContain('18 Sep 2026');
      expect(html).toContain('bg-slate-50');
    });

    it('renders inline status switcher with all 9 freight statuses', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          onSelectLead={vi.fn()}
        />
      );

      expect(html).toContain('value="Assigned"');
      expect(html).toContain('value="Contacted"');
      expect(html).toContain('value="Meeting Scheduled"');
      expect(html).toContain('value="Quoted"');
      expect(html).toContain('value="Feedback Received"');
      expect(html).toContain('value="Trial Shipment"');
      expect(html).toContain('value="Won"');
      expect(html).toContain('value="On Hold"');
      expect(html).toContain('value="Closed / Lost"');
    });

    it('renders detail action button on each row', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          onSelectLead={vi.fn()}
        />
      );

      expect(html).toContain('aria-label="Open lead details for Royal Arc Steels"');
    });

    it('renders empty state when leads array is empty', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={[]}
          onSelectLead={vi.fn()}
        />
      );

      expect(html).toContain('No tracked leads match criteria');
      expect(html).toContain('Try clearing your branch, rep, or status filters');
    });

    it('renders loading skeleton when isLoading is true', () => {
      const html = renderToString(
        <LeadTrackerTable
          leads={mockLeads}
          isLoading={true}
          onSelectLead={vi.fn()}
        />
      );

      expect(html).toContain('animate-pulse');
      expect(html).not.toContain('Royal Arc Steels');
    });
  });

  describe('LeadTrackerDrawer Component', () => {
    const mockLead: LeadTrackerItem = {
      id: 'trk_titan_001',
      company_name: 'TITAN LABORATORIES PVT LTD',
      contact_person: 'Sanjay Gupta',
      contact_phone: '+91 98333 44556',
      contact_email: 'sanjay@titanlab.com',
      branch: 'Mumbai',
      assigned_to: 'Tasneem',
      assigned_to_email: 'tasneem@jfll.com',
      assigned_by: 'Tyra Theknath',
      assigned_date: '2026-03-09',
      status: 'Contacted',
      transport_mode: 'Air Freight',
      routing_type: 'Nominated',
      feedback_notes: 'Consignee nominates forwarders for air cargo.',
      next_followup_date: '2026-09-18',
      next_action: 'Arrange conference with overseas agent.',
      linked_entity_type: 'datamyne',
      linked_entity_id: 'dm_titan_01',
      history: [
        {
          id: 'log_001',
          timestamp: '2026-03-09T10:00:00Z',
          author_name: 'Tyra Theknath',
          author_email: 'tyra@jfll.com',
          action: 'Initial Assignment',
          notes: 'Assigned to Tasneem from Datamyne export intelligence.',
        },
        {
          id: 'log_002',
          timestamp: '2026-03-10T14:30:00Z',
          author_name: 'Tasneem',
          author_email: 'tasneem@jfll.com',
          action: 'Called customer',
          notes: 'Spoke to Sanjay Gupta. Confirmed nominated routing.',
        },
      ],
      created_at: '2026-03-09T10:00:00Z',
      updated_at: '2026-03-10T14:30:00Z',
    };

    it('returns null when isOpen is false', () => {
      const html = renderToString(
        <LeadTrackerDrawer
          isOpen={false}
          lead={mockLead}
          onClose={vi.fn()}
        />
      );

      expect(html).toBe('');
    });

    it('renders edit mode with company details, assigned rep, branch, and status', () => {
      const html = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={mockLead}
          mode="edit"
          onClose={vi.fn()}
        />
      );

      expect(html).toContain('role="dialog"');
      expect(html).toContain('TITAN LABORATORIES PVT LTD');
      expect(html).toContain('ID: trk_titan_001');
      expect(html).toContain('Source: datamyne');
      expect(html).toContain('Snehal Birje (Mumbai Branch)');
      expect(html).toContain('Save Details');
    });

    it('renders Rate & Quotation Horizon panel with quote date, rate validity, and target shipment inputs', () => {
      const mockLeadWithHorizon: LeadTrackerItem = {
        ...mockLead,
        quote_date: '2026-09-01',
        rate_validity_date: '2026-09-25',
        target_shipment_date: '2026-10-10',
      };

      const html = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={mockLeadWithHorizon}
          mode="edit"
          onClose={vi.fn()}
        />
      );

      expect(html).toContain('Rate &amp; Quotation Horizon');
      expect(html).toContain('id="drawer-quote-date"');
      expect(html).toContain('value="2026-09-01"');
      expect(html).toContain('id="drawer-rate-validity"');
      expect(html).toContain('value="2026-09-25"');
      expect(html).toContain('id="drawer-target-shipment"');
      expect(html).toContain('value="2026-10-10"');
    });

    it('renders Quick Touchpoint Logger with actions, textarea, and submit button', () => {
      const html = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={mockLead}
          mode="edit"
          onClose={vi.fn()}
        />
      );

      expect(html).toContain('Quick Touchpoint Logger');
      expect(html).toContain('Interaction Type');
      expect(html).toContain('Called customer');
      expect(html).toContain('Held meeting');
      expect(html).toContain('Sent quote');
      expect(html).toContain('Left voicemail');
      expect(html).toContain('Sent WhatsApp');
      expect(html).toContain('Log Touchpoint');
    });

    it('renders Chronological History Timeline with all past interactions and author names', () => {
      const html = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={mockLead}
          mode="edit"
          onClose={vi.fn()}
        />
      );

      expect(html).toContain('Touchpoint &amp; Interaction History');
      expect(html).toContain('2 events');
      expect(html).toContain('Initial Assignment');
      expect(html).toContain('Tyra Theknath');
      expect(html).toContain('Assigned to Tasneem from Datamyne export intelligence.');
      expect(html).toContain('Called customer');
      expect(html).toContain('Tasneem');
      expect(html).toContain('Spoke to Sanjay Gupta. Confirmed nominated routing.');
    });

    it('renders Create mode with blank fields and Add New Tracked Lead header', () => {
      const html = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={null}
          mode="create"
          onClose={vi.fn()}
        />
      );

      expect(html).toContain('Add New Tracked Lead');
      expect(html).toContain('Assign to Freight Sales Coordinator');
      expect(html).toContain('Create Tracked Lead');
      expect(html).not.toContain('Quick Touchpoint Logger');
    });
  });

  describe('LeadStatusTrackerView Component Suite', () => {
    it('renders executive header with inline lead count and omits redundant summary KPI ribbon', () => {
      const html = renderToString(<LeadStatusTrackerView />);

      expect(html).toContain('Lead Status Tracker');
      expect(html).toContain('Executive Sales Command');
      expect(html).not.toContain('Tyra &amp; Deepak Master View');
      expect(html).toContain('Showing');

      // Low-value redundant KPI ribbon removed
      expect(html).not.toContain('Total Tracked:');
      expect(html).not.toContain('Active Pipeline:');
      expect(html).not.toContain('Rates Quoted:');
      expect(html).not.toContain('Won Deals:');
      expect(html).not.toContain('Overdue Follow-ups:');
    });

    it('omits low-value Branch Office, Transport Mode, and Routing Control sidebar filters', () => {
      const html = renderToString(<LeadStatusTrackerView />);

      expect(html).not.toContain('Branch Office');
      expect(html).not.toContain('Transport Mode');
      expect(html).not.toContain('Routing Control');
      expect(html).toContain('Pipeline Stage');
      expect(html).toContain('Report Generated');
      expect(html).not.toContain('Trial Shipment');
    });

    it('renders Sales Coordinator dropdown with all designated team members', () => {
      const html = renderToString(<LeadStatusTrackerView />);

      expect(html).toContain('All Coordinators');
      expect(html).toContain('Snehal Birje (Mumbai Branch)');
      expect(html).toContain('Akash Dhara (Mumbai Branch)');
      expect(html).toContain('Deepak Naidu (Mumbai Branch)');
      expect(html).toContain('Tyra Theknath (Mumbai Branch)');
    });

    it('renders Pipeline Stage dropdown, Source Type filter, and Search input without Urgency filter', () => {
      const html = renderToString(<LeadStatusTrackerView />);

      expect(html).toContain('Pipeline Stage');
      expect(html).toContain('All Stages');
      expect(html).not.toContain('Urgency Filter');
      expect(html).not.toContain('Overdue Only');
      expect(html).toContain('Source Type');
      expect(html).toContain('Search Lead / Shipper');
      expect(html).toContain('Add Lead');
    });

    it('renders dedicated scope tabs (All Leads, Direct Entries, Added by Me when user is present)', () => {
      const anonHtml = renderToString(<LeadStatusTrackerView />);
      expect(anonHtml).toContain('data-testid="scope-tab-all"');
      expect(anonHtml).toContain('All Leads');
      expect(anonHtml).toContain('data-testid="scope-tab-direct"');
      expect(anonHtml).toContain('Direct Entries');
      expect(anonHtml).not.toContain('data-testid="scope-tab-mine"');

      const userHtml = renderToString(
        <LeadStatusTrackerView
          currentUser={{
            email: 'snehal.birje@jfll.com',
            name: 'Snehal Birje',
            role: 'Commercial',
            token: 'jwt-snehal',
          }}
        />
      );
      expect(userHtml).toContain('data-testid="scope-tab-mine"');
      expect(userHtml).toContain('Added by Me');
    });

    it('renders segmented switcher for Table View vs Pipeline Board', () => {
      const html = renderToString(<LeadStatusTrackerView />);

      expect(html).toContain('data-testid="view-toggle-table"');
      expect(html).toContain('Table View');
      expect(html).toContain('data-testid="view-toggle-kanban"');
      expect(html).toContain('Pipeline Board');
      expect(html).not.toContain('Freight Horizon');
      expect(html).not.toContain('view-toggle-gantt');
    });
  });

  describe('Single-Pass Filtering & KPI Logic Verification', () => {
    it('accurately filters Gujarat branch leads from starter dataset', () => {
      const gujaratLeads = filterTrackedLeadsInMemory(MOCK_TRACKER_STARTER_LEADS, {
        branch: 'Gujarat',
      });

      expect(gujaratLeads.length).toBe(3);
      for (const lead of gujaratLeads) {
        expect(lead.branch).toBe('Gujarat');
        expect(lead.assigned_to).toBe('Sidhart Ji');
      }
    });

    it('accurately filters leads assigned to Edward', () => {
      const edwardLeads = filterTrackedLeadsInMemory(MOCK_TRACKER_STARTER_LEADS, {
        assigned_to: 'Edward',
      });

      expect(edwardLeads.length).toBe(2); // Royal Arc, CLEARSYNTH LABS
      for (const lead of edwardLeads) {
        expect(lead.assigned_to.toLowerCase()).toContain('edward');
      }
    });

    it('accurately filters overdue leads against a fixed reference date', () => {
      const referenceDate = '2026-09-15';
      const overdueLeads = filterTrackedLeadsInMemory(
        MOCK_TRACKER_STARTER_LEADS,
        { overdue_only: true },
        referenceDate
      );

      // Verify all returned leads have follow-up < referenceDate and are not won/closed
      for (const lead of overdueLeads) {
        expect(lead.next_followup_date).toBeTruthy();
        expect(lead.next_followup_date! < referenceDate).toBe(true);
        expect(lead.status).not.toBe('Won');
        expect(lead.status).not.toBe('Closed / Lost');
      }
    });

    it('computes accurate executive KPIs across starter leads', () => {
      const kpis = computeTrackerKPIsInMemory(MOCK_TRACKER_STARTER_LEADS, '2026-09-15');

      expect(kpis.total_leads).toBe(MOCK_TRACKER_STARTER_LEADS.length);
      expect(kpis.active_leads).toBeGreaterThan(0);
      expect(kpis.quoted_leads).toBeGreaterThanOrEqual(1);
      expect(kpis.overdue_leads).toBeGreaterThanOrEqual(1);
    });

    it('provides distinct styling for each freight pipeline status', () => {
      expect(getStatusStyle('Assigned').badge).toContain('bg-slate-100');
      expect(getStatusStyle('Contacted').badge).toContain('bg-blue-50');
      expect(getStatusStyle('Meeting Scheduled').badge).toContain('bg-violet-50');
      expect(getStatusStyle('Quoted').badge).toContain('bg-amber-50');
      expect(getStatusStyle('Feedback Received').badge).toContain('bg-cyan-50');
      expect(getStatusStyle('Trial Shipment').badge).toContain('bg-orange-50');
      expect(getStatusStyle('Won').badge).toContain('bg-emerald-50');
      expect(getStatusStyle('On Hold').badge).toContain('bg-zinc-100');
      expect(getStatusStyle('Closed / Lost').badge).toContain('bg-rose-50');
    });
  });

  describe('QuickAddLeadModal (Streamlined Salesperson Entry)', () => {
    it('renders streamlined salesperson fields without operations/pricing bloat and scopes owner dropdown to coordinators/admins', () => {
      const repHtml = renderToString(
        <QuickAddLeadModal
          isOpen={true}
          onClose={() => {}}
          currentUser={{
            email: 'snehal.birje@jfll.com',
            name: 'Snehal Birje',
            role: 'Commercial',
            token: 'jwt-snehal',
          }}
        />
      );

      expect(repHtml).toContain('Add New Lead');
      expect(repHtml).toContain('Company Name');
      expect(repHtml).toContain('Contact Person');
      expect(repHtml).toContain('Phone');
      expect(repHtml).toContain('Email');
      expect(repHtml).toContain('Notes (Lane, Cargo, Call Context)');
      expect(repHtml).toContain('Lead Source');
      expect(repHtml).toContain('Stage / Status');
      expect(repHtml).toContain('Report Sent');
      expect(repHtml).toContain('Save Lead');

      // Operations/pricing fields removed from quick salesperson entry:
      expect(repHtml).not.toContain('Quote Date');
      expect(repHtml).not.toContain('Rate Validity');
      expect(repHtml).not.toContain('Target Shipment Date');
      expect(repHtml).not.toContain('Routing Control');
      // Owner assignment selector hidden for standard salesperson
      expect(repHtml).not.toContain('Assign Owner (Coordinator / Admin)');

      const adminHtml = renderToString(
        <QuickAddLeadModal
          isOpen={true}
          onClose={() => {}}
          currentUser={{
            email: 'deepak@jfll.com',
            name: 'Deepak Naidu',
            role: 'Tech Lead',
            token: 'jwt-deepak',
          }}
        />
      );
      expect(adminHtml).toContain('Assign Owner (Coordinator / Admin)');
    });
  });

  describe('Task 9: LeadTrackerDrawer Delete Reset & LeadStatusTrackerView Error Handling', () => {
    function renderInteractive<P>(
      Component: React.FC<P>,
      initialProps: P,
      onToast?: (msg: string, type?: string) => void
    ) {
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
          const setState = (action: S | ((prev: S) => S)) => {
            const next = typeof action === 'function' ? (action as (prev: S) => S)(hooks[idx]) : action;
            if (!Object.is(next, hooks[idx])) {
              hooks[idx] = next;
              if (isRendering) {
                needsRerender = true;
              } else {
                render(currentProps);
              }
            }
          };
          return [hooks[idx], setState];
        },
        useRef<T>(initialValue: T) {
          const idx = hookIndex++;
          if (hooks[idx] === undefined) {
            hooks[idx] = { current: initialValue };
          }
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
          if (context?._currentValue !== undefined) return context._currentValue as T;
          return {
            toasts: [],
            showToast: onToast ?? (() => {}),
            removeToast: () => {},
          } as unknown as T;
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
        const effectsToRun = [...pendingEffects];
        pendingEffects = [];
        for (const item of effectsToRun) {
          if (cleanups[item.idx]) {
            cleanups[item.idx]!();
          }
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
      if (React.isValidElement(node)) {
        return extractText((node as React.ReactElement<any>).props?.children);
      }
      return '';
    }

    const flush = async () => {
      await Promise.resolve();
      await Promise.resolve();
      await new Promise((r) => setTimeout(r, 0));
    };

    const originalWindow = (globalThis as any).window;
    const originalDocument = (globalThis as any).document;
    const originalFetch = globalThis.fetch;

    beforeEach(() => {
      (globalThis as any).window = {
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      };
      (globalThis as any).document = {
        body: { style: { overflow: '' } },
        visibilityState: 'visible',
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      };
    });

    afterEach(() => {
      globalThis.fetch = originalFetch;
      (globalThis as any).window = originalWindow;
      (globalThis as any).document = originalDocument;
    });

    it('allows deleting two leads sequentially in LeadTrackerDrawer without leaving isDeleting locked', async () => {
      const lead1: LeadTrackerItem = { ...MOCK_TRACKER_STARTER_LEADS[0], id: 'trk_seq_1', company_name: 'First Freight Co' };
      const lead2: LeadTrackerItem = { ...MOCK_TRACKER_STARTER_LEADS[1], id: 'trk_seq_2', company_name: 'Second Cargo Co' };

      const deletedIds: string[] = [];
      const onClose = vi.fn();
      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ deleted: true }),
      } as Response);

      const drawer = renderInteractive(LeadTrackerDrawer, {
        isOpen: true,
        lead: lead1,
        mode: 'edit' as const,
        onClose,
        onLeadDeleted: (id: string) => deletedIds.push(id),
      });

      // Open delete confirm on lead1
      const deleteBtn1 = findElements(
        drawer.getTree(),
        (el) => el.type === 'button' && extractText(el).includes('Delete Lead')
      )[0];
      expect(deleteBtn1).toBeDefined();
      deleteBtn1.props.onClick();

      const confirmBtn1 = findElements(
        drawer.getTree(),
        (el) => el.type === 'button' && extractText(el).includes('Yes, Delete')
      )[0];
      expect(confirmBtn1).toBeDefined();
      await confirmBtn1.props.onClick();
      await flush();

      expect(deletedIds).toEqual(['trk_seq_1']);
      expect(onClose).toHaveBeenCalledTimes(1);

      // Simulate parent closing and reopening drawer for lead2
      drawer.rerender({
        isOpen: false,
        lead: null,
        mode: 'edit' as const,
        onClose,
        onLeadDeleted: (id: string) => deletedIds.push(id),
      });
      drawer.rerender({
        isOpen: true,
        lead: lead2,
        mode: 'edit' as const,
        onClose,
        onLeadDeleted: (id: string) => deletedIds.push(id),
      });

      const deleteBtn2 = findElements(
        drawer.getTree(),
        (el) => el.type === 'button' && extractText(el).includes('Delete Lead')
      )[0];
      expect(deleteBtn2).toBeDefined();
      deleteBtn2.props.onClick();

      const confirmBtn2 = findElements(
        drawer.getTree(),
        (el) => el.type === 'button' && extractText(el).includes('Yes, Delete')
      )[0];
      expect(confirmBtn2).toBeDefined();
      expect(confirmBtn2.props.disabled).toBe(false);
      expect(extractText(confirmBtn2)).toContain('Yes, Delete');

      await confirmBtn2.props.onClick();
      await flush();

      expect(deletedIds).toEqual(['trk_seq_1', 'trk_seq_2']);
      drawer.unmount();
    });

    it('surfaces error toast and banner when LeadStatusTrackerView loadTrackerData fails', async () => {
      const toastSpy = vi.fn();
      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: false,
        status: 500,
        statusText: 'Internal Server Error',
        json: async () => ({ detail: 'Database unreachable' }),
      } as Response);

      const view = renderInteractive(LeadStatusTrackerView, {}, toastSpy);
      await flush();

      expect(toastSpy).toHaveBeenCalledWith(expect.stringContaining('Database unreachable'), 'error');
      const alertBanners = findElements(
        view.getTree(),
        (el) => el.props?.role === 'alert'
      );
      expect(alertBanners.length).toBeGreaterThan(0);
      expect(extractText(alertBanners[0])).toContain('Database unreachable');
      view.unmount();
    });

    it('reverts optimistic status and surfaces error toast when handleInlineStatusChange fails', async () => {
      const toastSpy = vi.fn();
      const lead = { ...MOCK_TRACKER_STARTER_LEADS[0], id: 'trk_status_1', status: 'Assigned' as const };
      seedTrackerLocalCacheForTesting([lead]);

      globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
        if (init?.method === 'PATCH') {
          return Promise.resolve({
            ok: false,
            status: 500,
            statusText: 'Internal Server Error',
            json: async () => ({ detail: 'Status update failed on server' }),
          } as Response);
        }
        if (url.includes('/kpis')) {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: async () => computeTrackerKPIsInMemory([lead]),
          } as Response);
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => [lead],
        } as Response);
      });

      const view = renderInteractive(LeadStatusTrackerView, {}, toastSpy);
      await flush();

      const tableEl = findElements(view.getTree(), (el) => el.type === LeadTrackerTable)[0];
      expect(tableEl).toBeDefined();
      expect(tableEl.props.leads[0].status).toBe('Assigned');

      // Trigger inline status change -> should optimistically switch, then revert on rejection
      const updatePromise = tableEl.props.onStatusChange('trk_status_1', 'Quoted');
      const optimisticTable = findElements(view.getTree(), (el) => el.type === LeadTrackerTable)[0];
      expect(optimisticTable.props.leads[0].status).toBe('Quoted');

      await updatePromise;
      await flush();

      const revertedTable = findElements(view.getTree(), (el) => el.type === LeadTrackerTable)[0];
      expect(revertedTable.props.leads[0].status).toBe('Assigned');
      expect(toastSpy).toHaveBeenCalledWith(expect.stringContaining('Status update failed on server'), 'error');
      view.unmount();
    });

    it('renders "My Assigned Leads" and hides Sales Coordinator filter for standard users while Admins see team filter', () => {
      const repHtml = renderToString(
        <LeadStatusTrackerView
          currentUser={{
            email: 'snehal.birje@jfll.com',
            name: 'Snehal Birje',
            role: 'Sales Representative',
            token: 'rep-token',
          }}
        />
      );
      expect(repHtml).toContain('My Assigned Leads');
      expect(repHtml).not.toContain('Find coordinator...');

      const adminHtml = renderToString(
        <LeadStatusTrackerView
          currentUser={{
            email: 'deepak@jfll.com',
            name: 'Deepak',
            role: 'Root Admin',
            token: 'admin-token',
          }}
        />
      );
      expect(adminHtml).toContain('Executive Sales Command');
      expect(adminHtml).toContain('Find coordinator...');
    });

    it('renders read-only owner in LeadTrackerDrawer for standard users and preserves assigned_by on save', async () => {
      const lead = {
        ...MOCK_TRACKER_STARTER_LEADS[0],
        id: 'trk_owner_preserve_1',
        assigned_to: 'Snehal Birje',
        assigned_to_email: 'snehal.birje@jfll.com',
        assigned_by: 'Tyra Theknath',
      };
      const repHtml = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={lead}
          mode="edit"
          onClose={() => {}}
          currentUser={{
            email: 'snehal.birje@jfll.com',
            name: 'Snehal Birje',
            role: 'Sales Representative',
            token: 'rep-token',
          }}
        />
      );
      expect(repHtml).toContain('id="drawer-assigned-rep"');
      expect(repHtml).toContain('readonly=""');

      let capturedUpdates: any = null;
      globalThis.fetch = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
        if (init?.method === 'PATCH') {
          capturedUpdates = JSON.parse(String(init.body || '{}'));
          return Promise.resolve({
            ok: true,
            status: 200,
            json: async () => ({ ...lead, ...capturedUpdates }),
          } as Response);
        }
        return Promise.resolve({ ok: true, status: 200, json: async () => [] } as Response);
      });

      const drawer = renderInteractive(LeadTrackerDrawer, {
        isOpen: true,
        lead,
        mode: 'edit',
        onClose: () => {},
        currentUser: {
          email: 'snehal.birje@jfll.com',
          name: 'Snehal Birje',
          role: 'Sales Representative',
          token: 'rep-token',
        },
      });

      const formEl = findElements(drawer.getTree(), (el) => el.type === 'form')[0];
      expect(formEl).toBeDefined();
      await formEl.props.onSubmit({ preventDefault: () => {} });
      await flush();

      expect(capturedUpdates).toBeTruthy();
      expect(capturedUpdates.assigned_by).toBeUndefined();
      expect(capturedUpdates.assigned_to).toBeUndefined();
      drawer.unmount();
    });

    it('renders Country column and Report Sent recipient/branch in LeadTrackerTable and QuickAddLeadModal', () => {
      const leadWithReportMeta = {
        ...MOCK_TRACKER_STARTER_LEADS[0],
        id: 'trk_country_meta_1',
        country: 'Brazil',
        status: 'Report Sent' as const,
        report_sent_to: 'Maira Carrara',
        report_sent_branch: 'New Delhi Branch',
      };
      const tableHtml = renderToString(
        <LeadTrackerTable leads={[leadWithReportMeta]} onSelectLead={() => {}} />
      );
      expect(tableHtml).toContain('Country');
      expect(tableHtml).toContain('Brazil');
      expect(tableHtml).toContain('Maira Carrara');
      expect(tableHtml).toContain('New Delhi Branch');

      const quickAddHtml = renderToString(
        <QuickAddLeadModal isOpen={true} onClose={() => {}} />
      );
      expect(quickAddHtml).toContain('Country');
    });

    it('shows Report Sent To and Report Sent Branch columns and Drawer fields for DataMyne records in any stage', () => {
      const datamyneLead = {
        ...MOCK_TRACKER_STARTER_LEADS[0],
        id: 'trk_dm_cols_1',
        company_name: 'MARUDHAR IMPEX',
        linked_entity_type: 'datamyne' as const,
        linked_entity_id: 'dm-val-00228',
        country: 'India',
        status: 'Quoted' as const,
        report_sent_to: null,
        report_sent_branch: null,
      };
      const tableHtml = renderToString(
        <LeadTrackerTable leads={[datamyneLead]} onSelectLead={() => {}} />
      );
      expect(tableHtml).toContain('Report Sent To');
      expect(tableHtml).toContain('Report Sent Branch');
      expect(tableHtml).not.toContain('<span>Report Branch</span>');

      const sidebarViewHtml = renderToString(<LeadStatusTrackerView />);
      expect(sidebarViewHtml).toContain('Report Sent Branch');

      const expandedSidebarHtml = renderToString(
        <LeadTrackerFilterSidebar
          selectedRep="All"
          onSelectRep={() => {}}
          selectedStatus="All"
          onSelectStatus={() => {}}
          isOverdueOnly={false}
          onToggleOverdueOnly={() => {}}
          selectedReportSentBranch="Mumbai Branch"
          onSelectReportSentBranch={() => {}}
          searchQuery=""
          onSearchChange={() => {}}
          onResetFilters={() => {}}
          activeFilterCount={1}
          kpis={{ total_leads: 0, active_leads: 0, quoted_leads: 0, won_leads: 0, overdue_leads: 0 }}
          leads={[{ ...datamyneLead, report_sent_branch: 'Mumbai Branch' }]}
        />
      );
      expect(expandedSidebarHtml).toContain('All Report Branches');
      expect(expandedSidebarHtml).toContain('New Delhi Branch');

      const filtered = filterTrackedLeadsInMemory(
        [
          { ...datamyneLead, id: '1', report_sent_branch: 'Mumbai Branch' },
          { ...datamyneLead, id: '2', report_sent_branch: 'New Delhi Branch' },
          { ...datamyneLead, id: '3', report_sent_branch: null },
        ],
        { report_sent_branch: 'New Delhi Branch' }
      );
      expect(filtered.map((l) => l.id)).toEqual(['2']);

      const drawerHtml = renderToString(
        <LeadTrackerDrawer
          isOpen={true}
          lead={datamyneLead}
          mode="edit"
          onClose={() => {}}
        />
      );
      expect(drawerHtml).toContain('id="drawer-report-sent-to"');
      expect(drawerHtml).toContain('id="drawer-report-sent-branch"');
    });

    it('requires Report sent to and branch in LeadTrackerDrawer before saving Report Sent and sends country', async () => {
      const lead = {
        ...MOCK_TRACKER_STARTER_LEADS[0],
        id: 'trk_drawer_report_1',
        country: 'Turkey',
        status: 'Quoted' as const,
      };
      let patchPayload: any = null;
      globalThis.fetch = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
        if (init?.method === 'PATCH') {
          patchPayload = JSON.parse(String(init.body || '{}'));
          return Promise.resolve({
            ok: true,
            status: 200,
            json: async () => ({ ...lead, ...patchPayload }),
          } as Response);
        }
        return Promise.resolve({ ok: true, status: 200, json: async () => [] } as Response);
      });

      const drawer = renderInteractive(LeadTrackerDrawer, {
        isOpen: true,
        lead,
        mode: 'edit',
        onClose: () => {},
        currentUser: {
          email: 'snehal.birje@jfll.com',
          name: 'Snehal Birje',
          role: 'Sales Representative',
          token: 'rep-token',
        },
      });

      const stageSelect = findElements(drawer.getTree(), (el) => el.props?.id === 'drawer-stage')[0];
      expect(stageSelect).toBeDefined();
      stageSelect.props.onChange({ target: { value: 'Report Sent' } });
      await flush();

      // Submitting without recipient/branch must NOT fire PATCH
      const formEl = findElements(drawer.getTree(), (el) => el.type === 'form')[0];
      await formEl.props.onSubmit({ preventDefault: () => {} });
      await flush();
      expect(patchPayload).toBeNull();

      // Fill Report sent to (Other -> custom) & Other -> custom branch + submit
      const sentToSelect = findElements(drawer.getTree(), (el) => el.props?.id === 'drawer-report-sent-to')[0];
      const sentBranchSelect = findElements(drawer.getTree(), (el) => el.props?.id === 'drawer-report-sent-branch')[0];
      expect(sentToSelect).toBeDefined();
      expect(sentBranchSelect).toBeDefined();
      // Custom recipient input must NOT appear until Other is chosen
      expect(
        findElements(drawer.getTree(), (el) => el.props?.id === 'drawer-report-sent-to-custom').length
      ).toBe(0);

      sentToSelect.props.onChange({ target: { value: 'Other' } });
      sentBranchSelect.props.onChange({ target: { value: 'Other' } });
      await flush();

      const customToInput = findElements(
        drawer.getTree(),
        (el) => el.props?.id === 'drawer-report-sent-to-custom'
      )[0];
      const customBranchInput = findElements(
        drawer.getTree(),
        (el) => el.props?.id === 'drawer-report-sent-branch-custom'
      )[0];
      expect(customToInput).toBeDefined();
      expect(customBranchInput).toBeDefined();
      customToInput.props.onChange({ target: { value: 'Ahmet Yilmaz' } });
      customBranchInput.props.onChange({ target: { value: 'Vizag Desk' } });
      await flush();

      const updatedFormEl = findElements(drawer.getTree(), (el) => el.type === 'form')[0];
      await updatedFormEl.props.onSubmit({ preventDefault: () => {} });
      await flush();

      expect(patchPayload).toBeTruthy();
      expect(patchPayload.country).toBe('Turkey');
      expect(patchPayload.status).toBe('Report Sent');
      expect(patchPayload.report_sent_to).toBe('Ahmet Yilmaz');
      expect(patchPayload.report_sent_branch).toBe('Vizag Desk');
      drawer.unmount();
    });

    it('renders Export CSV button in LeadStatusTrackerView and exports Excel-ready CSV via exportTrackedLeadsCsv', async () => {
      const html = renderToString(
        <LeadStatusTrackerView
          currentUser={{
            email: 'snehal.birje@jfll.com',
            name: 'Snehal Birje',
            role: 'Commercial',
            token: 'rep-token',
          }}
        />
      );
      expect(html).toContain('Export CSV');

      const blob = exportTrackedLeadsCsv([
        {
          ...MOCK_TRACKER_STARTER_LEADS[0],
          company_name: 'ALTHAIA INDUSTRIA FARMACEUTICA',
          country: 'Brazil',
          status: 'Quoted',
          report_sent_to: 'Maira Carrara',
          report_sent_branch: 'New Delhi Branch',
        },
      ]);
      const csvText = await blob.text();
      expect(csvText).toContain('Company Name');
      expect(csvText).toContain('Country');
      expect(csvText).toContain('Report Sent To');
      expect(csvText).toContain('Report Sent Branch');
      expect(csvText).toContain('ALTHAIA INDUSTRIA FARMACEUTICA');
      expect(csvText).toContain('Brazil');
      expect(csvText).toContain('Report Generated');
      expect(csvText).toContain('Maira Carrara');
      expect(csvText).toContain('New Delhi Branch');
    });

    it('derives Pipeline Status & Remarks automatically and respects explicit overrides', () => {
      const pendingLead = resolvePipelineSummary({
        ...MOCK_TRACKER_STARTER_LEADS[0],
        status: 'Report Sent',
        feedback_notes: 'Shared Mumbai team rate deck',
        pipeline_status: null,
        pipeline_remarks: null,
      });
      expect(pendingLead.pipelineStatus).toBe('PENDING');
      expect(pendingLead.primaryRemark).toBe('Profile shared with customer');
      expect(pendingLead.extraNotes).toBe('Shared Mumbai team rate deck');

      const followupLead = resolvePipelineSummary({
        ...MOCK_TRACKER_STARTER_LEADS[0],
        status: 'On Hold',
        feedback_notes: 'Client ringing, not answering call',
        pipeline_status: null,
        pipeline_remarks: null,
      });
      expect(followupLead.pipelineStatus).toBe('FOLLOW-UP');
      expect(followupLead.primaryRemark).toBe('Not responding / Not answering');

      const hotLead = resolvePipelineSummary({
        ...MOCK_TRACKER_STARTER_LEADS[0],
        status: 'Meeting Scheduled',
        feedback_notes: null,
        pipeline_status: null,
        pipeline_remarks: null,
      });
      expect(hotLead.pipelineStatus).toBe('HOT');
      expect(hotLead.primaryRemark).toBe('Meeting done');

      const overrideLead = resolvePipelineSummary({
        ...MOCK_TRACKER_STARTER_LEADS[0],
        status: 'Contacted',
        feedback_notes: 'Initial intro',
        pipeline_status: 'LUKEWARM',
        pipeline_remarks: 'Enquiry stage',
      });
      expect(overrideLead.pipelineStatus).toBe('LUKEWARM');
      expect(overrideLead.primaryRemark).toBe('Enquiry stage');
      expect(overrideLead.isOverridden).toBe(true);
    });

    it('switches to narrow 5-column Pipeline Status view, filters by bucket, and exports pipeline columns to CSV', async () => {
      const pipeLeads: LeadTrackerItem[] = [
        {
          ...MOCK_TRACKER_STARTER_LEADS[0],
          id: 'trk_pipe_1',
          company_name: 'APEX EXPORTS INDIA',
          country: 'Turkey',
          assigned_to: 'Snehal Birje',
          branch: 'Mumbai',
          status: 'Meeting Scheduled',
          feedback_notes: 'Decision maker met on Tuesday',
          pipeline_status: 'HOT',
          pipeline_remarks: 'Meeting done',
        },
        {
          ...MOCK_TRACKER_STARTER_LEADS[0],
          id: 'trk_pipe_2',
          company_name: 'BETA PHARMA LTD',
          country: 'Brazil',
          assigned_to: 'Akash Dhara',
          branch: 'Mumbai',
          status: 'Report Sent',
          feedback_notes: 'Shared JFLL deck',
          pipeline_status: null,
          pipeline_remarks: null,
        },
      ];
      seedTrackerLocalCacheForTesting(pipeLeads);
      globalThis.fetch = vi.fn(async () =>
        new Response(JSON.stringify(pipeLeads), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      ) as typeof fetch;

      const view = renderInteractive(LeadStatusTrackerView, {
        currentUser: {
          email: 'deepak@jfll.com',
          name: 'Deepak Naidu',
          role: 'Tech Lead',
          token: 'admin-token',
        },
      });
      await flush();

      const pipelineTab = findElements(
        view.getTree(),
        (el) => el.props?.['data-testid'] === 'view-toggle-pipeline'
      )[0];
      expect(pipelineTab).toBeDefined();

      pipelineTab.props.onClick();
      await flush();

      const pipelineCompEl = findElements(
        view.getTree(),
        (el) => el.type === LeadTrackerPipelineTable
      )[0];
      expect(pipelineCompEl).toBeDefined();

      const pipeTable = renderInteractive(LeadTrackerPipelineTable, {
        leads: pipelineCompEl.props.leads,
        isLoading: pipelineCompEl.props.isLoading,
        onSelectLead: pipelineCompEl.props.onSelectLead,
      });

      const viewText = extractText(pipeTable.getTree());
      expect(viewText).toContain('Company Name');
      expect(viewText).toContain('Country');
      expect(viewText).toContain('Rep');
      expect(viewText).toContain('Pipeline Status');
      expect(viewText).toContain('Remarks');
      expect(viewText).toContain('APEX EXPORTS INDIA');
      expect(viewText).toContain('BETA PHARMA LTD');
      expect(viewText).toContain('Meeting done');
      expect(viewText).toContain('Profile shared with customer');

      // Filter down to HOT leads using the bucket pill strip
      const hotFilterPill = findElements(
        pipeTable.getTree(),
        (el) => el.props?.['data-testid'] === 'pipeline-bucket-HOT'
      )[0];
      expect(hotFilterPill).toBeDefined();
      hotFilterPill.props.onClick();
      await flush();

      const filteredText = extractText(pipeTable.getTree());
      expect(filteredText).toContain('APEX EXPORTS INDIA');
      expect(filteredText).not.toContain('BETA PHARMA LTD');
      pipeTable.unmount();

      const csvBlob = exportTrackedLeadsCsv([
        {
          ...MOCK_TRACKER_STARTER_LEADS[0],
          company_name: 'APEX EXPORTS INDIA',
          status: 'Meeting Scheduled',
          pipeline_status: 'HOT',
          pipeline_remarks: 'Meeting done',
        },
      ]);
      const csvText = await csvBlob.text();
      expect(csvText).toContain('Pipeline Status');
      expect(csvText).toContain('Pipeline Remarks');
      expect(csvText).toContain('HOT');
      expect(csvText).toContain('Meeting done');

      view.unmount();
    });

    it('renders and persists Pipeline Status and Pipeline Remarks controls in LeadTrackerDrawer', async () => {
      let patchPayload: any = null;
      globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (init?.method === 'PATCH' && url.includes('/api/v1/lead-tracker/trk_pipe_edit')) {
          patchPayload = JSON.parse(String(init.body));
          return new Response(
            JSON.stringify({
              ...MOCK_TRACKER_STARTER_LEADS[0],
              id: 'trk_pipe_edit',
              ...patchPayload,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          );
        }
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }) as typeof fetch;

      const drawer = renderInteractive(LeadTrackerDrawer, {
        isOpen: true,
        mode: 'edit',
        lead: {
          ...MOCK_TRACKER_STARTER_LEADS[0],
          id: 'trk_pipe_edit',
          company_name: 'DELTA FREIGHT CO',
          status: 'Contacted',
          pipeline_status: null,
          pipeline_remarks: null,
        },
        onClose: vi.fn(),
        currentUser: { email: 'snehal.birje@jfll.com', name: 'Snehal Birje', role: 'Commercial' },
      });

      const detailsTab = findElements(
        drawer.getTree(),
        (el) => el.type === 'button' && extractText(el).includes('Lead Details')
      )[0];
      expect(detailsTab).toBeDefined();
      detailsTab.props.onClick();
      await flush();

      const pipeStatusSelect = findElements(
        drawer.getTree(),
        (el) => el.props?.id === 'drawer-pipeline-status'
      )[0];
      const pipeRemarkSelect = findElements(
        drawer.getTree(),
        (el) => el.props?.id === 'drawer-pipeline-remarks'
      )[0];
      expect(pipeStatusSelect).toBeDefined();
      expect(pipeRemarkSelect).toBeDefined();

      pipeStatusSelect.props.onChange({ target: { value: 'LUKEWARM' } });
      pipeRemarkSelect.props.onChange({ target: { value: 'Enquiry stage' } });
      await flush();

      const formEl = findElements(drawer.getTree(), (el) => el.type === 'form')[0];
      await formEl.props.onSubmit({ preventDefault: () => {} });
      await flush();

      expect(patchPayload).toBeTruthy();
      expect(patchPayload.pipeline_status).toBe('LUKEWARM');
      expect(patchPayload.pipeline_remarks).toBe('Enquiry stage');
      drawer.unmount();
    });

    it('includes all active employee_details_table entries plus Alexandre Veneziani (Brazil) and resolves Mumbai->Edward & Perishable->Irfan', () => {
      expect(JET_FREIGHT_REPORT_DIRECTORY.length).toBe(12);
      expect(JET_FREIGHT_REPORT_DIRECTORY.some((e) => e.name.includes('Parag'))).toBe(false);
      expect(JET_FREIGHT_REPORT_BRANCHES).toContain('Brazil');
      expect(JET_FREIGHT_REPORT_BRANCHES).toContain('Calicut Branch');
      expect(JET_FREIGHT_REPORT_BRANCHES).toContain('Mumbai Branch - Perishables');

      // Assignee -> Branch
      expect(resolveReportBranchForAssignee('Sidhartha Charan Jana')).toBe('New Delhi Branch');
      expect(resolveReportBranchForAssignee('Hetal Shah')).toBe('Ahmedabad Branch');
      expect(resolveReportBranchForAssignee('Avinash Kumar Kaswan')).toBe('Hyderabad Branch');
      expect(resolveReportBranchForAssignee('Ranjith Kaniyil')).toBe('Calicut Branch');
      expect(resolveReportBranchForAssignee('Irfan Buran Shaikh')).toBe('Mumbai Branch - Perishables');
      expect(resolveReportBranchForAssignee('Edward Dsouza')).toBe('Mumbai Branch');
      expect(resolveReportBranchForAssignee('Alexandre Veneziani')).toBe('Brazil');
      expect(resolveReportBranchForAssignee('Alexander')).toBe('Brazil');
      expect(resolveReportBranchForAssignee('jay@jfll.com')).toBe('Bangalore Branch');

      // Branch -> Assignee (Mumbai points to Edward Dsouza; Perishables points to Irfan Buran Shaikh; Brazil maps to Alexandre Veneziani)
      expect(resolveUniqueAssigneeForBranch('Brazil')).toBe('Alexandre Veneziani');
      expect(resolveUniqueAssigneeForBranch('Brazil Region')).toBe('Alexandre Veneziani');
      expect(resolveUniqueAssigneeForBranch('New Delhi Branch')).toBe('Sidhartha Charan Jana');
      expect(resolveUniqueAssigneeForBranch('Ahmedabad Branch')).toBe('Hetal Shah');
      expect(resolveUniqueAssigneeForBranch('Calicut Branch')).toBe('Ranjith Kaniyil');
      expect(resolveUniqueAssigneeForBranch('Mumbai Branch - Perishables')).toBe('Irfan Buran Shaikh');
      expect(resolveUniqueAssigneeForBranch('Mumbai Branch')).toBe('Edward Dsouza');
      expect(resolveUniqueAssigneeForBranch('Mumbai Branch', 'Perishables')).toBe('Irfan Buran Shaikh');
      expect(getAssigneesForReportBranch('Mumbai Branch').map((e) => e.name)).toEqual([
        'Mohnish Sunil Arora',
        'Edward Dsouza',
        'Narendra Gupta',
        'Sweety Lalitkumar Soni',
      ]);
      expect(getAssigneesForReportBranch('Bangalore Branch').map((e) => e.name)).toEqual([
        'Samuel Prabhu Kumar W',
        'Jayanthra Rao LS',
      ]);
    });

    it('auto-fills branch <-> assignee bidirectionally in ReportRecipientBranchFields without showing an extra textbox unless Other is selected', async () => {
      const Harness: React.FC = () => {
        const [toSelect, setToSelect] = React.useState('');
        const [toCustom, setToCustom] = React.useState('');
        const [branch, setBranch] = React.useState('');
        const [custom, setCustom] = React.useState('');
        return renderReportRecipientBranchFields({
          idPrefix: 'test-bidir',
          reportSentToSelect: toSelect,
          onChangeReportSentToSelect: setToSelect,
          reportSentToCustom: toCustom,
          onChangeReportSentToCustom: setToCustom,
          reportSentBranchSelect: branch,
          onChangeReportSentBranchSelect: setBranch,
          reportSentBranchCustom: custom,
          onChangeReportSentBranchCustom: setCustom,
        });
      };

      const harness = renderInteractive(Harness, {});
      const getBranchSelect = () =>
        findElements(harness.getTree(), (el) => el.props?.id === 'test-bidir-report-sent-branch')[0];
      const getAssigneeSelect = () =>
        findElements(harness.getTree(), (el) => el.props?.id === 'test-bidir-report-sent-to')[0];
      const getCustomToInput = () =>
        findElements(harness.getTree(), (el) => el.props?.id === 'test-bidir-report-sent-to-custom')[0];

      // Initially no custom textbox is rendered below the dropdown
      expect(getCustomToInput()).toBeUndefined();

      // 1. Selecting Branch 'Brazil' auto-fills Report Sent To 'Alexandre Veneziani'
      getBranchSelect().props.onChange({ target: { value: 'Brazil' } });
      await flush();
      expect(getAssigneeSelect().props.value).toBe('Alexandre Veneziani');
      expect(getCustomToInput()).toBeUndefined();

      // 2. Selecting Assignee 'Hetal Shah' auto-fills Branch 'Ahmedabad Branch'
      getAssigneeSelect().props.onChange({ target: { value: 'Hetal Shah' } });
      await flush();
      expect(getAssigneeSelect().props.value).toBe('Hetal Shah');
      expect(getBranchSelect().props.value).toBe('Ahmedabad Branch');

      // 3. Selecting Assignee 'Irfan Buran Shaikh' auto-fills Branch 'Mumbai Branch - Perishables'
      getAssigneeSelect().props.onChange({ target: { value: 'Irfan Buran Shaikh' } });
      await flush();
      expect(getBranchSelect().props.value).toBe('Mumbai Branch - Perishables');

      // 4. Selecting 'Mumbai Branch' auto-fills Edward Dsouza and keeps 'Other' external names intact
      getBranchSelect().props.onChange({ target: { value: 'Mumbai Branch' } });
      await flush();
      expect(getAssigneeSelect().props.value).toBe('Edward Dsouza');

      getAssigneeSelect().props.onChange({ target: { value: 'Other' } });
      await flush();
      expect(getCustomToInput()).toBeDefined();
      getCustomToInput().props.onChange({ target: { value: 'External Client Roberto' } });
      await flush();
      getBranchSelect().props.onChange({ target: { value: 'Other' } });
      await flush();
      expect(getCustomToInput().props.value).toBe('External Client Roberto');
      harness.unmount();

      // 5. For Perishables commodity, selecting 'Mumbai Branch' auto-maps to 'Mumbai Branch - Perishables' & Irfan Buran Shaikh
      const PerishHarness: React.FC = () => {
        const [toSelect, setToSelect] = React.useState('');
        const [toCustom, setToCustom] = React.useState('');
        const [branch, setBranch] = React.useState('');
        const [custom, setCustom] = React.useState('');
        return renderReportRecipientBranchFields({
          idPrefix: 'test-perish',
          commodityCategory: 'Perishables',
          reportSentToSelect: toSelect,
          onChangeReportSentToSelect: setToSelect,
          reportSentToCustom: toCustom,
          onChangeReportSentToCustom: setToCustom,
          reportSentBranchSelect: branch,
          onChangeReportSentBranchSelect: setBranch,
          reportSentBranchCustom: custom,
          onChangeReportSentBranchCustom: setCustom,
        });
      };
      const perishHarness = renderInteractive(PerishHarness, {});
      const getPerishBranch = () =>
        findElements(perishHarness.getTree(), (el) => el.props?.id === 'test-perish-report-sent-branch')[0];
      const getPerishAssignee = () =>
        findElements(perishHarness.getTree(), (el) => el.props?.id === 'test-perish-report-sent-to')[0];
      getPerishBranch().props.onChange({ target: { value: 'Mumbai Branch' } });
      await flush();
      expect(getPerishBranch().props.value).toBe('Mumbai Branch - Perishables');
      expect(getPerishAssignee().props.value).toBe('Irfan Buran Shaikh');
      perishHarness.unmount();

      // Verify LogApproachModal renders the clean single dropdown without permanent textbox
      const approachHtml = renderToString(
        <ToastProvider>
          <LogApproachModal
            isOpen={true}
            entityType="datamyne"
            entityId="dm-1"
            companyName="TEST CORP"
            currentStatus="Report Sent"
            onClose={() => {}}
          />
        </ToastProvider>
      );
      expect(approachHtml).toContain('id="approach-report-sent-to"');
      expect(approachHtml).not.toContain('id="approach-report-sent-to-custom"');
      expect(approachHtml).toContain('Alexandre Veneziani');

      const quickHtml = renderToString(
        <QuickAddLeadModal isOpen={true} onClose={() => {}} />
      );
      expect(quickHtml).toContain('Quick');

      // Short/variant employee names and legacy branch strings normalize cleanly for UI dropdowns
      expect(splitReportRecipient('Hetal')).toEqual({ select: 'Hetal Shah', custom: '' });
      expect(splitReportRecipient('Sidharth')).toEqual({ select: 'Sidhartha Charan Jana', custom: '' });
      expect(splitReportRecipient('Jay')).toEqual({ select: 'Jayanthra Rao LS', custom: '' });
      expect(splitReportRecipient('Parag Mehta')).toEqual({ select: 'Edward Dsouza', custom: '' });
      expect(splitReportRecipient('Parag', 'Perishables')).toEqual({ select: 'Irfan Buran Shaikh', custom: '' });
      expect(splitReportRecipient('Snehal Birje')).toEqual({ select: 'Edward Dsouza', custom: '' });
      expect(splitReportRecipient('Edward', 'Perishables')).toEqual({ select: 'Irfan Buran Shaikh', custom: '' });
      expect(splitReportRecipient('Alexander')).toEqual({ select: 'Alexandre Veneziani', custom: '' });
      expect(splitReportRecipient('Brazil sales rep')).toEqual({ select: 'Alexandre Veneziani', custom: '' });
      expect(splitReportRecipient('Brazil Sales Representative')).toEqual({ select: 'Alexandre Veneziani', custom: '' });
      expect(splitReportRecipient('Brazil')).toEqual({ select: 'Alexandre Veneziani', custom: '' });
      expect(splitReportRecipient('Maira Carrara')).toEqual({ select: 'Other', custom: 'Maira Carrara' });
      expect(splitReportBranch('Delhi')).toEqual({ select: 'New Delhi Branch', custom: '' });
      expect(splitReportBranch('Bangalore')).toEqual({ select: 'Bangalore Branch', custom: '' });
      expect(resolveReportBranchForAssignee('Irfan')).toBe('Mumbai Branch - Perishables');
    });
  });
});
