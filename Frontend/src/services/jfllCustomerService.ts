import {
  JfllCustomer,
  JfllCustomerFilterParams,
  JfllCustomersResponse,
  JfllCustomerFacetsResponse,
  JfllAudienceCounts,
  JFLL_REVENUE_RANGES,
} from '@/types/jfllCustomer';
import { logger } from '@/utils/logger';
import { createCsvBlob } from '@/utils/csv';
import { API_BASE_URL } from '@/config/api';
import { isValidPhoneNumber } from '@/utils/phoneUtils';
import { getAuthHeaders } from '@/services/authService';
import { getCachedApproachStatus, getCachedApproachLatestNote } from '@/services/approachLogService';

export { isValidPhoneNumber };

const isProdEnv = (): boolean =>
  typeof import.meta !== 'undefined' && Boolean(import.meta.env?.PROD);

class JfllApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
    this.name = 'JfllApiError';
  }
}

const TRANSIENT_JFLL_HTTP_STATUSES = new Set([500, 502, 503, 504]);

export async function buildJfllApiError(res: Response): Promise<JfllApiError> {
  let detail = '';
  if (typeof res.json === 'function') {
    try {
      const errJson = await res.json();
      if (errJson?.detail) detail = String(errJson.detail);
    } catch {
      // Ignore non-JSON error body
    }
  }
  if (!detail && typeof res.text === 'function') {
    try {
      const txt = (await res.text()).trim();
      if (txt && txt.length <= 200) detail = txt;
    } catch {
      // Ignore text read error
    }
  }
  const msg = detail
    ? `API returned HTTP ${res.status}: ${detail}`
    : `API returned HTTP ${res.status}${res.statusText ? `: ${res.statusText}` : ''}`;
  return new JfllApiError(msg, res.status);
}

let _activeData: JfllCustomer[] = [];
let _inactiveData: JfllCustomer[] = [];
let _allData: JfllCustomer[] = [];

/**
 * Registers local fallback datasets outside production bundles (used by offline dev/Vitest tests).
 */
export function registerJfllOfflineDatasets(
  active: JfllCustomer[],
  inactive: JfllCustomer[],
  all: JfllCustomer[]
): void {
  _activeData = active;
  _inactiveData = inactive;
  _allData = all;
}

interface ApiLeadRecord {
  id?: string;
  full_name?: string;
  territory?: string;
  contact_person_name?: string | null;
  mobile_number?: string | null;
  email?: string | null;
  status?: string;
  customer_group?: string;
  type?: string;
  credit_status?: string | null;
  sales_person?: string | null;
  business_last_3m?: number | null;
  total_business_till_date?: number | null;
  group_total_business?: number | null;
  co_reps?: string | null;
  merged_count?: number;
  merged_aliases?: string | null;
}

/**
 * Asynchronously query the Backend REST API (DuckDB over S3 Parquet / Lambda)
 * with graceful fallback to local data if offline.
 */
