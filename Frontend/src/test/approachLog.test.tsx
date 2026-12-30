import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderToString } from 'react-dom/server';
import {
  SalesStatusBadge,
  LogApproachModal,
  ConvertToActiveModal,
  SalesApproachTimeline,
  CompactSalesApproachFilter,
} from '@/components/approach';
import { DatamyneTable } from '@/components/datamyne/DatamyneTable';
import { JfllCustomerFilterSidebar } from '@/components/jfll/JfllCustomerFilterSidebar';
import { ConfirmDialog } from '@/components/ui/ConfirmDialog';
import { DatamyneLead } from '@/types/datamyneLead';
import {
  FUNNEL_RANKS,
  MANDATORY_NOTE_STATUSES,
} from '@/types/approachLog';
import {
  convertClientToActive,
  getCachedApproachStatus,
  getCachedApproachLatestNote,
  logApproachActivity,
  getPendingOutbox,
  syncPendingApproachOutbox,
  fetchBulkStatuses,
  APPROACH_STATUS_CHANGED_EVENT,
  clearCachedBulkStatuses,
  loadPersistedBulkData,
  savePersistedBulkData,
  hydrateBulkCaches,
  getBulkApproachStorageKey,
  clearApproachLogCaches,
} from '@/services/approachLogService';
import { getStoredSession } from '@/services/authService';

vi.mock('@/services/authService', () => ({
  getStoredSession: vi.fn(() => ({
    email: 'deepak@jfll.com',
    name: 'Deepak Naidu',
    role: 'Tech Lead',
    token: 'mock-token',
  })),
  isOfflineSession: vi.fn(() => true),
  getAuthHeaders: vi.fn(() => ({
    'Content-Type': 'application/json',
    'Accept': 'application/json',
    'X-Device-Fingerprint': 'mock-fingerprint',
    'Authorization': 'Bearer mock-token',
  })),
}));

vi.mock('@/components/ui', () => ({
  useToast: () => ({
    showToast: vi.fn(),
  }),
}));

const memoryStore = new Map<string, string>();
const mockLocalStorage = {
  getItem: (key: string) => memoryStore.get(key) || null,
  setItem: (key: string, val: string) => memoryStore.set(key, String(val)),
  removeItem: (key: string) => memoryStore.delete(key),
  clear: () => memoryStore.clear(),
  get length() {
    return memoryStore.size;
  },
  key: (i: number) => Array.from(memoryStore.keys())[i] || null,
};
Object.defineProperty(globalThis, 'localStorage', {
  value: mockLocalStorage,
  writable: true,
  configurable: true,
});

const sessionMemoryStore = new Map<string, string>();
const mockSessionStorage = {
  getItem: (key: string) => sessionMemoryStore.get(key) || null,
  setItem: (key: string, val: string) => sessionMemoryStore.set(key, String(val)),
  removeItem: (key: string) => sessionMemoryStore.delete(key),
  clear: () => sessionMemoryStore.clear(),
  get length() {
    return sessionMemoryStore.size;
  },
  key: (i: number) => Array.from(sessionMemoryStore.keys())[i] || null,
};
Object.defineProperty(globalThis, 'sessionStorage', {
  value: mockSessionStorage,
  writable: true,
  configurable: true,
});

