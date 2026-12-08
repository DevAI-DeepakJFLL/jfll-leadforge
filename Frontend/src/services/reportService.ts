/**
 * Client service layer for automated Client Report generation and Word (.docx) export.
 */
import {
  ClientReportData,
  ClientReportExportPayload,
  ContactItem,
  GenerateReportRequest,
  ReportCompanySuggestion,
} from '../types/report';
import { getStoredSession, isOfflineSession, notifySessionSuperseded, getAuthHeaders } from '@/services/authService';
import { API_BASE_URL } from '@/config/api';

/**
 * Assemble security headers (Bearer token & device fingerprint) for report API calls
 */
const getReportAuthHeaders = () => getAuthHeaders({ json: false });

/**
 * Format current date in DD-MM-YYYY format
 */
function getFormattedToday(): string {
  const now = new Date();
  const dd = String(now.getDate()).padStart(2, '0');
  const mm = String(now.getMonth() + 1).padStart(2, '0');
  const yyyy = now.getFullYear();
  return `${dd}-${mm}-${yyyy}`;
}

/**
 * Create a clean default report draft when offline or unlisted
 */
export function createEmptyReportDraft(
  companyName: string,
  preparedFor: string = 'Commercial Sales Division',
  preparedBy: string = 'Jet Freight Sales Team',
  initialContacts?: ContactItem[]
): ClientReportData {
  return {
    lead_id: null,
    header: {
      title: 'CLIENT REPORT · PROSPECT BRIEF',
      company_name: companyName,
      subtitle: 'Commercial Merchant Exporter (Unpublished SME)',
      prepared_for: preparedFor,
      prepared_by: preparedBy,
      date: getFormattedToday(),
    },
    section_1_background: {
      what_they_do: 'Commercial exporter / merchant trader of general commodities and industrial goods',
      address: 'Commercial Operating Address (Unlisted in primary customs sample)',
      hq_facilities: 'Commercial Facilities → Gateways: Nearest Regional Airport / Seaport Hub',
      export_markets: 'Global emerging and regulated markets',
      scale_credibility: 'SME Exporter (Customs records unlisted in local primary sample)',
    },
    section_2_trade_lane: {
      origin_destination: 'Regional Origin → Global Destination Hubs',
      commodity: 'Commercial Goods & Industrial Supplies',
      primary_mode: 'AIR / OCEAN (LCL/FCL)',
      special_handling: 'Standard Cargo Handling & Export Customs Clearance',
      total_shipments: 0,
      total_value_usd: 0.0,
      lading_port: 'Regional Gateway Hub',
    },
    section_3_jfll_fit: {
      cargo_strength: 'Multimodal air + ocean network covers their global trade lanes; licensed CHA for fast customs clearance; 150+ country partner network.',
      pitch_angle: 'Multimodal sea + express air · Licensed CHA customs broker · ISO 9001:2015 · Listed since 1986 (NSE/BSE: JETFREIGHT) · Dedicated account team',
    },
    section_4_contacts: (initialContacts && initialContacts.length > 0) ? initialContacts : [],
    section_5_feedback: {
      meeting_takeaways: '',
      preferred_carriers: '',
      target_pricing: '',
      next_action_followup: '',
    },
  };
}

/**
 * Normalizes incoming report payloads ensuring backward compatibility for Section 4 and Section 5
 */
export function normalizeReportResponse(report: any): ClientReportData {
  const contacts = Array.isArray(report.section_4_contacts)
    ? report.section_4_contacts.map((c: any) => {
        let phone = str(c.phone || '').trim();
        let email = str(c.email || '').trim();
        const contactInfo = str(c.contact_info || '').trim();

        if ((!phone || !email) && contactInfo) {
          const parts = contactInfo.split(/[|]/).map((p: string) => p.trim());
          for (const p of parts) {
            if (!email && p.includes('@')) {
              email = p;
            } else if (!phone && /\d{4,}/.test(p)) {
              phone = p;
            }
          }
          if (!phone && !email) {
            if (contactInfo.includes('@')) email = contactInfo;
            else phone = contactInfo;
          }
        }

        return {
          ...c,
          phone,
          email,
          contact_info: contactInfo || (phone && email ? `${phone} | ${email}` : phone || email || ''),
          notes: str(c.notes || ''),
          is_manually_edited: Boolean(c.is_manually_edited),
        };
      })
    : report.section_4_contacts;

  return {
    ...report,
    section_1_background: report.section_1_background
      ? {
          ...report.section_1_background,
          address: report.section_1_background?.address || '',
        }
      : report.section_1_background,
    section_4_contacts: contacts,
    section_5_feedback: report.section_5_feedback || {
      meeting_takeaways: '',
      preferred_carriers: '',
      target_pricing: '',
      next_action_followup: '',
    },
  };
}