export async function fetchJfllCustomersFromApi(
  params: JfllCustomerFilterParams = {}
): Promise<JfllCustomersResponse> {
  const {
    q,
    customerStatus = 'active',
    customerGroups = [],
    types = [],
    creditStatuses = [],
    salesPersons = [],
    revenueRanges = [],
    minRevenue,
    hasPhone,
    hasEmail,
    hasContactPerson,
    tab = 'all',
    sortBy,
    sortOrder,
    page = 1,
    limit = 25,
  } = params;

  const apiStatus =
    customerStatus === 'inactive'
      ? 'Not Active'
      : customerStatus === 'all'
      ? 'All'
      : 'Active';

  const startTime = performance.now();
  const urlParams = new URLSearchParams();
  urlParams.set('page', String(page));
  urlParams.set('page_size', String(limit));
  urlParams.set('status', apiStatus);

  if (q && q.trim()) urlParams.set('search', q.trim());
  if (tab && tab !== 'all') urlParams.set('tab', tab);
  if (hasPhone) urlParams.set('has_phone', 'true');
  if (hasEmail) urlParams.set('has_email', 'true');
  if (hasContactPerson) urlParams.set('has_contact_person', 'true');

  customerGroups.forEach((g) => urlParams.append('customer_groups', g));
  types.forEach((t) => urlParams.append('types', t));
  creditStatuses.forEach((cs) => urlParams.append('credit_statuses', cs));
  salesPersons.forEach((sp) => urlParams.append('sales_persons', sp));
  revenueRanges.forEach((rr) => urlParams.append('revenue_ranges', rr));
  if (minRevenue !== undefined) urlParams.set('min_revenue', String(minRevenue));
  if (sortBy) urlParams.set('sort_by', sortBy);
  if (sortOrder) urlParams.set('sort_order', sortOrder);

  const endpoint = `${API_BASE_URL}/api/v1/leads?${urlParams.toString()}`;
  logger.info('API', 'Querying JFLL customer leads', { page, limit, tab, q, customerGroups, creditStatuses, salesPersons, revenueRanges, sortBy, sortOrder });

  const authHeader = getAuthHeaders({ json: false });

  try {
    const reqInit: RequestInit = {
      headers: {
        Accept: 'application/json',
        ...authHeader,
      },
    };
    let res = await fetch(endpoint, reqInit);
    if (!res.ok && TRANSIENT_JFLL_HTTP_STATUSES.has(res.status)) {
      await new Promise((resolve) => setTimeout(resolve, 400));
      res = await fetch(endpoint, reqInit);
    }
    const durationMs = performance.now() - startTime;
    logger.apiCall('GET', '/api/v1/leads', durationMs, res.status, { page, limit, tab });

    if (!res.ok) {
      throw await buildJfllApiError(res);
    }

    const payload = await res.json();
    const items: JfllCustomer[] = (payload.data || []).map((row: ApiLeadRecord, idx: number) => ({
      id: row.id || `jfll-${(page - 1) * limit + idx + 1}`,
      fullName: row.full_name || '',
      territory: row.territory || 'All Territories',
      contactPersonName: row.contact_person_name || null,
      mobileNumber: row.mobile_number || null,
      email: row.email || null,
      status: (row.status as 'Active' | 'Not Active') || 'Active',
      customerGroup: row.customer_group || '',
      type: row.type || '',
      creditStatus: row.credit_status || undefined,
      salesPerson: row.sales_person || null,
      businessLast3m: row.business_last_3m !== null && row.business_last_3m !== undefined ? row.business_last_3m : undefined,
      totalBusinessTillDate: row.total_business_till_date !== null && row.total_business_till_date !== undefined ? row.total_business_till_date : undefined,
      groupTotalBusiness: row.group_total_business !== null && row.group_total_business !== undefined ? row.group_total_business : undefined,
      coReps: row.co_reps || undefined,
      mergedCount: row.merged_count ?? 1,
      mergedAliases: row.merged_aliases
        ? (typeof row.merged_aliases === 'string'
            ? (() => { try { return JSON.parse(row.merged_aliases); } catch { return undefined; } })()
            : row.merged_aliases)
        : undefined,
      inDataMyne: false,
    }));

    const totalEstimate = payload.total_records ?? items.length;
    const audience = payload.audience_counts || {};

    return {
      items,
      totalEstimate,
      totalFormatted: totalEstimate.toLocaleString('en-US'),
      page: payload.page ?? page,
      limit: payload.page_size ?? limit,
      totalPages: payload.total_pages ?? (totalEstimate > 0 ? Math.ceil(totalEstimate / limit) : 0),
      audienceCounts: {
        all: audience.all ?? totalEstimate,
        shippers: audience.shippers ?? 0,
        subagents: audience.subagents ?? 0,
        overseas: audience.overseas ?? 0,
        withContacts: audience.with_contacts ?? totalEstimate,
        activeTotal: audience.active_total ?? _activeData.length,
        inactiveTotal: audience.inactive_total ?? _inactiveData.length,
        allTotal: audience.all_total ?? _allData.length,
      },
    };
  } catch (err) {
    if (isProdEnv() || (err instanceof JfllApiError && (err.status === 401 || err.status === 403))) {
      throw err;
    }
    logger.warn('API', 'Backend query failed, activating offline dataset fallback', { error: String(err) });
    return queryJfllCustomers(params);
  }
}

/**
 * Fetches server-computed JFLL customer sidebar facet counts from DuckDB (admin only).
 */