describe('Sales Approach & Active Conversion Suite', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    clearCachedBulkStatuses();
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
  });

  describe('SalesStatusBadge Component', () => {
    it('renders Not Contacted badge with neutral styling', () => {
      const html = renderToString(<SalesStatusBadge status="Not Contacted" />);
      expect(html).toContain('Not Contacted');
      expect(html).toContain('bg-slate-100');
    });

    it('renders Contacted badge with blue accent', () => {
      const html = renderToString(<SalesStatusBadge status="Contacted" />);
      expect(html).toContain('Contacted');
      expect(html).toContain('bg-blue-50');
    });

    it('renders In Progress badge with active pulse indicator', () => {
      const html = renderToString(<SalesStatusBadge status="In Progress" />);
      expect(html).toContain('In Progress');
      expect(html).toContain('bg-amber-50');
      expect(html).toContain('animate-ping');
    });

    it('renders Converted to Active badge with emerald styling', () => {
      const html = renderToString(<SalesStatusBadge status="Converted to Active" />);
      expect(html).toContain('Converted to Active');
      expect(html).toContain('bg-emerald-50');
    });

    it('renders On Hold, No Response, and Not Interested badges correctly', () => {
      expect(renderToString(<SalesStatusBadge status="On Hold" />)).toContain('On Hold');
      expect(renderToString(<SalesStatusBadge status="No Response" />)).toContain('No Response');
      expect(renderToString(<SalesStatusBadge status="Not Interested" />)).toContain('Not Interested');
    });
  });

  describe('LogApproachModal Component', () => {
    it('renders all 10 standard actions and 8 funnel statuses', () => {
      const html = renderToString(
        <LogApproachModal
          isOpen={true}
          onClose={() => {}}
          entityType="jfll_customer"
          entityId="cust_001"
          companyName="Acme Global Logistics"
          currentStatus="Not Contacted"
        />
      );

      expect(html).toContain('Log Sales Approach');
      expect(html).toContain('Acme Global Logistics');
      expect(html).toContain('Current Status:');

      // Verify consolidated single Stage / Outcome dropdown options and aligned labels
      expect(html).toContain('Stage / Outcome');
      for (const st of ['Not Contacted', 'Contacted', 'Report Generated', 'Report Sent', 'In Progress', 'On Hold', 'Not Interested']) {
        expect(html).toContain(`value="${st}"`);
      }
      expect(html).toContain('Report Generated');
      expect(html).toContain('Report Sent');
      expect(html).toContain('On Hold / No Response');

      // Verify semantic optgroups for pipeline clarity
      expect(html).toContain('<optgroup label="Active Pipeline">');
      expect(html).toContain('<optgroup label="Paused / Disqualified">');

      // Verify Converted to Active is EXCLUDED from standard status options
      expect(html).not.toContain('<option value="Converted to Active">');
    });

    it('renders Report sent to and Jet Freight branch fields when status is Report Sent', () => {
      const html = renderToString(
        <LogApproachModal
          isOpen={true}
          onClose={() => {}}
          entityType="datamyne"
          entityId="dm-bra-00292"
          companyName="ALTHAIA INDUSTRIA FARMACEUTICA"
          currentStatus="Report Sent"
        />
      );

      expect(html).toContain('Report sent to');
      expect(html).toContain('Report sent to branch');
      for (const b of [
        'Mumbai Branch',
        'Mumbai Branch - Perishables',
        'New Delhi Branch',
        'Ahmedabad Branch',
        'Bangalore Branch',
        'Calicut Branch',
        'Chennai Branch',
        'Hyderabad Branch',
        'Brazil Region',
        'Kolkata Branch',
        'Pune Branch',
        'Other',
      ]) {
        expect(html).toContain(`value="${b}"`);
      }
    });
  });

  describe('ConvertToActiveModal Component', () => {
    it('renders activation title, start date field, and confirmation CTA', () => {
      const html = renderToString(
        <ConvertToActiveModal
          isOpen={true}
          onClose={() => {}}
          entityType="jfll_customer"
          entityId="cust_001"
          companyName="Acme Global Logistics"
        />
      );

      expect(html).toContain('Convert to Active Customer');
      expect(html).toContain('Acme Global Logistics');
      expect(html).toContain('Effective Active Start Date');
      expect(html).toContain('Move');
      expect(html).toContain('Activation / Handover Notes');
      expect(html).toContain('Confirm &amp; Convert to Active');
    });
  });

  describe('ConfirmDialog Component (Accidental Action Protection)', () => {
    it('renders alert dialog with title, details, and cancel CTA when open', () => {
      const html = renderToString(
        <ConfirmDialog
          isOpen={true}
          onClose={vi.fn()}
          onConfirm={vi.fn()}
          title="Confirm Customer Activation"
          description="Are you sure you want to convert Acme Corp to Active?"
          confirmText="Yes, Convert to Active"
          cancelText="Cancel"
          variant="emerald"
        />
      );

      expect(html).toContain('role="alertdialog"');
      expect(html).toContain('Confirm Customer Activation');
      expect(html).toContain('Are you sure you want to convert Acme Corp to Active?');
      expect(html).toContain('Cancel');
      expect(html).toContain('Yes, Convert to Active');
    });

    it('returns null when isOpen is false', () => {
      const html = renderToString(
        <ConfirmDialog
          isOpen={false}
          onClose={vi.fn()}
          onConfirm={vi.fn()}
          title="Confirm Customer Activation"
          description="Hidden"
        />
      );

      expect(html).toBe('');
    });

    it('renders loader state during submission', () => {
      const html = renderToString(
        <ConfirmDialog
          isOpen={true}
          onClose={vi.fn()}
          onConfirm={vi.fn()}
          title="Confirm Customer Activation"
          description="Details"
          isLoading={true}
        />
      );

      expect(html).toContain('Processing...');
      expect(html).toContain('animate-spin');
    });
  });

  describe('SalesApproachTimeline Component', () => {
    it('renders top action bar with current funnel status and CTA buttons', () => {
      const html = renderToString(
        <SalesApproachTimeline
          entityType="jfll_customer"
          entityId="cust_001"
          companyName="Acme Global Logistics"
          onOpenLogModal={() => {}}
          onOpenConvertModal={() => {}}
          showConvertButton={true}
        />
      );

      expect(html).toContain('Funnel Status:');
      expect(html).toContain('Convert to Active');
      expect(html).toContain('Log Approach');
      expect(html).toContain('Activity Timeline');
    });
  });

  describe('Approach Service & State Machine Rules', () => {
    it('correctly ranks statuses in funnel progression', () => {
      expect(FUNNEL_RANKS['Not Contacted']).toBe(0);
      expect(FUNNEL_RANKS['Contacted']).toBe(1);
      expect(FUNNEL_RANKS['Report Generated']).toBe(2);
      expect(FUNNEL_RANKS['Report Sent']).toBe(3);
      expect(FUNNEL_RANKS['Working on It']).toBe(4);
      expect(FUNNEL_RANKS['In Progress']).toBe(5);
      expect(FUNNEL_RANKS['Converted to Active']).toBe(9);
    });

    it('allows forward progression and defaults to Not Contacted', async () => {
      expect(getCachedApproachStatus('jfll_customer', 'cust_test_1')).toBe('Not Contacted');

      // Forward step: Not Contacted -> Contacted without note
      const res = await logApproachActivity('jfll_customer', 'cust_test_1', {
        action: 'Called customer',
        status: 'Contacted',
        note: null,
      });

      expect(res.current_status).toBe('Contacted');
      expect(res.logs.length).toBe(1);
      expect(res.logs[0].action).toBe('Called customer');
      expect(res.logs[0].salesperson_name).toBe('Deepak Naidu');
      expect(res.logs[0].salesperson_email).toBe('deepak@jfll.com');
    });

    it('enforces mandatory notes for On Hold, No Response, and Not Interested', async () => {
      for (const st of MANDATORY_NOTE_STATUSES) {
        await expect(
          logApproachActivity('jfll_customer', 'cust_test_2', {
            action: 'Sent email',
            status: st,
            note: '   ',
          })
        ).rejects.toThrow(`Setting status to '${st}' requires an explanatory note.`);

        // Succeeds with valid note
        const ok = await logApproachActivity('jfll_customer', 'cust_test_2', {
          action: 'Sent email',
          status: st,
          note: `Detailed explanation for ${st}`,
        });
        expect(ok.current_status).toBe(st);
      }
    });

    it('enforces mandatory note when moving backward in the funnel', async () => {
      // Advance to In Progress (Rank 4)
      await logApproachActivity('jfll_customer', 'cust_test_3', {
        action: 'Held meeting',
        status: 'In Progress',
        note: 'Initial meeting done',
      });

      // Backward move to Contacted (Rank 1) without note must throw
      await expect(
        logApproachActivity('jfll_customer', 'cust_test_3', {
          action: 'Called customer',
          status: 'Contacted',
          note: '',
        })
      ).rejects.toThrow(/Moving status backward from 'In Progress' to 'Contacted' requires an explanatory note./);

      // Backward move with valid note succeeds
      const backOk = await logApproachActivity('jfll_customer', 'cust_test_3', {
        action: 'Called customer',
        status: 'Contacted',
        note: 'Client restructured procurement team; resetting outreach phase',
      });
      expect(backOk.current_status).toBe('Contacted');
    });

    it('converts customer to Active via dedicated workflow', async () => {
      const res = await convertClientToActive('jfll_customer', 'cust_test_4', {
        start_date: '2026-11-01',
        note: 'Contract executed for air cargo',
      });

      expect(res.current_status).toBe('Converted to Active');
      expect(res.is_active_converted).toBe(true);
      expect(res.conversion_start_date).toBe('2026-11-01');
      expect(res.logs.length).toBe(1);
      expect(res.logs[0].note).toContain('Effective start date: 2026-11-01');
      expect(res.logs[0].note).toContain('Contract executed for air cargo');
    });

    it('converts DataMyne lead to Active via dedicated workflow', async () => {
      const res = await convertClientToActive('datamyne', 'dm-lead-test-01', {
        start_date: '2026-11-15',
        note: 'Converted from cold trade lead to active air cargo shipper',
      });

      expect(res.current_status).toBe('Converted to Active');
      expect(res.is_active_converted).toBe(true);
      expect(res.conversion_start_date).toBe('2026-11-15');
      expect(res.logs.length).toBe(1);
      expect(res.logs[0].note).toContain('Effective start date: 2026-11-15');
      expect(res.logs[0].note).toContain('Converted from cold trade lead');
    });

    it('renders View, Logs (with ClipboardList), and Convert in DatamyneTable row, omitting Decision Makers from row', () => {
      const mockLead: DatamyneLead = {
        id: 'dm-test-101',
        company_name: 'TEST EXPORTER CORP',
        country: 'India',
        role: 'Exporter',
        transport_mode: 'Air',
        category: 'Perishables',
        subcategory: 'Fruits & Vegetables',
        contact_type: 'Both Phone & Email',
        phone: '+91 9820012345',
        email: 'sales@testexporter.com',
        tax_id: 'AAACT1234F',
        city: 'MUMBAI',
        address: 'Andheri East',
        pin_code: '400069',
        directors: 'Director Name',
        trade_lanes: 'India-UAE/Air',
        top_hs_codes: '08045020',
        total_shipments: 45,
        total_value_usd: 850000,
        latest_activity_date: '2026-03-01',
        dataset_type: 'valid',
      };

      const html = renderToString(
        <DatamyneTable
          leads={[mockLead]}
          rowSelection={{}}
          onRowSelectionChange={vi.fn()}
          onLeadClick={vi.fn()}
          onLogApproach={vi.fn()}
          onConvertToActive={vi.fn()}
          currentPage={1}
          totalPages={1}
          pageSize={25}
          totalItems={1}
          onPageChange={vi.fn()}
        />
      );

      // Kept relevant actions: View, Logs, Convert
      expect(html).toContain('View');
      expect(html).toContain('Logs');
      expect(html).toContain('Convert');
      // Replaced misleading phone call 'Approach' button with 'Logs'
      expect(html).not.toContain('<span>Approach</span>');
      // Decision Makers button moved from row into drawer
      expect(html).not.toContain('<span>Decision Makers</span>');
    });

    it('renders the latest logged approach note in the Sales Status column for cross-user visibility', async () => {
      // Simulate Snehal logging a note for a lead
      await logApproachActivity('datamyne', 'dm-test-jsw', {
        action: 'Called customer',
        status: 'Contacted',
        note: 'Snehal spoke with logistics procurement team regarding ocean rates.',
        company_name: 'TEST JSW CORP',
      });

      // Another lead record for the same company with a different ID
      const secondRecord = {
        id: 'dm-test-jsw-2',
        company_name: 'TEST JSW CORP',
        country: 'India',
        role: 'Importer',
        transport_mode: 'Ocean' as const,
        category: 'Engineering & Machinery',
        subcategory: 'Steel & Metals',
        contact_type: 'Phone Only',
        phone: '+91 9820012345',
        email: '',
        tax_id: '794007368',
        city: 'MUMBAI',
        address: 'Nariman Point',
        pin_code: '400021',
        directors: '',
        trade_lanes: 'GCR/Ocean',
        top_hs_codes: '72081000',
        total_shipments: 80,
        total_value_usd: 1200000,
        latest_activity_date: '2026-03-01',
        dataset_type: 'valid' as const,
      };

      const html = renderToString(
        <DatamyneTable
          leads={[secondRecord]}
          rowSelection={{}}
          onRowSelectionChange={vi.fn()}
          onLeadClick={vi.fn()}
          onLogApproach={vi.fn()}
          onConvertToActive={vi.fn()}
          currentPage={1}
          totalPages={1}
          pageSize={25}
          totalItems={1}
          onPageChange={vi.fn()}
        />
      );

      // Status badge resolved via company name matching
      expect(html).toContain('Contacted');
      // Latest note snippet rendered in Sales Status column
      expect(html).toContain('Snehal spoke with logistics procurement team');
    });
  });

  describe('CompactSalesApproachFilter Component', () => {
    it('renders all 9 compact status chips with their dots', () => {
      const html = renderToString(
        <CompactSalesApproachFilter
          selectedStatuses={[]}
          onToggleStatus={vi.fn()}
          onSelectStatuses={vi.fn()}
          onClear={vi.fn()}
        />
      );

      // Verify all 9 status labels are rendered
      expect(html).toContain('Not Contacted');
      expect(html).toContain('Contacted');
      expect(html).toContain('Report Generated');
      expect(html).toContain('Report Sent');
      expect(html).toContain('Working on It');
      expect(html).toContain('In Progress');
      expect(html).toContain('On Hold');
      expect(html).toContain('No Response');
      expect(html).toContain('Not Interested');
      expect(html).toContain('Converted to Active');

      // Verify preset micro-bar options
      expect(html).toContain('Pipeline');
      expect(html).toContain('New');
      expect(html).toContain('Active');
      expect(html).toContain('All');
    });

    it('highlights selected statuses with active styles and check icons', () => {
      const html = renderToString(
        <CompactSalesApproachFilter
          selectedStatuses={['Contacted', 'In Progress']}
          onToggleStatus={vi.fn()}
          onSelectStatuses={vi.fn()}
          onClear={vi.fn()}
        />
      );

      expect(html).toContain('2 of 10 selected');
      expect(html).toContain('Reset to all');
      expect(html).toContain('bg-blue-50');
      expect(html).toContain('bg-amber-50');
    });

    it('highlights the Pipeline preset tab when all pipeline statuses are selected', () => {
      const html = renderToString(
        <CompactSalesApproachFilter
          selectedStatuses={['Contacted', 'Report Generated', 'Report Sent', 'Working on It', 'In Progress']}
          onToggleStatus={vi.fn()}
          onSelectStatuses={vi.fn()}
          onClear={vi.fn()}
        />
      );

      expect(html).toContain('text-blue-700 shadow-2xs font-bold');
      expect(html).toContain('5 of 10 selected');
    });
  });

  describe('Sales Approach Filter Visibility Rules in JfllCustomerFilterSidebar', () => {
    it('hides the Sales Approach Status filter when on the Active Customer tab', () => {
      const html = renderToString(
        <JfllCustomerFilterSidebar
          filters={{ customerStatus: 'active' }}
          onToggleCustomerGroup={vi.fn()}
          onToggleType={vi.fn()}
          onToggleCreditStatus={vi.fn()}
          onToggleSalesPerson={vi.fn()}
          onToggleRevenueRange={vi.fn()}
          onToggleApproachStatus={vi.fn()}
          onToggleContactOption={vi.fn()}
          onClearAll={vi.fn()}
        />
      );

      // Verify other standard filters exist
      expect(html).toContain('Customer Group');
      expect(html).toContain('Contact Readiness');

      // Verify Sales Approach Status is NOT displayed
      expect(html).not.toContain('Sales Approach Status');
    });

    it('displays the Sales Approach Status filter when on the Inactive Customer tab', () => {
      const html = renderToString(
        <JfllCustomerFilterSidebar
          filters={{ customerStatus: 'inactive' }}
          onToggleCustomerGroup={vi.fn()}
          onToggleType={vi.fn()}
          onToggleCreditStatus={vi.fn()}
          onToggleSalesPerson={vi.fn()}
          onToggleRevenueRange={vi.fn()}
          onToggleApproachStatus={vi.fn()}
          onToggleContactOption={vi.fn()}
          onClearAll={vi.fn()}
        />
      );

      expect(html).toContain('Sales Approach Status');
    });

    it('displays the Sales Approach Status filter when on the All Customers tab', () => {
      const html = renderToString(
        <JfllCustomerFilterSidebar
          filters={{ customerStatus: 'all' }}
          onToggleCustomerGroup={vi.fn()}
          onToggleType={vi.fn()}
          onToggleCreditStatus={vi.fn()}
          onToggleSalesPerson={vi.fn()}
          onToggleRevenueRange={vi.fn()}
          onToggleApproachStatus={vi.fn()}
          onToggleContactOption={vi.fn()}
          onClearAll={vi.fn()}
        />
      );

      expect(html).toContain('Sales Approach Status');
    });
  });

  describe('Approach Outbox Offline Sync Suite', () => {
    it('enqueues pending logs when offline and successfully syncs to server when back online', async () => {
      // 1. Initial outbox should be empty
      expect(getPendingOutbox()).toEqual([]);

      // 2. Mock offline fetch failure during logApproachActivity
      const originalFetch = globalThis.fetch;
      globalThis.fetch = vi.fn().mockRejectedValue(new Error('Network offline'));

      try {
        const result = await logApproachActivity('jfll_customer', 'cust_outbox_1', {
          action: 'Called customer',
          status: 'Contacted',
          note: 'Follow up call offline',
        });
        expect(result.is_offline_pending).toBe(true);

        // Verify item was queued in outbox
        const outbox = getPendingOutbox();
        expect(outbox.length).toBe(1);
        expect(outbox[0].entityId).toBe('cust_outbox_1');
        expect(outbox[0].type).toBe('log');

        // 3. Mock online server recovery
        globalThis.fetch = vi.fn().mockResolvedValue({
          ok: true,
          status: 200,
          json: async () => ({ success: true }),
        } as unknown as Response);

        // Run sync
        const syncedCount = await syncPendingApproachOutbox();
        expect(syncedCount).toBe(1);

        // Outbox should now be empty
        expect(getPendingOutbox()).toEqual([]);
      } finally {
        globalThis.fetch = originalFetch;
      }
    });

    it('enqueues active conversion and syncs to backend on recovery', async () => {
      const originalFetch = globalThis.fetch;
      globalThis.fetch = vi.fn().mockRejectedValue(new Error('Network offline'));

      try {
        await convertClientToActive('jfll_customer', 'cust_outbox_2', {
          start_date: '2026-11-01',
          note: 'Contract signed offline',
        });

        const outbox = getPendingOutbox();
        expect(outbox.some((item) => item.entityId === 'cust_outbox_2' && item.type === 'convert')).toBe(true);

        // Mock server recovery
        globalThis.fetch = vi.fn().mockResolvedValue({
          ok: true,
          status: 200,
          json: async () => ({ success: true }),
        } as unknown as Response);

        const syncedCount = await syncPendingApproachOutbox();
        expect(syncedCount).toBeGreaterThanOrEqual(1);
        expect(getPendingOutbox()).toEqual([]);
      } finally {
        globalThis.fetch = originalFetch;
      }
    });

    it('discards permanently rejected 4xx items from outbox to prevent infinite error loops', async () => {
      const originalFetch = globalThis.fetch;
      globalThis.fetch = vi.fn().mockRejectedValue(new Error('Network offline'));

      try {
        await logApproachActivity('jfll_customer', 'cust_outbox_invalid', {
          action: 'Called customer',
          status: 'Contacted',
          note: 'Invalid offline transition',
        });

        const outbox = getPendingOutbox();
        expect(outbox.some((item) => item.entityId === 'cust_outbox_invalid')).toBe(true);

        // Mock server rejection with 422 Unprocessable Entity (permanent rejection)
        globalThis.fetch = vi.fn().mockResolvedValue({
          ok: false,
          status: 422,
          statusText: 'Unprocessable Entity',
          json: async () => ({ detail: 'Transition requires manager approval' }),
        } as unknown as Response);

        const syncedCount = await syncPendingApproachOutbox();
        expect(syncedCount).toBe(0);
        // Outbox must have discarded the 422 item rather than looping forever
        expect(getPendingOutbox()).toEqual([]);
      } finally {
        globalThis.fetch = originalFetch;
      }
    });

    it('enforces MAX_OUTBOX_QUEUE FIFO bound of 200 items to protect localStorage quota', async () => {
      const originalFetch = globalThis.fetch;
      // Offline mode
      globalThis.fetch = vi.fn().mockRejectedValue(new Error('Network error'));

      try {
        // Enqueue 220 items
        for (let i = 1; i <= 220; i++) {
          await logApproachActivity('datamyne', `lead_bounded_${i}`, {
            action: 'Sent email',
            status: 'In Progress',
            note: `Offline note ${i}`,
          });
        }

        const outbox = getPendingOutbox();
        expect(outbox.length).toBe(200);
        // The first 20 items (lead_bounded_1 .. lead_bounded_20) should have been FIFO evicted
        expect(outbox[0].entityId).toBe('lead_bounded_21');
        expect(outbox[outbox.length - 1].entityId).toBe('lead_bounded_220');
      } finally {
        globalThis.fetch = originalFetch;
      }
    });

    it('dispatches APPROACH_STATUS_CHANGED_EVENT when fetchBulkStatuses successfully retrieves server statuses', async () => {
      const originalFetch = globalThis.fetch;
      const originalWindow = (globalThis as any).window;
      const eventSpy = vi.fn();

      const listeners: Record<string, Function[]> = {};
      (globalThis as any).window = {
        addEventListener: (event: string, fn: Function) => {
          listeners[event] = listeners[event] || [];
          listeners[event].push(fn);
        },
        removeEventListener: (event: string, fn: Function) => {
          listeners[event] = (listeners[event] || []).filter((f) => f !== fn);
        },
        dispatchEvent: (event: any) => {
          (listeners[event?.type || event] || []).forEach((fn) => fn(event));
          eventSpy(event);
          return true;
        },
      };

      (globalThis as any).window.addEventListener(APPROACH_STATUS_CHANGED_EVENT, eventSpy);

      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          entity_type: 'datamyne',
          total_tracked: 1,
          statuses: { 'dm-test-123': 'In Progress' },
        }),
      } as unknown as Response);

      try {
        const statuses = await fetchBulkStatuses('datamyne');
        expect(statuses['dm-test-123']).toBe('In Progress');
        expect(eventSpy).toHaveBeenCalled();
      } finally {
        (globalThis as any).window = originalWindow;
        globalThis.fetch = originalFetch;
      }
    });
  });

  describe('Bulk Statuses Persistence & Storage Lifecycle', () => {
    it('persists retrieved bulk statuses, notes, and company mappings into sessionStorage', async () => {
      const originalFetch = globalThis.fetch;
      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          entity_type: 'datamyne',
          total_tracked: 2,
          statuses: { 'dm-101': 'Working on It', 'dm-102': 'Contacted' },
          notes: { 'dm-101': 'Sent rate card', 'dm-102': 'Follow up next week' },
          company_statuses: { 'acme ocean lines': 'Working on It', 'beta air cargo': 'Contacted' },
          company_notes: { 'acme ocean lines': 'Sent rate card', 'beta air cargo': 'Follow up next week' },
        }),
      } as unknown as Response);

      try {
        const statuses = await fetchBulkStatuses('datamyne');
        expect(statuses['dm-101']).toBe('Working on It');

        // Verify data was persisted to sessionStorage under jfll_bulk_approach_datamyne
        const storedRaw = sessionStorage.getItem(getBulkApproachStorageKey('datamyne'));
        expect(storedRaw).toBeTruthy();
        const parsed = JSON.parse(storedRaw!);
        expect(parsed.statuses['dm-101']).toBe('Working on It');
        expect(parsed.statuses['dm-102']).toBe('Contacted');
        expect(parsed.notes['dm-101']).toBe('Sent rate card');
        expect(parsed.company_statuses['acme ocean lines']).toBe('Working on It');
        expect(parsed.company_notes['beta air cargo']).toBe('Follow up next week');
      } finally {
        globalThis.fetch = originalFetch;
      }
    });

    it('falls back to localStorage when sessionStorage throws an error', async () => {
      const originalFetch = globalThis.fetch;
      const originalSetItem = sessionStorage.setItem;
      sessionStorage.setItem = vi.fn().mockImplementation(() => {
        throw new Error('QuotaExceededError: sessionStorage quota exceeded');
      });

      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          entity_type: 'jfll_customer',
          total_tracked: 1,
          statuses: { 'cust-fb-1': 'In Progress' },
          notes: { 'cust-fb-1': 'Contract under review' },
          company_statuses: { 'fallback logistics ltd': 'In Progress' },
          company_notes: { 'fallback logistics ltd': 'Contract under review' },
        }),
      } as unknown as Response);

      try {
        await fetchBulkStatuses('jfll_customer');

        // Check fallback in localStorage
        const storedLocal = localStorage.getItem(getBulkApproachStorageKey('jfll_customer'));
        expect(storedLocal).toBeTruthy();
        const parsed = JSON.parse(storedLocal!);
        expect(parsed.statuses['cust-fb-1']).toBe('In Progress');
        expect(parsed.company_statuses['fallback logistics ltd']).toBe('In Progress');
        expect(parsed.notes['cust-fb-1']).toBe('Contract under review');
      } finally {
        sessionStorage.setItem = originalSetItem;
        globalThis.fetch = originalFetch;
      }
    });

    it('resolves getCachedApproachStatus from sessionStorage when in-memory cache is empty', () => {
      // Seed sessionStorage directly
      savePersistedBulkData('datamyne', {
        statuses: { 'dm-stored-99': 'Report Sent' },
        company_statuses: { 'zenith freight forwarding': 'Working on It' },
      });

      // Clear volatile in-memory caches
      clearCachedBulkStatuses();

      // Resolve by entity ID
      const statusById = getCachedApproachStatus('datamyne', 'dm-stored-99');
      expect(statusById).toBe('Report Sent');

      // Resolve by company name
      const statusByCompany = getCachedApproachStatus('datamyne', 'unknown-id', 'Zenith Freight Forwarding');
      expect(statusByCompany).toBe('Working on It');
    });

    it('resolves getCachedApproachStatus from localStorage fallback when sessionStorage is empty', () => {
      // Ensure sessionStorage is empty
      sessionStorage.clear();

      // Seed localStorage
      localStorage.setItem(
        getBulkApproachStorageKey('jfll_customer'),
        JSON.stringify({
          statuses: { 'cust-local-77': 'On Hold' },
          notes: { 'cust-local-77': 'Budget postponed' },
          company_statuses: { 'pacific express': 'On Hold' },
          company_notes: { 'pacific express': 'Budget postponed' },
        })
      );

      // Clear in-memory caches
      clearCachedBulkStatuses();

      // Verify resolution via localStorage fallback
      expect(getCachedApproachStatus('jfll_customer', 'cust-local-77')).toBe('On Hold');
      expect(getCachedApproachStatus('jfll_customer', 'non-existent', 'PACIFIC EXPRESS')).toBe('On Hold');
    });

    it('resolves getCachedApproachLatestNote from persisted storage when in-memory cache is empty', () => {
      savePersistedBulkData('datamyne', {
        statuses: { 'dm-note-1': 'In Progress' },
        notes: { 'dm-note-1': 'Sent customized reefer container schedule' },
        company_statuses: { 'cold chain logistics': 'In Progress' },
        company_notes: { 'cold chain logistics': 'Sent customized reefer container schedule' },
      });

      clearCachedBulkStatuses();

      expect(getCachedApproachLatestNote('datamyne', 'dm-note-1')).toBe(
        'Sent customized reefer container schedule'
      );
      expect(
        getCachedApproachLatestNote('datamyne', 'unknown-lead', 'Cold Chain Logistics')
      ).toBe('Sent customized reefer container schedule');
    });

    it('hydrates in-memory bulk cache via hydrateBulkCaches', () => {
      savePersistedBulkData('jfll_customer', {
        statuses: { 'cust-hyd-1': 'Contacted' },
        notes: { 'cust-hyd-1': 'Introductory email sent' },
        company_statuses: { 'hydrated motors': 'Contacted' },
        company_notes: { 'hydrated motors': 'Introductory email sent' },
      });

      clearCachedBulkStatuses();

      hydrateBulkCaches();

      expect(getCachedApproachStatus('jfll_customer', 'cust-hyd-1')).toBe('Contacted');
      expect(getCachedApproachLatestNote('jfll_customer', 'cust-hyd-1')).toBe('Introductory email sent');
      expect(getCachedApproachStatus('jfll_customer', 'cust-other', 'Hydrated Motors')).toBe('Contacted');
    });

    it('updates persisted storage when a new approach activity is logged', async () => {
      const res = await logApproachActivity('jfll_customer', 'cust-persist-act', {
        action: 'Held meeting',
        status: 'In Progress',
        note: 'Meeting conducted with operations team',
        company_name: 'Starlight Global',
      });

      expect(res.current_status).toBe('In Progress');

      const persisted = loadPersistedBulkData('jfll_customer');
      expect(persisted).toBeTruthy();
      expect(persisted?.statuses['cust-persist-act']).toBe('In Progress');
      expect(persisted?.notes['cust-persist-act']).toBe('Meeting conducted with operations team');
      expect(persisted?.company_statuses['starlight global']).toBe('In Progress');
      expect(persisted?.company_notes['starlight global']).toBe('Meeting conducted with operations team');
    });

    it('logApproachActivity throws HTTP 403 Forbidden with server detail without caching to localStorage', async () => {
      const originalFetch = globalThis.fetch;
      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        statusText: 'Forbidden',
        json: async () => ({ detail: 'Only coordinators and administrators can log activity for this lead' }),
      } as unknown as Response);

      try {
        await expect(
          logApproachActivity('jfll_customer', 'cust_err_403', {
            action: 'Called customer',
            status: 'Contacted',
            note: 'Tried outreach',
          })
        ).rejects.toThrow('Only coordinators and administrators can log activity for this lead');

        // Confirm outbox does NOT contain this rejected item
        const outbox = getPendingOutbox();
        expect(outbox.some((item) => item.entityId === 'cust_err_403')).toBe(false);
      } finally {
        globalThis.fetch = originalFetch;
      }
    });

    it('convertClientToActive throws HTTP 403 Forbidden with server detail without caching to localStorage', async () => {
      const originalFetch = globalThis.fetch;
      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        statusText: 'Forbidden',
        json: async () => ({ detail: 'Permission denied: Coordinator role required for active conversion' }),
      } as unknown as Response);

      try {
        await expect(
          convertClientToActive('jfll_customer', 'cust_convert_403', {
            start_date: '2026-12-01',
            note: 'Contract executed',
          })
        ).rejects.toThrow('Permission denied: Coordinator role required for active conversion');

        const outbox = getPendingOutbox();
        expect(outbox.some((item) => item.entityId === 'cust_convert_403')).toBe(false);
      } finally {
        globalThis.fetch = originalFetch;
      }
    });
  });

  describe('User-scoped cache isolation', () => {
    it('namespaces storage keys by normalized user email and falls back to anon', () => {
      const mockedGetStoredSession = vi.mocked(getStoredSession);
      const originalImpl = mockedGetStoredSession.getMockImplementation();

      try {
        mockedGetStoredSession.mockReturnValue({
          email: '  Alice.Smith@JFLL.COM ',
          name: 'Alice',
          role: 'Sales Coordinator',
          token: 'token-a',
        });
        expect(getBulkApproachStorageKey('datamyne')).toBe('jfll_bulk_approach_alice.smith@jfll.com_datamyne');

        mockedGetStoredSession.mockReturnValue(null);
        expect(getBulkApproachStorageKey('datamyne')).toBe('jfll_bulk_approach_anon_datamyne');
      } finally {
        if (originalImpl) {
          mockedGetStoredSession.mockImplementation(originalImpl);
        }
      }
    });

    it('isolates in-memory and localStorage caches when switching users without leaking previous user status', async () => {
      const mockedGetStoredSession = vi.mocked(getStoredSession);
      const originalImpl = mockedGetStoredSession.getMockImplementation();

      try {
        // User A logs an offline approach activity
        mockedGetStoredSession.mockReturnValue({
          email: 'user-a@jfll.com',
          name: 'User A',
          role: 'Sales Coordinator',
          token: 'token-a',
        });

        await logApproachActivity('datamyne', 'dm_iso_1', {
          action: 'Called customer',
          status: 'Working on It',
          note: 'User A private note',
          company_name: 'Isolation Corp',
        });

        expect(getCachedApproachStatus('datamyne', 'dm_iso_1')).toBe('Working on It');
        expect(getCachedApproachLatestNote('datamyne', 'dm_iso_1')).toBe('User A private note');
        expect(getPendingOutbox().some((item) => item.entityId === 'dm_iso_1')).toBe(true);

        // Switch to User B without calling clearApproachLogCaches
        mockedGetStoredSession.mockReturnValue({
          email: 'user-b@jfll.com',
          name: 'User B',
          role: 'Sales Coordinator',
          token: 'token-b',
        });

        // User B must not see User A's in-memory or persisted status/note/outbox
        expect(getCachedApproachStatus('datamyne', 'dm_iso_1', 'Isolation Corp')).toBe('Not Contacted');
        expect(getCachedApproachLatestNote('datamyne', 'dm_iso_1', 'Isolation Corp')).toBe('—');
        expect(getPendingOutbox().some((item) => item.entityId === 'dm_iso_1')).toBe(false);

        // Switch back to User A and verify User A's persisted state is still intact
        mockedGetStoredSession.mockReturnValue({
          email: 'user-a@jfll.com',
          name: 'User A',
          role: 'Sales Coordinator',
          token: 'token-a',
        });
        expect(getCachedApproachStatus('datamyne', 'dm_iso_1')).toBe('Working on It');

        // Purge after session is cleared (simulating logout)
        mockedGetStoredSession.mockReturnValue(null);
        clearApproachLogCaches(true);

        mockedGetStoredSession.mockReturnValue({
          email: 'user-a@jfll.com',
          name: 'User A',
          role: 'Sales Coordinator',
          token: 'token-a',
        });
        expect(getCachedApproachStatus('datamyne', 'dm_iso_1')).toBe('Not Contacted');
      } finally {
        if (originalImpl) {
          mockedGetStoredSession.mockImplementation(originalImpl);
        }
      }
    });
  });
});