function str(val: unknown): string {
  return typeof val === 'string' ? val : (val != null ? String(val) : '');
}

const DRAFT_STORAGE_PREFIX = 'jfll_report_draft_';

/**
 * Persists the current report draft to browser sessionStorage
 */
export function saveDraftToSession(report: ClientReportData): void {
  try {
    const storage = typeof window !== 'undefined' ? window.sessionStorage : (typeof sessionStorage !== 'undefined' ? sessionStorage : null);
    if (!storage || !report?.header?.company_name) return;
    const key = `${DRAFT_STORAGE_PREFIX}${report.header.company_name.toLowerCase().trim()}`;
    storage.setItem(key, JSON.stringify(report));
  } catch {
    // Ignore quota or private browsing exceptions
  }
}

/**
 * Loads a cached report draft from browser sessionStorage if available
 */
export function loadDraftFromSession(companyName: string): ClientReportData | null {
  try {
    const storage = typeof window !== 'undefined' ? window.sessionStorage : (typeof sessionStorage !== 'undefined' ? sessionStorage : null);
    if (!storage || !companyName) return null;
    const key = `${DRAFT_STORAGE_PREFIX}${companyName.toLowerCase().trim()}`;
    const raw = storage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return normalizeReportResponse(parsed);
  } catch {
    return null;
  }
}

/**
 * Autocomplete search for companies in DataMyne
 */