export async function fetchJfllCustomerFacets(
  status: 'active' | 'inactive' | 'all' = 'active'
): Promise<JfllCustomerFacetsResponse> {
  const apiStatus =
    status === 'inactive' ? 'Not Active' : status === 'all' ? 'All' : 'Active';
  const endpoint = `${API_BASE_URL}/api/v1/leads/facets?status=${encodeURIComponent(apiStatus)}`;
  const authHeader = getAuthHeaders({ json: false });

  try {
    const res = await fetch(endpoint, {
      headers: {
        Accept: 'application/json',
        ...authHeader,
      },
    });
    if (!res.ok) {
      throw await buildJfllApiError(res);
    }
    const raw = await res.json();
    const order = ['approved', 'moderate_risk', 'high_risk', 'blocked', 'no_credit'];
    const creditStatuses = Array.isArray(raw.credit_statuses)
      ? raw.credit_statuses
          .map((item: { label: string; count: number }) => ({
            label: String(item.label)
              .split('_')
              .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
              .join(' '),
            value: String(item.label),
            count: Number(item.count) || 0,
          }))
          .sort((a: { value: string; count: number }, b: { value: string; count: number }) => {
            const idxA = order.indexOf(a.value);
            const idxB = order.indexOf(b.value);
            if (idxA !== -1 && idxB !== -1) return idxA - idxB;
            return b.count - a.count;
          })
      : [];

    const revenueRanges = Array.isArray(raw.revenue_ranges)
      ? raw.revenue_ranges.map((r: { id: string; label: string; count: number }) => {
          const def = JFLL_REVENUE_RANGES.find((d) => d.id === r.id);
          return {
            id: r.id,
            label: def?.label ?? r.label,
            sublabel: def?.sublabel,
            count: Number(r.count) || 0,
          };
        })
      : [];

    return {
      activeTotal: Number(raw.active_total) || 0,
      inactiveTotal: Number(raw.inactive_total) || 0,
      allTotal: Number(raw.all_total) || 0,
      customerGroups: raw.customer_groups || [],
      types: raw.types || [],
      creditStatuses,
      salesPersons: raw.sales_persons || [],
      revenueRanges,
      contactReadiness: {
        hasContactPerson: Number(raw.contact_readiness?.with_contact_person) || 0,
        hasPhone: Number(raw.contact_readiness?.with_phone) || 0,
        hasEmail: Number(raw.contact_readiness?.with_email) || 0,
      },
    };
  } catch (err) {
    if (isProdEnv() || (err instanceof JfllApiError && (err.status === 401 || err.status === 403))) {
      throw err;
    }
    return {
      activeTotal: _activeData.length,
      inactiveTotal: _inactiveData.length,
      allTotal: _allData.length,
      customerGroups: getCustomerGroupFacetCounts(status),
      types: getLegalTypeFacetCounts(status),
      creditStatuses: getCreditStatusFacetCounts(status),
      salesPersons: getSalesPersonFacetCounts(status),
      revenueRanges: getRevenueRangeFacetCounts(status),
      contactReadiness: getContactReadinessFacetCounts(status),
    };
  }
}



/**
 * Filter and query JFLL Customers dataset synchronously (used as reliable offline fallback)
 */
