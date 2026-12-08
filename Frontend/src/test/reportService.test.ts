import { describe, it, expect, vi, beforeEach } from 'vitest';
import {
  fetchReportCompanySuggestions,
  generateClientReport,
  downloadClientReportDocx,
  createEmptyReportDraft,
  enrichClientReportWithWeb,
  normalizeReportResponse,
  saveDraftToSession,
  loadDraftFromSession,
} from '../services/reportService';
import { ClientReportData } from '../types/report';
import { API_BASE_URL } from '@/config/api';

describe('Report Service Suite', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('createEmptyReportDraft creates a valid blank briefing structure with clean empty contacts', () => {
    const draft = createEmptyReportDraft('Acme Corp', 'Utkarsha / Mumbai', 'Tyra Theknath');
    expect(draft.header.company_name).toBe('Acme Corp');
    expect(draft.header.prepared_for).toBe('Utkarsha / Mumbai');
    expect(draft.header.prepared_by).toBe('Tyra Theknath');
    expect(draft.section_1_background.what_they_do).toBeDefined();
    expect(draft.section_2_trade_lane.total_shipments).toBe(0);
    expect(draft.section_3_jfll_fit.cargo_strength).toBeDefined();
    expect(draft.section_4_contacts).toEqual([]);
  });

  it('createEmptyReportDraft defaults to Commercial Sales Division and Jet Freight Sales Team', () => {
    const draft = createEmptyReportDraft('Acme Corp');
    expect(draft.header.prepared_for).toBe('Commercial Sales Division');
    expect(draft.header.prepared_by).toBe('Jet Freight Sales Team');
    expect(draft.section_4_contacts).toEqual([]);
  });

  it('fetchReportCompanySuggestions queries API successfully', async () => {
    const mockSuggestions = [
      { id: 'dm-val-01410', company_name: 'TITAN LABORATORIES PVT LTD', city: 'MUMBAI', country: 'India', total_shipments: 130, total_value_usd: 8341160.3, category: 'Chemicals & Materials' }
    ];

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => mockSuggestions,
    } as Response);

    const results = await fetchReportCompanySuggestions('Titan');
    expect(results).toEqual(mockSuggestions);
    expect(globalThis.fetch).toHaveBeenCalledWith(`${API_BASE_URL}/api/v1/reports/companies?q=Titan&limit=10`, expect.any(Object));
  });

  it('generateClientReport calls backend API and returns structured report data', async () => {
    const mockReport: ClientReportData = {
      lead_id: 'dm-val-00845',
      header: {
        title: 'CLIENT REPORT · PROSPECT BRIEF',
        company_name: 'MEGA FINE PHARMA PVT LTD',
        subtitle: 'API & advanced-intermediate manufacturer–exporter',
        prepared_for: 'Mumbai Sales Branch',
        prepared_by: 'Tyra Theknath',
        date: '07-11-2026',
      },
      section_1_background: {
        what_they_do: 'Manufacturer of APIs',
        hq_facilities: 'Mumbai',
        export_markets: 'Global',
        scale_credibility: 'USFDA Approved',
      },
      section_2_trade_lane: {
        origin_destination: 'Mumbai -> Global',
        commodity: 'APIs',
        primary_mode: 'AIR',
        special_handling: 'IATA DG',
        total_shipments: 237,
        total_value_usd: 7859897.1,
        lading_port: 'INBOM4',
      },
      section_3_jfll_fit: {
        cargo_strength: 'Multimodal air fit',
        pitch_angle: 'IATA DG handling',
      },
      section_4_contacts: [
        { name: 'General', designation: 'HQ', contact_info: 'info@megafine.in', notes: 'Primary' }
      ],
      section_5_feedback: {
        meeting_takeaways: 'Met with logistics head',
        preferred_carriers: 'Air India',
        target_pricing: '$3.00/kg',
        next_action_followup: 'Submit quote',
      },
    };

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => mockReport,
    } as Response);

    const report = await generateClientReport({
      company_name_or_id: 'Megafine',
      prepared_for: 'Mumbai Sales Branch',
      prepared_by: 'Tyra Theknath',
    });

    expect(report.header.company_name).toBe('MEGA FINE PHARMA PVT LTD');
    expect(report.section_2_trade_lane.total_shipments).toBe(237);
    expect(globalThis.fetch).toHaveBeenCalledWith(`${API_BASE_URL}/api/v1/reports/generate`, expect.any(Object));
  });

  it('generateClientReport throws when backend is offline so caller can handle fallback and alert user', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new Error('Network offline'));

    await expect(
      generateClientReport({
        company_name_or_id: 'Titan Laboratories',
      })
    ).rejects.toThrow('Network offline');
  });

  it('downloadClientReportDocx triggers file download from API safely', async () => {
    const mockBlob = new Blob(['mock-docx-binary'], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' });

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      blob: async () => mockBlob,
    } as Response);

    const mockReport = createEmptyReportDraft('Titan Laboratories');
    await downloadClientReportDocx(mockReport);

    expect(globalThis.fetch).toHaveBeenCalledWith(`${API_BASE_URL}/api/v1/reports/export-docx`, expect.any(Object));
  });

  it('enrichClientReportWithWeb calls /enrich-web endpoint with auth and returns enriched report', async () => {
    const mockDraft = createEmptyReportDraft('Titan Laboratories');
    const mockEnriched = {
      ...mockDraft,
      header: { ...mockDraft.header, web_grounded: true, subtitle: 'API & Specialty Exporter' },
    };

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => mockEnriched,
    } as Response);

    const res = await enrichClientReportWithWeb(mockDraft);
    expect(res.header.web_grounded).toBe(true);
    expect(res.header.subtitle).toBe('API & Specialty Exporter');
    expect(globalThis.fetch).toHaveBeenCalledWith(`${API_BASE_URL}/api/v1/reports/enrich-web`, expect.any(Object));
  });

  it('normalizeReportResponse safely provides default section_5_feedback if omitted', () => {
    const rawLegacyReport: any = {
      header: { company_name: 'Legacy Co' },
      section_1_background: {},
      section_2_trade_lane: {},
      section_3_jfll_fit: {},
      section_4_contacts: [],
    };
    const normalized = normalizeReportResponse(rawLegacyReport);
    expect(normalized.section_5_feedback).toBeDefined();
    expect(normalized.section_5_feedback.meeting_takeaways).toBe('');
    expect(normalized.section_5_feedback.preferred_carriers).toBe('');
    expect(normalized.section_5_feedback.target_pricing).toBe('');
    expect(normalized.section_5_feedback.next_action_followup).toBe('');
  });

  it('saveDraftToSession and loadDraftFromSession roundtrip successfully', () => {
    const store: Record<string, string> = {};
    const mockStorage = {
      getItem: (k: string) => store[k] ?? null,
      setItem: (k: string, v: string) => { store[k] = v; },
      removeItem: (k: string) => { delete store[k]; },
      clear: () => { Object.keys(store).forEach(k => delete store[k]); },
    };
    vi.stubGlobal('sessionStorage', mockStorage);
    vi.stubGlobal('window', { sessionStorage: mockStorage });

    const draft = createEmptyReportDraft('Test Enterprise');
    draft.section_5_feedback.meeting_takeaways = 'Client prefers air express';
    draft.section_5_feedback.preferred_carriers = 'Emirates';

    saveDraftToSession(draft);
    const loaded = loadDraftFromSession('Test Enterprise');

    expect(loaded).not.toBeNull();
    expect(loaded?.header.company_name).toBe('Test Enterprise');
    expect(loaded?.section_5_feedback.meeting_takeaways).toBe('Client prefers air express');
    expect(loaded?.section_5_feedback.preferred_carriers).toBe('Emirates');
    vi.unstubAllGlobals();
  });

  it('generateClientReport passes lead_id and source to disambiguate accounts', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        lead_id: '556997827369642521126300',
        header: {
          title: 'CLIENT REPORT · PROSPECT BRIEF',
          company_name: 'Baumer s.r.l.',
          subtitle: 'Commercial · Verified International Account',
          prepared_for: 'Global Sales',
          prepared_by: 'Tester',
          date: '21-11-2026',
        },
        section_1_background: { what_they_do: '', hq_facilities: '', export_markets: '', scale_credibility: '' },
        section_2_trade_lane: { origin_destination: '', commodity: '', primary_mode: '', special_handling: '', total_shipments: 5, total_value_usd: 0, lading_port: '' },
        section_3_jfll_fit: { cargo_strength: '', pitch_angle: '' },
        section_4_contacts: [],
        section_5_feedback: { meeting_takeaways: '', preferred_carriers: '', target_pricing: '', next_action_followup: '' },
      }),
    } as Response);

    await generateClientReport({
      company_name_or_id: 'Baumer',
      lead_id: '556997827369642521126300',
      source: 'apollo',
      prepared_for: 'Global Sales',
      prepared_by: 'Tester',
    });

    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/v1/reports/generate`,
      expect.objectContaining({
        body: JSON.stringify({
          company_name_or_id: 'Baumer',
          lead_id: '556997827369642521126300',
          source: 'apollo',
          prepared_for: 'Global Sales',
          prepared_by: 'Tester',
        }),
      })
    );
  });

  it('generateClientReport passes lead_id and source=hot_leads for tax audit leads', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        lead_id: 'hot-11',
        header: {
          title: 'CLIENT REPORT · PROSPECT BRIEF',
          company_name: 'S V FREIGHT',
          subtitle: '₹1.1 Cr GST Turnover · Prospect (Not in JFLL) · Tax Audit Verified',
          prepared_for: 'Commercial Sales Division',
          prepared_by: 'Sales Rep',
          date: '30-11-2026',
        },
        section_1_background: { what_they_do: '', hq_facilities: '', export_markets: '', scale_credibility: '' },
        section_2_trade_lane: { origin_destination: '', commodity: '', primary_mode: '', special_handling: '', total_shipments: 0, total_value_usd: 130317, lading_port: '' },
        section_3_jfll_fit: { cargo_strength: '', pitch_angle: '' },
        section_4_contacts: [],
        section_5_feedback: { meeting_takeaways: '', preferred_carriers: '', target_pricing: '', next_action_followup: '' },
      }),
    } as Response);

    const report = await generateClientReport({
      company_name_or_id: 'S V FREIGHT',
      lead_id: '11',
      source: 'hot_leads',
      prepared_for: 'Commercial Sales Division',
      prepared_by: 'Sales Rep',
    });

    expect(report.header.company_name).toBe('S V FREIGHT');
    expect(report.lead_id).toBe('hot-11');
    expect(globalThis.fetch).toHaveBeenCalledWith(
      `${API_BASE_URL}/api/v1/reports/generate`,
      expect.objectContaining({
        body: JSON.stringify({
          company_name_or_id: 'S V FREIGHT',
          lead_id: '11',
          source: 'hot_leads',
          prepared_for: 'Commercial Sales Division',
          prepared_by: 'Sales Rep',
        }),
      })
    );
  });

  it('createEmptyReportDraft accepts initial manifest contacts and avoids generic placeholders', () => {
    const customContacts = [
      { name: 'Customs Manifest / Switchboard', designation: 'Corporate Office', phone: '022-56657391', notes: 'Manifest Landline' },
      { name: 'Customs Operations / Dispatch', designation: 'Dispatch Desk', phone: '+91 98200 12345', notes: 'Manifest Mobile' },
    ];
    const draft = createEmptyReportDraft('Trent Limited', 'Mumbai', 'Tester', customContacts);
    expect(draft.section_4_contacts).toEqual(customContacts);
    expect(draft.section_4_contacts[0].phone).toBe('022-56657391');
    expect(draft.section_4_contacts[1].phone).toBe('+91 98200 12345');
  });

  it('normalizeReportResponse preserves slash-formatted phone numbers and emails without truncation', () => {
    const raw = {
      section_4_contacts: [
        {
          name: 'General',
          designation: 'HQ',
          phone: '',
          email: '',
          contact_info: 'info@trent.com | 022-56657391 / 022-66657391',
          notes: 'Manifest',
        },
      ],
    };
    const normalized = normalizeReportResponse(raw);
    expect(normalized.section_4_contacts[0].email).toBe('info@trent.com');
    expect(normalized.section_4_contacts[0].phone).toBe('022-56657391 / 022-66657391');
  });

  it('generateClientReport retries once on transient 500 Internal Server Error and succeeds', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
        text: async () => 'Internal Server Error',
      } as unknown as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          lead_id: 'dm-1',
          header: {
            title: 'CLIENT REPORT · PROSPECT BRIEF',
            company_name: 'TITAN LABS',
            subtitle: 'API Exporter',
            prepared_for: 'Mumbai',
            prepared_by: 'Tester',
            date: '08-12-2026',
          },
          section_1_background: { what_they_do: '', hq_facilities: '', export_markets: '', scale_credibility: '' },
          section_2_trade_lane: { origin_destination: '', commodity: '', primary_mode: '', special_handling: '', total_shipments: 10, total_value_usd: 1000, lading_port: '' },
          section_3_jfll_fit: { cargo_strength: '', pitch_angle: '' },
          section_4_contacts: [],
          section_5_feedback: { meeting_takeaways: '', preferred_carriers: '', target_pricing: '', next_action_followup: '' },
        }),
      } as unknown as Response);

    const report = await generateClientReport({ company_name_or_id: 'TITAN LABS' });
    expect(report.header.company_name).toBe('TITAN LABS');
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  it('generateClientReport surfaces readable error when repeated 500 Internal Server Error occurs', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
        text: async () => 'Internal Server Error',
      } as unknown as Response)
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
        text: async () => 'Internal Server Error',
      } as unknown as Response);

    await expect(generateClientReport({ company_name_or_id: 'Broken Co' })).rejects.toThrow(
      'Server error (500) while processing request. Please retry in a moment.',
    );
  });
});