export async function fetchReportCompanySuggestions(
  query: string,
  limit: number = 10
): Promise<ReportCompanySuggestion[]> {
  if (!query || !query.trim()) return [];
  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/reports/companies?q=${encodeURIComponent(query.trim())}&limit=${limit}`, {
      headers: {
        'Accept': 'application/json',
        ...getReportAuthHeaders(),
      },
    });
    if (!res.ok) {
      return [];
    }
    return await res.json();
  } catch (err) {
    console.warn('[REPORT SERVICE] Failed to fetch suggestions:', err);
    return [];
  }
}

const REPORT_REQUEST_TIMEOUT_MS = 25_000;
const TRANSIENT_HTTP_STATUSES = new Set([500, 502, 503, 504]);

async function fetchWithReportTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number = REPORT_REQUEST_TIMEOUT_MS,
): Promise<Response> {
  if (typeof AbortController === 'undefined') {
    return fetch(url, init);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      throw new Error('Request timed out while contacting the server. Please try again.');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function parseReportError(res: Response, fallbackMessage: string, expiredMessage: string): Promise<Error> {
  let errorDetail = fallbackMessage;
  let parsedFromJson = false;

  if (typeof res.json === 'function') {
    try {
      const errJson = await res.json();
      if (errJson?.detail) {
        errorDetail = String(errJson.detail);
        parsedFromJson = true;
      }
    } catch {
      // Fall through to plain-text parsing
    }
  }

  if (!parsedFromJson && typeof res.text === 'function') {
    try {
      const rawText = (await res.text()).trim();
      if (rawText && rawText.length <= 200) {
        errorDetail = `${fallbackMessage}: ${rawText}`;
      }
    } catch {
      // Keep fallback message
    }
  }

  if (res.status === 401) {
    if (errorDetail.includes('SESSION_SUPERSEDED')) {
      notifySessionSuperseded();
      return new Error('Your session was opened in another window or device. Please sign in again.');
    }
    if (errorDetail.includes('Authentication required') || errorDetail.includes('Invalid or expired') || parsedFromJson) {
      return new Error(expiredMessage);
    }
  }

  if (TRANSIENT_HTTP_STATUSES.has(res.status)) {
    return new Error(`Server error (${res.status}) while processing request. Please retry in a moment.`);
  }

  return new Error(errorDetail);
}

/**
 * Generate complete 4-section client briefing data
 */
export async function generateClientReport(
  request: GenerateReportRequest
): Promise<ClientReportData> {
  const company = request.company_name_or_id?.trim() || 'New Prospect';

  const session = getStoredSession();
  if (isOfflineSession(session)) {
    throw new Error('You are currently running in an offline session. Please log out and sign in with an authorized work email to generate live reports.');
  }

  const reqInit: RequestInit = {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      ...getReportAuthHeaders(),
    },
    body: JSON.stringify({
      company_name_or_id: company,
      lead_id: request.lead_id || null,
      source: request.source || null,
      prepared_for: request.prepared_for || 'Mumbai Sales Branch',
      prepared_by: request.prepared_by || 'Tyra Theknath',
    }),
  };

  try {
    let res = await fetchWithReportTimeout(`${API_BASE_URL}/api/v1/reports/generate`, reqInit);
    if (!res.ok && TRANSIENT_HTTP_STATUSES.has(res.status)) {
      await new Promise((resolve) => setTimeout(resolve, 400));
      res = await fetchWithReportTimeout(`${API_BASE_URL}/api/v1/reports/generate`, reqInit);
    }

    if (!res.ok) {
      throw await parseReportError(
        res,
        `Server returned status ${res.status}`,
        'Your session has expired. Please sign in again to connect to the live customs server.',
      );
    }

    return normalizeReportResponse(await res.json());
  } catch (err) {
    console.error('[REPORT SERVICE] Failed to generate report from backend:', err);
    throw err;
  }
}

/**
 * Enrich client report with live web research via Gemini 3.8 Flash Google Search grounding
 */
export async function enrichClientReportWithWeb(
  report: ClientReportData
): Promise<ClientReportData> {
  const session = getStoredSession();
  if (isOfflineSession(session)) {
    throw new Error('You are currently running in an offline session. Please log out and sign in with an authorized work email to run web research.');
  }

  try {
    const res = await fetchWithReportTimeout(`${API_BASE_URL}/api/v1/reports/enrich-web`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        ...getReportAuthHeaders(),
      },
      body: JSON.stringify(report),
    });

    if (!res.ok) {
      throw await parseReportError(
        res,
        `Web enrichment returned status ${res.status}`,
        'Your session has expired. Please sign in again.',
      );
    }

    return normalizeReportResponse(await res.json());
  } catch (err) {
    console.error('[REPORT SERVICE] Failed to enrich report with web search:', err);
    throw err;
  }
}

/**
 * Download client report as formatted Word (.docx) file
 */
export async function downloadClientReportDocx(report: ClientReportData | ClientReportExportPayload): Promise<void> {
  const session = getStoredSession();
  if (isOfflineSession(session)) {
    throw new Error('You are currently running in an offline session. Please log out and sign in with an authorized work email to export Word documents.');
  }

  try {
    const res = await fetchWithReportTimeout(`${API_BASE_URL}/api/v1/reports/export-docx`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...getReportAuthHeaders(),
      },
      body: JSON.stringify(report),
    });

    if (!res.ok) {
      throw await parseReportError(
        res,
        `Failed to generate Word document (Status ${res.status})`,
        'Your session has expired. Please sign in again.',
      );
    }

    const blob = await res.blob();
    const cleanCompany = (report.header?.company_name || 'Client')
      .replace(/[^\w\s-]/g, '')
      .trim()
      .replace(/\s+/g, '_');
    const filename = `${cleanCompany}_Client_Report_${report.header?.date || getFormattedToday()}.docx`;

    if (typeof window !== 'undefined' && typeof document !== 'undefined') {
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => {
        if (a.parentNode) {
          a.parentNode.removeChild(a);
        }
        window.URL.revokeObjectURL(url);
      }, 150);
    }
  } catch (err) {
    console.error('[REPORT SERVICE] Failed to download Word report:', err);
    throw err;
  }
}