export function queryJfllCustomers(params: JfllCustomerFilterParams = {}): JfllCustomersResponse {
  const {
    q,
    customerStatus = 'active',
    customerGroups = [],
    types = [],
    creditStatuses = [],
    salesPersons = [],
    revenueRanges = [],
    approachStatuses = [],
    minRevenue,
    hasPhone,
    hasEmail,
    hasContactPerson,
    tab = 'all',
    sortBy,
    sortOrder,
    page = 1,
    limit = 25,
  } = params;

  const isAll = customerStatus === 'all';
  const isInactive = customerStatus === 'inactive';
  const baseData = isAll
    ? _allData
    : isInactive
    ? _inactiveData
    : _activeData;

  // Pre-compile filter lookup sets for single-pass O(N) evaluation without intermediate array allocations
  const searchTerm = q?.trim().toLowerCase() || null;
  const groupSet = customerGroups.length > 0 ? new Set(customerGroups) : null;
  const typeSet = types.length > 0 ? new Set(types) : null;
  const creditSet = creditStatuses.length > 0 ? new Set(creditStatuses) : null;
  const salesSet = salesPersons.length > 0 ? new Set(salesPersons) : null;
  const statusSet = (customerStatus !== 'active' && approachStatuses?.length > 0) ? new Set(approachStatuses) : null;

  const activeRangeDefs = revenueRanges.length > 0
    ? revenueRanges
        .map((rangeId) => JFLL_REVENUE_RANGES.find((r) => r.id === rangeId))
        .filter((def): def is (typeof JFLL_REVENUE_RANGES)[number] => Boolean(def))
    : null;

  const baseFiltered: JfllCustomer[] = [];
  const tabFiltered: JfllCustomer[] = [];

  let shippersCount = 0;
  let subagentsCount = 0;
  let overseasCount = 0;
  let withContactsCount = 0;
  let datamyneLeadsCount = 0;
  let archiveCount = 0;

  for (let i = 0; i < baseData.length; i++) {
    const c = baseData[i];

    // 1. Text Search Query (Full Name, Contact Person, Email, Mobile, Sales Person)
    if (searchTerm) {
      const match =
        c.fullName.toLowerCase().includes(searchTerm) ||
        (c.contactPersonName && c.contactPersonName.toLowerCase().includes(searchTerm)) ||
        (c.email && c.email.toLowerCase().includes(searchTerm)) ||
        (c.salesPerson && c.salesPerson.toLowerCase().includes(searchTerm)) ||
        (isValidPhoneNumber(c.mobileNumber) && c.mobileNumber!.toLowerCase().includes(searchTerm));
      if (!match) continue;
    }

    // 2. Customer Groups Multi-select Filter
    if (groupSet && !groupSet.has(c.customerGroup)) continue;

    // 3. Entity Type Multi-select Filter
    if (typeSet && !typeSet.has(c.type)) continue;

    // 4. Credit Status Multi-select Filter
    if (creditSet && (!c.creditStatus || !creditSet.has(c.creditStatus))) continue;

    // 5. Sales Person Multi-select Filter
    if (salesSet && (!c.salesPerson || !salesSet.has(c.salesPerson))) continue;

    // 6. Revenue Range Multi-select Filter
    const rev = (isAll || isInactive)
      ? (c.totalBusinessTillDate ?? c.businessLast3m ?? 0)
      : (c.businessLast3m ?? 0);

    if (activeRangeDefs && activeRangeDefs.length > 0) {
      const inRange = activeRangeDefs.some((def) => {
        if (def.min !== undefined && def.max !== undefined) {
          return rev >= def.min && rev < def.max;
        }
        if (def.min !== undefined) {
          return rev >= def.min;
        }
        if (def.max !== undefined) {
          return rev < def.max;
        }
        return true;
      });
      if (!inRange) continue;
    }

    // 7. Explicit min revenue
    if (minRevenue !== undefined && rev < minRevenue) continue;

    // 8. Contact Readiness Filters
    if (hasPhone && !isValidPhoneNumber(c.mobileNumber)) continue;
    if (hasEmail && (!c.email || c.email.trim().length === 0)) continue;
    if (hasContactPerson && (!c.contactPersonName || c.contactPersonName.trim().length === 0)) continue;

    // 9. Sales Approach Status Multi-select Filter (Only applies to Inactive / All, not Active)
    if (statusSet) {
      const st = getCachedApproachStatus('jfll_customer', c.id);
      if (!statusSet.has(st)) continue;
    }

    // Item passed all base filters
    baseFiltered.push(c);

    // Dynamic audience counter updates
    if (c.customerGroup === 'Shipper / Consignee') shippersCount++;
    else if (c.customerGroup === 'Subagent') subagentsCount++;
    else if (c.customerGroup === 'Overseas Agent') overseasCount++;

    const hasAnyContact = !!c.contactPersonName || !!c.email || isValidPhoneNumber(c.mobileNumber);
    if (hasAnyContact) withContactsCount++;

    if (c.inDataMyne) {
      datamyneLeadsCount++;
    } else if (c.status === 'Not Active') {
      archiveCount++;
    }

    // 10. Tab Quick Filters
    let matchesTab = false;
    if (tab === 'all') {
      matchesTab = true;
    } else if (isAll) {
      if (tab === 'shippers') matchesTab = c.customerGroup === 'Shipper / Consignee';
      else if (tab === 'subagents') matchesTab = c.customerGroup === 'Subagent';
      else if (tab === 'overseas') matchesTab = c.customerGroup === 'Overseas Agent';
      else if (tab === 'datamyne-leads') matchesTab = !!c.inDataMyne;
      else if (tab === 'archive') matchesTab = c.status === 'Not Active' && !c.inDataMyne;
      else if (tab === 'with-contacts') matchesTab = hasAnyContact;
    } else if (isInactive) {
      if (tab === 'datamyne-leads') matchesTab = !!c.inDataMyne;
      else if (tab === 'archive') matchesTab = !c.inDataMyne;
      else if (tab === 'with-contacts') matchesTab = hasAnyContact;
    } else {
      if (tab === 'shippers') matchesTab = c.customerGroup === 'Shipper / Consignee';
      else if (tab === 'subagents') matchesTab = c.customerGroup === 'Subagent';
      else if (tab === 'overseas') matchesTab = c.customerGroup === 'Overseas Agent';
      else if (tab === 'with-contacts') matchesTab = hasAnyContact;
    }

    if (matchesTab) {
      tabFiltered.push(c);
    }
  }

  const totalAllCount = _allData.length;
  const audienceCounts: JfllAudienceCounts = isAll
    ? {
        all: baseFiltered.length,
        shippers: shippersCount,
        subagents: subagentsCount,
        overseas: overseasCount,
        withContacts: withContactsCount,
        datamyneLeads: datamyneLeadsCount,
        archive: archiveCount,
        activeTotal: _activeData.length,
        inactiveTotal: _inactiveData.length,
        allTotal: totalAllCount,
      }
    : isInactive
    ? {
        all: baseFiltered.length,
        shippers: 0,
        subagents: 0,
        overseas: 0,
        withContacts: withContactsCount,
        datamyneLeads: datamyneLeadsCount,
        archive: archiveCount,
        activeTotal: _activeData.length,
        inactiveTotal: baseFiltered.length,
        allTotal: totalAllCount,
      }
    : {
        all: baseFiltered.length,
        shippers: shippersCount,
        subagents: subagentsCount,
        overseas: overseasCount,
        withContacts: withContactsCount,
        datamyneLeads: 0,
        archive: 0,
        activeTotal: baseFiltered.length,
        inactiveTotal: _inactiveData.length,
        allTotal: totalAllCount,
      };

  let filtered = tabFiltered;

  // 7. Column-header sorting
  if (sortBy) {
    filtered.sort((a, b) => {
      if (sortBy === 'businessLast3m' || sortBy === 'totalBusinessTillDate') {
        const useTotal = isInactive || sortBy === 'totalBusinessTillDate';
        const fieldA = useTotal
          ? (a.totalBusinessTillDate ?? a.businessLast3m)
          : (a.businessLast3m ?? a.totalBusinessTillDate);
        const fieldB = useTotal
          ? (b.totalBusinessTillDate ?? b.businessLast3m)
          : (b.businessLast3m ?? b.totalBusinessTillDate);
        const hasA = fieldA !== undefined && fieldA !== null;
        const hasB = fieldB !== undefined && fieldB !== null;
        if (!hasA && !hasB) return a.fullName.localeCompare(b.fullName);
        if (!hasA) return 1; // NULLS LAST
        if (!hasB) return -1; // NULLS LAST
        if (fieldA !== fieldB) {
          return sortOrder === 'desc' ? fieldB! - fieldA! : fieldA! - fieldB!;
        }
        return a.fullName.localeCompare(b.fullName);
      }
      if (sortBy === 'fullName') {
        return sortOrder === 'desc'
          ? b.fullName.localeCompare(a.fullName)
          : a.fullName.localeCompare(b.fullName);
      }
      if (sortBy === 'customerGroup') {
        return sortOrder === 'desc'
          ? b.customerGroup.localeCompare(a.customerGroup)
          : a.customerGroup.localeCompare(b.customerGroup);
      }
      if (sortBy === 'creditStatus') {
        const valA = a.creditStatus || '';
        const valB = b.creditStatus || '';
        return sortOrder === 'desc' ? valB.localeCompare(valA) : valA.localeCompare(valB);
      }
      if (sortBy === 'contactPersonName') {
        const valA = a.contactPersonName || '';
        const valB = b.contactPersonName || '';
        if (valA && !valB) return -1;
        if (!valA && valB) return 1;
        return sortOrder === 'desc' ? valB.localeCompare(valA) : valA.localeCompare(valB);
      }
      if (sortBy === 'status') {
        return sortOrder === 'desc'
          ? b.status.localeCompare(a.status)
          : a.status.localeCompare(b.status);
      }
      return 0;
    });
  } else {
    filtered.sort((a, b) => a.fullName.localeCompare(b.fullName));
  }

  const totalEstimate = filtered.length;
  const totalPages = Math.max(1, Math.ceil(totalEstimate / limit));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const startIndex = (safePage - 1) * limit;
  const items = filtered.slice(startIndex, startIndex + limit);

  return {
    items,
    totalEstimate,
    totalFormatted: totalEstimate.toLocaleString('en-US'),
    page: safePage,
    limit,
    totalPages,
    audienceCounts,
  };
}

