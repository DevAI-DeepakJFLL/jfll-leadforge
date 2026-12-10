import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderToString } from 'react-dom/server';
import { ReportView } from '../components/views/ReportView';
import { createEmptyReportDraft, saveDraftToSession } from '../services/reportService';
import { SESSION_REVOKED_EVENT, SESSION_SUPERSEDED_EVENT } from '../services/authService';

describe('ReportView Component Suite', () => {
  it('renders company selector, search input, and generate button in empty initial state', () => {
    const html = renderToString(
      <ReportView initialCompany="" />
    );

    expect(html).toContain('Client Report Generator');
    expect(html).toContain('Search company name');
    expect(html).toContain('Generate Report');
  });

  it('renders full 4-section executive briefing canvas when report data is provided', () => {
    const draft = createEmptyReportDraft('Titan Laboratories Pvt Ltd', 'Sweety / Mumbai', 'Tyra Theknath');
    draft.section_2_trade_lane.total_shipments = 130;
    draft.section_2_trade_lane.total_value_usd = 8341160.3;

    const html = renderToString(
      <ReportView initialReport={draft} />
    );

    // Document header
    expect(html).toContain('CLIENT REPORT');
    expect(html).toContain('Titan Laboratories Pvt Ltd');
    expect(html).toContain('Sweety / Mumbai');
    expect(html).toContain('Tyra Theknath');

    // 4 sections
    expect(html).toContain('1 · Company Background');
    expect(html).toContain('Corporate / Registered Address');
    expect(html).toContain('2 · Trade Lane');
    expect(html).toContain('Commodity');
    expect(html).toContain('3 · JFLL Fit');
    expect(html).toContain('4 · Decision-Makers / Logistics Contacts');

    // Export actions
    expect(html).toContain('Export Word (.docx)');
    // Permanently disabled Gemini enrichment button stays hidden until active
    expect(html).not.toContain('Enrich with Gemini (Web)');
    expect(html).toContain('JFLL strength');
    expect(html).not.toContain('Cargo → JFLL strength');
  });

  it('renders contacts table with interactive add button affordance', () => {
    const draft = createEmptyReportDraft('Megafine Pharma');
    const html = renderToString(
      <ReportView initialReport={draft} />
    );

    expect(html).toContain('Name');
    expect(html).toContain('Designation / Role');
    expect(html).toContain('Phone');
    expect(html).toContain('Email ID');
    expect(html).toContain('Notes / Provenance');
    expect(html).toContain('Add Contact');
    // Accessible table actions header
    expect(html).toContain('Actions</span>');
  });

  it('renders Section 4 with mb-8 bottom margin for vertical spacing above section 5', () => {
    const draft = createEmptyReportDraft('Titan Laboratories');
    const html = renderToString(<ReportView initialReport={draft} />);
    expect(html).toContain('4 · Decision-Makers / Logistics Contacts');
    expect(html).toMatch(/<section class="[^"]*mb-8[^"]*"[^>]*>[\s\S]*?4 · Decision-Makers/);
  });

  it('renders remove section buttons and keeps notes column visible in UI', () => {
    const draft = createEmptyReportDraft('Titan Laboratories Pvt Ltd');
    draft.section_4_contacts = [
      {
        name: 'John Doe',
        designation: 'VP Supply Chain',
        phone: '+91 98200 12345',
        email: 'john.doe@titanlab.com',
        notes: 'Apollo verified director',
      },
    ];

    const html = renderToString(<ReportView initialReport={draft} />);

    // Section removal trash buttons exist for sections
    expect(html).toContain('aria-label="Remove section 1 · Company Background"');
    expect(html).toContain('aria-label="Remove section 2 · Trade Lane &amp; Commodity"');
    expect(html).toContain('aria-label="Remove section 3 · JFLL Fit — Why Us"');
    expect(html).toContain('aria-label="Remove section 4 · Decision-Makers / Logistics Contacts"');
    expect(html).toContain('aria-label="Remove section 5 · Sales Executive Feedback &amp; Action Plan"');

    // UI maintains Notes / Provenance column and value
    expect(html).toContain('Notes / Provenance');
    expect(html).toContain('Apollo verified director');
    // Dedicated phone and email values rendered
    expect(html).toContain('+91 98200 12345');
    expect(html).toContain('john.doe@titanlab.com');
  });

  it('omits 0 shipments · $0.00 USD badge in Section 2 when trade metrics are zero or unlisted', () => {
    const draft = createEmptyReportDraft('Unpublished SME Target');
    draft.section_2_trade_lane.total_shipments = 0;
    draft.section_2_trade_lane.total_value_usd = 0.0;

    const html = renderToString(<ReportView initialReport={draft} />);
    expect(html).not.toContain('0 shipments · $0.00 USD');
  });

  it('renders official Jet Freight branding, accessible form linkages, and excludes internal sprint labels', () => {
    const draft = createEmptyReportDraft('Titan Laboratories Pvt Ltd');
    const html = renderToString(<ReportView initialReport={draft} />);

    // Official JFLL branding
    expect(html).toContain('src="/assets/jfll-logo.jpeg"');
    expect(html).toContain('Jet Freight Logistics Ltd · BSE/NSE: JETFREIGHT · ISO 9001:2015');

    // No internal sprint tags
    expect(html).not.toContain('Phase 2 Feature');

    // Accessible htmlFor and id linkages
    expect(html).toContain('for="sec1-what-they-do"');
    expect(html).toContain('id="sec1-what-they-do"');
    expect(html).toContain('for="sec2-origin-dest"');
    expect(html).toContain('id="sec2-origin-dest"');
    expect(html).toContain('for="sec3-cargo-strength"');
    expect(html).toContain('id="sec3-cargo-strength"');
    expect(html).toContain('for="company-search-input"');
    expect(html).toContain('id="company-search-input"');
  });

  it('renders Web Grounded Gemini 3.8 Flash badge when report data is web grounded', () => {
    const draft = createEmptyReportDraft('Sunrise Global Exports');
    draft.header.web_grounded = true;

    const html = renderToString(<ReportView initialReport={draft} />);
    expect(html).toContain('Web Grounded · Gemini 3.8 Flash');
  });

  it('renders Section 5 sales executive feedback with structured fields and copy feedback button', () => {
    const draft = createEmptyReportDraft('Titan Laboratories Pvt Ltd');
    draft.section_5_feedback.meeting_takeaways = 'Needs refrigerated 2-8C air container';
    draft.section_5_feedback.preferred_carriers = 'Emirates SkyCargo';
    draft.section_5_feedback.target_pricing = '$3.20/kg';
    draft.section_5_feedback.next_action_followup = 'Proposal by Tuesday';

    const html = renderToString(<ReportView initialReport={draft} />);

    // Section 5 title and action
    expect(html).toContain('5 · Sales Executive Feedback &amp; Action Plan');
    expect(html).toContain('Copy Feedback');

    // Structured row labels
    expect(html).toContain('Meeting Takeaways &amp; Client Needs');
    expect(html).toContain('Preferred Carriers / Lines');
    expect(html).toContain('Target Rates / Pricing Notes');
    expect(html).toContain('Next Action &amp; Follow-up Date');

    // Values rendered in HTML inputs/textareas
    expect(html).toContain('Needs refrigerated 2-8C air container');
    expect(html).toContain('Emirates SkyCargo');
    expect(html).toContain('$3.20/kg');
    expect(html).toContain('Proposal by Tuesday');
  });

  it('disables Word export and shows viewing mode badge for Viewer role users', () => {
    const draft = createEmptyReportDraft('Titan Laboratories Pvt Ltd');
    const viewerUser = { email: 'viewer@jfll.com', name: 'Viewer Person', role: 'Viewer', token: 'tok' };
    const html = renderToString(<ReportView initialReport={draft} currentUser={viewerUser} />);

    expect(html).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(html).toContain('Export Word (.docx)');
    expect(html).toContain('cursor-not-allowed');
  });

  it('renders ReportView with initial company, lead id, and source correctly', () => {
    const html = renderToString(
      <ReportView
        initialCompany="Baumer s.r.l."
        initialLeadId="556997827369642521126300"
        initialSource="apollo"
      />
    );

    expect(html).toContain('Client Report Generator');
    expect(html).toContain('Baumer s.r.l.');
  });

  it('renders "Checking from Apollo…" loader in Section 4 while decision makers are fetching', () => {
    const html = renderToString(
      <ReportView
        initialCompany="Titan Laboratories Pvt Ltd"
        initialIsLoading={true}
      />
    );

    expect(html).toContain('Checking from Apollo…');
    expect(html).toContain('Cross-referencing verified CXOs, Directors, and Logistics Decision-Makers');
    expect(html).not.toContain('Add Contact');
  });

  it('highlights updated contact rows in Section 4 with priority ranking and excludes separate outreach banner', () => {
    const draft = createEmptyReportDraft('Titan Laboratories Pvt Ltd');
    draft.section_4_contacts = [
      {
        name: 'Sweety Theknath',
        designation: 'Logistics Manager',
        phone: '+91 98200 54321',
        email: 'sweety@titanlab.com',
        notes: 'Sales verified direct contact',
        is_manually_edited: true,
      },
      {
        name: 'Customs Filing Desk',
        designation: 'Corporate Agent',
        phone: '',
        email: 'info@titanlab.com',
        notes: 'Filing entry',
      },
    ];

    const html = renderToString(<ReportView initialReport={draft} />);

    // Top separate outreach block dropped
    expect(html).not.toContain('Actionable Executive Outreach');

    // Section 4 in place as-is
    expect(html).toContain('4 · Decision-Makers / Logistics Contacts');
    expect(html).toContain('1 Sales Verified');

    // Section 4 table has Priority column & badges
    expect(html).toContain('title="Approach Priority Order">Priority</th>');
    expect(html).toContain('#1');
    expect(html).toContain('#2');
    expect(html).toContain('aria-label="Move contact Sweety Theknath up priority"');
    expect(html).toContain('aria-label="Move contact Sweety Theknath down priority"');

    // Updated contact row highlighted directly in Section 4 table
    expect(html).toContain('border-l-emerald-600');
    expect(html).toContain('title="Updated by sales team"');
    expect(html).toContain('Updated');
  });

  describe('Task 9: ReportView Error Preservation & Normal Re-Login', () => {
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

    const flush = async () => {
      await Promise.resolve();
      await Promise.resolve();
      await new Promise((r) => setTimeout(r, 0));
    };

    const originalWindow = (globalThis as any).window;
    const originalDocument = (globalThis as any).document;
    const originalFetch = globalThis.fetch;
    const originalSessionStorage = (globalThis as any).sessionStorage;
    const store: Record<string, string> = {};

    beforeEach(() => {
      Object.keys(store).forEach((k) => delete store[k]);
      const mockStorage = {
        getItem: (k: string) => store[k] ?? null,
        setItem: (k: string, v: string) => { store[k] = v; },
        removeItem: (k: string) => { delete store[k]; },
        clear: () => { Object.keys(store).forEach((k) => delete store[k]); },
      };
      (globalThis as any).sessionStorage = mockStorage;
      (globalThis as any).window = {
        sessionStorage: mockStorage,
        dispatchEvent: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      };
      (globalThis as any).document = {
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      };
    });

    afterEach(() => {
      globalThis.fetch = originalFetch;
      (globalThis as any).window = originalWindow;
      (globalThis as any).document = originalDocument;
      (globalThis as any).sessionStorage = originalSessionStorage;
    });

    it('preserves matching pre-seeded customs contacts in prev draft when report generation fails', async () => {
      const preSeeded = createEmptyReportDraft('Titan Laboratories Pvt Ltd', 'Mumbai Branch', 'Sales Team', [
        {
          name: 'Customs Filing Desk',
          designation: 'Customs Contact',
          phone: '+91 98200 12345',
          email: 'customs@titanlab.com',
          notes: 'Customs Filing',
        },
      ]);
      saveDraftToSession(preSeeded);

      globalThis.fetch = vi.fn().mockRejectedValue(new Error('Network offline'));

      const view = renderInteractive(ReportView, {
        initialCompany: 'Titan Laboratories Pvt Ltd',
      });
      await flush();

      const contactInputs = findElements(
        view.getTree(),
        (el) => el.type === 'input' && el.props['aria-label'] === 'Contact 1 Name'
      );
      expect(contactInputs.length).toBe(1);
      expect(contactInputs[0].props.value).toBe('Customs Filing Desk');
      view.unmount();
    });

    it('triggers normal re-login flow instead of dispatching leadforge:session-superseded on auth errors', async () => {
      const dispatchedEvents: string[] = [];
      (globalThis as any).window.dispatchEvent = vi.fn((evt: any) => {
        dispatchedEvents.push(evt?.type || String(evt));
        return true;
      });

      globalThis.fetch = vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        json: async () => ({ detail: 'Invalid or expired session' }),
      } as unknown as Response);

      const view = renderInteractive(ReportView, {
        initialCompany: 'Titan Laboratories Pvt Ltd',
      });
      await flush();

      const signInBtn = findElements(
        view.getTree(),
        (el) => el.type === 'button' && extractText(el).includes('Sign In Again')
      )[0];
      expect(signInBtn).toBeDefined();
      signInBtn.props.onClick();

      expect(dispatchedEvents).not.toContain(SESSION_SUPERSEDED_EVENT);
      expect(dispatchedEvents).toContain(SESSION_REVOKED_EVENT);
      view.unmount();
    });
  });
});