/**
 * Generate sanitized CSV blob for JFLL Customers
 */
export function exportJfllCustomersCsv(customers: JfllCustomer[]): Blob {
  const headers = [
    'Company Name',
    'Customer Group',
    'Legal Type',
    'Status',
    'Credit Status',
    'Recent Business (INR)',
    'Total Business (1.04.2024 till Date)',
    'Sales Representative',
    'Contact Person Name',
    'Mobile Number',
    'Email',
    'Territory',
  ];

  const rows = customers.map((c) => [
    c.fullName,
    c.customerGroup,
    c.type,
    c.status,
    c.creditStatus ? c.creditStatus.replace(/_/g, ' ').toUpperCase() : 'N/A',
    c.businessLast3m !== undefined && c.businessLast3m !== null ? c.businessLast3m : 'N/A',
    c.totalBusinessTillDate !== undefined && c.totalBusinessTillDate !== null ? c.totalBusinessTillDate : 'N/A',
    c.salesPerson || 'N/A',
    c.contactPersonName,
    c.mobileNumber,
    c.email,
    c.territory,
  ]);

  return createCsvBlob(headers, rows);
}

export interface JfllCustomerSummaryExportOptions {
  statusMap?: Record<string, string>;
  notesMap?: Record<string, string>;
}

/**
 * Export clean senior management summary report CSV for JFLL customers
 */
export function exportJfllCustomerSummaryReportCsv(
  customers: JfllCustomer[],
  options?: JfllCustomerSummaryExportOptions
): Blob {
  const headers = [
    'Company Name & Group',
    'Customer Type & Territory',
    'Revenue & Credit Status',
    'Sales Status',
    'Additional Note',
  ];

  const rows = customers.map((c) => {
    const companyGroup = c.fullName;

    const typeTerritory = `${c.customerGroup || 'Commercial'} · ${c.territory || 'National'}`;
    const revenueVal = c.businessLast3m !== undefined && c.businessLast3m !== null
      ? formatIndianCurrency(c.businessLast3m)
      : c.totalBusinessTillDate !== undefined && c.totalBusinessTillDate !== null
      ? formatIndianCurrency(c.totalBusinessTillDate)
      : '₹0';
    const creditVal = c.creditStatus ? c.creditStatus.replace(/_/g, ' ').toUpperCase() : 'STANDARD';
    const revenueCredit = `${revenueVal} (${creditVal})`;

    const status = options?.statusMap?.[c.id] || getCachedApproachStatus('jfll_customer', c.id) || 'Not Contacted';
    const note = options?.notesMap?.[c.id] || getCachedApproachLatestNote('jfll_customer', c.id) || '—';

    return [companyGroup, typeTerritory, revenueCredit, status, note];
  });

  return createCsvBlob(headers, rows);
}

/**
 * Dynamically compute actual Customer Group facet counts from dataset
 */
export function getCustomerGroupFacetCounts(status: 'active' | 'inactive' | 'all' = 'active'): { label: string; count: number }[] {
  const data = status === 'all'
    ? _allData
    : status === 'inactive'
    ? _inactiveData
    : _activeData;
  const counts: Record<string, number> = {};
  for (const c of data) {
    if (c.customerGroup) {
      counts[c.customerGroup] = (counts[c.customerGroup] || 0) + 1;
    }
  }
  return Object.entries(counts)
    .map(([label, count]) => ({ label, count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

/**
 * Dynamically compute actual Legal Type facet counts from dataset
 */
export function getLegalTypeFacetCounts(status: 'active' | 'inactive' | 'all' = 'active'): { label: string; count: number }[] {
  const data = status === 'all'
    ? _allData
    : status === 'inactive'
    ? _inactiveData
    : _activeData;
  const counts: Record<string, number> = {};
  for (const c of data) {
    if (c.type) {
      counts[c.type] = (counts[c.type] || 0) + 1;
    }
  }
  return Object.entries(counts)
    .map(([label, count]) => ({ label, count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

/**
 * Dynamically compute actual Contact Readiness facet counts from dataset
 */
export function getContactReadinessFacetCounts(status: 'active' | 'inactive' | 'all' = 'active'): {
  hasContactPerson: number;
  hasPhone: number;
  hasEmail: number;
} {
  const data = status === 'all'
    ? _allData
    : status === 'inactive'
    ? _inactiveData
    : _activeData;
  let hasContactPerson = 0;
  let hasPhone = 0;
  let hasEmail = 0;
  for (const c of data) {
    if (c.contactPersonName && c.contactPersonName.trim().length > 0) hasContactPerson++;
    if (isValidPhoneNumber(c.mobileNumber)) hasPhone++;
    if (c.email && c.email.trim().length > 0) hasEmail++;
  }
  return { hasContactPerson, hasPhone, hasEmail };
}

/**
 * Dynamically compute actual Credit Status facet counts from dataset
 */
export function getCreditStatusFacetCounts(status: 'active' | 'inactive' | 'all' = 'active'): {
  label: string;
  value: string;
  count: number;
}[] {
  const data = status === 'all'
    ? _allData
    : status === 'inactive'
    ? _inactiveData
    : _activeData;
  const counts: Record<string, number> = {};
  for (const c of data) {
    if (c.creditStatus) {
      counts[c.creditStatus] = (counts[c.creditStatus] || 0) + 1;
    }
  }

  const order = ['approved', 'moderate_risk', 'high_risk', 'blocked', 'no_credit'];
  return Object.entries(counts)
    .map(([value, count]) => {
      const label = value
        .split('_')
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
        .join(' ');
      return { label, value, count };
    })
    .sort((a, b) => {
      const idxA = order.indexOf(a.value);
      const idxB = order.indexOf(b.value);
      if (idxA !== -1 && idxB !== -1) return idxA - idxB;
      return b.count - a.count;
    });
}

/**
 * Dynamically compute actual Sales Person facet counts from dataset
 */
export function getSalesPersonFacetCounts(status: 'active' | 'inactive' | 'all' = 'active'): { label: string; count: number }[] {
  const data = status === 'all'
    ? _allData
    : status === 'inactive'
    ? _inactiveData
    : _activeData;
  const counts: Record<string, number> = {};
  for (const c of data) {
    if (c.salesPerson && c.salesPerson.trim().length > 0) {
      counts[c.salesPerson.trim()] = (counts[c.salesPerson.trim()] || 0) + 1;
    }
  }
  return Object.entries(counts)
    .map(([label, count]) => ({ label, count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

/**
 * Dynamically compute actual Revenue Range facet counts from dataset
 */
export function getRevenueRangeFacetCounts(status: 'active' | 'inactive' | 'all' = 'active'): {
  id: string;
  label: string;
  sublabel?: string;
  count: number;
}[] {
  const data = status === 'all'
    ? _allData
    : status === 'inactive'
    ? _inactiveData
    : _activeData;

  return JFLL_REVENUE_RANGES.map((range) => {
    const count = data.filter((c) => {
      if (status === 'active' && c.status !== 'Active') return false;
      if (status === 'inactive' && c.status === 'Active') return false;
      const rev = (status === 'all' || status === 'inactive')
        ? (c.totalBusinessTillDate ?? c.businessLast3m ?? 0)
        : (c.businessLast3m ?? 0);
      if (rev === 0 && (range.min !== undefined && range.min > 0)) return false;
      if (range.min !== undefined && range.max !== undefined) {
        return rev >= range.min && rev < range.max;
      }
      if (range.min !== undefined) {
        return rev >= range.min;
      }
      if (range.max !== undefined) {
        return rev < range.max;
      }
      return true;
    }).length;

    return {
      id: range.id,
      label: range.label,
      sublabel: range.sublabel,
      count,
    };
  });
}

/**
 * Format Indian Rupee currency concisely: ₹1.86 Cr, ₹53.44 L, ₹95,200
 */
export function formatIndianCurrency(num: number | null | undefined): string {
  if (num === null || num === undefined || isNaN(num)) return '—';
  if (num >= 10000000) {
    return `₹${(num / 10000000).toFixed(2)} Cr`;
  }
  if (num >= 100000) {
    return `₹${(num / 100000).toFixed(2)} L`;
  }
  return `₹${num.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
}

/**
 * Look up a customer record across active, inactive, and all JFLL datasets.
 */
export function findJfllCustomerById(id: string): JfllCustomer | undefined {
  return (
    _activeData.find((c) => c.id === id) ||
    _inactiveData.find((c) => c.id === id) ||
    _allData.find((c) => c.id === id)
  );
}


