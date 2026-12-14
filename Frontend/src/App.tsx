import React, { useState, useMemo, useEffect, useCallback, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { RowSelectionState } from '@tanstack/react-table';
import { AppLayout } from '@/components/layout/AppLayout';
import { SettingsModal } from '@/components/layout/SettingsModal';
import { AdminPortalModal } from '@/components/admin';
import { fetchAdminStats } from '@/services/adminService';
import {
  PeopleView,
  ApolloCompaniesView,
  DatamyneView,
  JfllCustomersView,
  ReportView,
  CommodityRadarView,
  HotLeadsView,
} from '@/components/views';
import {
  LeadDetailDrawer,
  EmailRevealDialog,
} from '@/components/leads';
import { ToastProvider, useToast, ErrorBoundary } from '@/components/ui';
import { LoginPage } from '@/components/auth/LoginPage';
import { SessionSupersededModal } from '@/components/auth/SessionSupersededModal';
import { UserSession, canAccessJfllCustomers, isViewerUser } from '@/types/auth';
import {
  getStoredSession,
  setStoredSession,
  clearStoredSession,
  checkSessionHeartbeat,
  hasUserPermission,
  SESSION_SUPERSEDED_EVENT,
  SESSION_REVOKED_EVENT,
  isOfflineSession,
  AUTH_STORAGE_KEY,
} from '@/services/authService';
import { useLeadsFilter } from '@/hooks/useLeadsFilter';
import { LeadsResponse, Lead, FilterParams } from '@/types/lead';
import { JfllCustomerDetailDrawer } from '@/components/jfll';
import { useJfllCustomersFilter } from '@/hooks/useJfllCustomersFilter';
import {
  fetchJfllCustomersFromApi,
  exportJfllCustomersCsv,
} from '@/services/jfllCustomerService';
import { JfllCustomer, JfllCustomersResponse } from '@/types/jfllCustomer';
import { DatamyneDetailDrawer } from '@/components/datamyne';
import { useDatamyneFilter } from '@/hooks/useDatamyneFilter';
import { useSidebarCollapse } from '@/hooks/useSidebarCollapse';
import {
  queryDatamyneLeads,
  exportDatamyneLeadsCsv,
  getLoadedDatamyneDataset,
  loadFullDatamyneDataset,
  subscribeToDatamyneDataset,
  isDatamyneDatasetLoading,
} from '@/services/datamyneService';
import { getLoadedTierDataset } from '@/services/tierService';
import { DatamyneLead } from '@/types/datamyneLead';
import { ApolloDetailDrawer, ApolloSubTabSwitcher } from '@/components/apollo';
import { useApolloFilter } from '@/hooks/useApolloFilter';
import {
  fetchApolloLeadsFromApi,
  fetchApolloPeopleLeads,
  exportApolloLeadsCsv,
  filterLeadsInMemory,
} from '@/services/apolloService';
import { ApolloLead } from '@/types/apolloLead';
import { createCsvBlob, triggerCsvDownload } from '@/utils/csv';
import { extractFirstDirectorName } from '@/utils/apolloUtils';
import { LogApproachModal, ConvertToActiveModal } from '@/components/approach';
import { ApproachEntityType, SalesStatus } from '@/types/approachLog';
import {
  getCachedApproachStatus,
  fetchBulkStatuses,
  syncPendingApproachOutbox,
  clearApproachLogCaches,
  APPROACH_STATUS_CHANGED_EVENT,
} from '@/services/approachLogService';
import { AssignLeadModal, LeadStatusTrackerView, QuickAddLeadModal } from '@/components/tracker';
import { clearLeadTrackerCache } from '@/services/leadTrackerService';
import { LeadTrackerCreatePayload, STANDARD_SALES_REPS } from '@/types/leadTracker';
import { GatewayHubId } from '@/types/freightCommodities';
import { HotLead, HotLeadSegment, HotLeadRegionId } from '@/types/hotLeads';

export const MAX_SELECTION_CACHE_SIZE = 500;
export const BULK_STATUS_THROTTLE_MS = 60_000;

export function updateBoundedSelectionMap<T extends { id: string }>(
  map: Map<string, T>,
  entries: T[],
  selectedIds: Set<string>,
  maxSize: number = MAX_SELECTION_CACHE_SIZE
): void {
  for (const item of entries) {
    map.delete(item.id);
    map.set(item.id, item);
  }
  if (map.size <= maxSize) return;
  for (const key of map.keys()) {
    if (map.size <= maxSize) break;
    if (!selectedIds.has(key)) {
      map.delete(key);
    }
  }
}

export function shouldRefreshBulkStatus(
  lastFetchedAt: Record<string, number>,
  entityType: ApproachEntityType,
  nowMs: number = Date.now(),
  ttlMs: number = BULK_STATUS_THROTTLE_MS
): boolean {
  const prev = lastFetchedAt[entityType];
  return !prev || nowMs - prev >= ttlMs;
}

export function buildTrackerAssignPayload(
  lead: DatamyneLead | ApolloLead,
  currentUser?: UserSession | null
): LeadTrackerCreatePayload {
  const isApollo = 'organization_name' in lead;
  const companyName = isApollo ? lead.organization_name : lead.company_name;
  const phone = lead.phone || null;
  const email = !isApollo && (lead as DatamyneLead).email ? (lead as DatamyneLead).email : null;
  const entityId = isApollo
    ? (lead as ApolloLead).organization_id || null
    : (lead as DatamyneLead).id
    ? String((lead as DatamyneLead).id)
    : null;

  const userName = currentUser?.name?.trim() || '';
  const userEmail = currentUser?.email?.trim() || '';
  const matchedRep = STANDARD_SALES_REPS.find(
    (r) =>
      (userName && r.name.toLowerCase() === userName.toLowerCase()) ||
      (userEmail && r.email.toLowerCase() === userEmail.toLowerCase())
  );
  const resolvedBranch = matchedRep
    ? matchedRep.branch === 'Delhi'
      ? 'Delhi NCR'
      : matchedRep.branch
    : 'Mumbai';
  const assignee = userName || userEmail || 'Sales Coordinator';

  return {
    company_name: companyName,
    assigned_to: assignee,
    assigned_to_email: userEmail || null,
    branch: resolvedBranch,
    contact_person:
      !isApollo && (lead as DatamyneLead).directors
        ? extractFirstDirectorName((lead as DatamyneLead).directors)
        : null,
    contact_phone: phone,
    contact_email: email,
    status: 'Assigned',
    transport_mode:
      !isApollo && (lead as DatamyneLead).transport_mode === 'Ocean'
        ? 'Ocean FCL'
        : 'Air Freight',
    routing_type: 'Not Specified',
    assigned_by: userName || userEmail || '',
    linked_entity_type: isApollo ? 'apollo' : 'datamyne',
    linked_entity_id: entityId,
    feedback_notes: `Assigned from ${isApollo ? 'Apollo database' : 'DataMyne intelligence'}.`,
  };
}


const DEFAULT_ADMIN_TOP_TAB = 'jfll-customers';
const DEFAULT_SALES_TOP_TAB = 'apollo';
const STORAGE_TAB_KEY = 'leadforge_active_top_tab';

function getInitialTopTab(user?: UserSession | null): string {
  const allowJfll = canAccessJfllCustomers(user ?? getStoredSession());
  const fallbackTab = allowJfll ? DEFAULT_ADMIN_TOP_TAB : DEFAULT_SALES_TOP_TAB;

  try {
    if (typeof window !== 'undefined') {
      const urlParams = new URLSearchParams(window.location.search);
      const tabParam = urlParams.get('tab');
      if (
        tabParam &&
        ['jfll-customers', 'apollo', 'companies', 'people', 'datamyne', 'commodity-radar', 'hot-leads', 'report', 'tracker'].includes(tabParam)
      ) {
        if (tabParam === 'jfll-customers' && !allowJfll) return fallbackTab;
        if (tabParam === 'companies' || tabParam === 'people') return 'apollo';
        return tabParam;
      }
      if (window.localStorage) {
        const saved = window.localStorage.getItem(STORAGE_TAB_KEY);
        if (
          saved &&
          ['jfll-customers', 'apollo', 'companies', 'people', 'datamyne', 'commodity-radar', 'hot-leads', 'report', 'tracker'].includes(saved)
        ) {
          if (saved === 'jfll-customers' && !allowJfll) return fallbackTab;
          if (saved === 'companies' || saved === 'people') return 'apollo';
          return saved;
        }
      }
    }
  } catch {
    // Ignore storage errors
  }
  return fallbackTab;
}

function getInitialReportTarget(): { name: string; id?: string; source?: string } | null {
  try {
    if (typeof window !== 'undefined') {
      const urlParams = new URLSearchParams(window.location.search);
      const company = urlParams.get('company') || urlParams.get('report_company');
      if (company) {
        return {
          name: company,
          id: urlParams.get('id') || urlParams.get('report_id') || undefined,
          source: urlParams.get('source') || urlParams.get('report_source') || undefined,
        };
      }
    }
  } catch {
    // Ignore URL errors
  }
  return null;
}

const VALID_COMMODITY_HUBS: Set<string> = new Set(['ALL', 'DEL', 'BOM', 'BLR', 'MAA', 'HYD', 'CCU', 'AMD', 'COK']);

function getInitialCommodityParams(): { month: number; hub: GatewayHubId } {
  try {
    if (typeof window !== 'undefined') {
      const urlParams = new URLSearchParams(window.location.search);
      const monthParam = urlParams.get('month');
      const hubParam = urlParams.get('hub')?.toUpperCase();

      let month = 11;
      if (monthParam) {
        const parsed = parseInt(monthParam, 10);
        if (!isNaN(parsed) && parsed >= 1 && parsed <= 12) {
          month = parsed;
        }
      }

      let hub: GatewayHubId = 'ALL';
      if (hubParam && VALID_COMMODITY_HUBS.has(hubParam)) {
        hub = hubParam as GatewayHubId;
      }

      return { month, hub };
    }
  } catch {
    // Ignore URL errors
  }
  return { month: 11, hub: 'ALL' };
}

function getInitialHotLeadsParams(): { segment: HotLeadSegment; q: string; region: HotLeadRegionId } {
  try {
    if (typeof window !== 'undefined') {
      const urlParams = new URLSearchParams(window.location.search);
      const segment = (urlParams.get('segment') as HotLeadSegment) || 'all';
      const q = urlParams.get('q') || '';
      const region = (urlParams.get('region') as HotLeadRegionId) || 'all';
      return { segment, q, region };
    }
  } catch {
    // Ignore URL errors
  }
  return { segment: 'all', q: '', region: 'all' };
}

function getInitialActiveNav(tab: string): string {
  if (tab === 'tracker') return 'tracker';
  if (tab === 'datamyne') return 'datamyne';
  if (tab === 'commodity-radar') return 'commodity-radar';
  if (tab === 'hot-leads') return 'hot-leads';
  if (tab === 'jfll-customers') return 'jfll-customers';
  if (tab === 'report') return 'report';
  if (tab === 'apollo' || tab === 'companies') return 'companies';
  return 'search'; // for 'people'
}

interface AppContentProps {
  onLogout: () => void;
  currentUser?: UserSession | null;
}

const AppContent: React.FC<AppContentProps> = ({ onLogout, currentUser }) => {
  const canViewJfllCustomers = canAccessJfllCustomers(currentUser);
  const [topTab, setTopTab] = useState<string>(() => getInitialTopTab(currentUser));
  const [apolloSubTab, setApolloSubTab] = useState<'companies' | 'people'>(() => {
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        const saved = window.localStorage.getItem(STORAGE_TAB_KEY);
        if (saved === 'people') return 'people';
      }
    } catch {
      // Ignore
    }
    return 'companies';
  });
  const [activeNav, setActiveNav] = useState<string>(() => getInitialActiveNav(getInitialTopTab(currentUser)));
  const [selectedReportTarget, setSelectedReportTarget] = useState<{
    name: string;
    id?: string;
    source?: string;
  } | null>(getInitialReportTarget);
  const [commodityMonth, setCommodityMonth] = useState<number>(() => getInitialCommodityParams().month);
  const [commodityHub, setCommodityHub] = useState<GatewayHubId>(() => getInitialCommodityParams().hub);
  const [hotLeadsSegment, setHotLeadsSegment] = useState<HotLeadSegment>(() => getInitialHotLeadsParams().segment);
  const [hotLeadsSearch, setHotLeadsSearch] = useState<string>(() => getInitialHotLeadsParams().q);
  const [hotLeadsRegion, setHotLeadsRegion] = useState<HotLeadRegionId>(() => getInitialHotLeadsParams().region);

  const isJfllCategory = canViewJfllCustomers && (topTab === 'jfll-customers' || activeNav === 'jfll-customers');
  const isDatamyneCategory = topTab === 'datamyne';
  const isCommodityRadarCategory = topTab === 'commodity-radar' || activeNav === 'commodity-radar';
  const isHotLeadsCategory = topTab === 'hot-leads' || activeNav === 'hot-leads';
  const isReportCategory = topTab === 'report' || activeNav === 'report';
  const isTrackerCategory = topTab === 'tracker' || activeNav === 'tracker';
  const isApolloCategory = topTab === 'apollo' || topTab === 'companies' || topTab === 'people';

  const handleNavigateToReport = (companyName: string, id?: string, source?: string) => {
    setSelectedReportTarget({ name: companyName, id, source });
    setTopTab('report');
    setActiveNav('report');
    try {
      if (typeof window !== 'undefined' && window.history?.pushState) {
        const url = new URL(window.location.href);
        url.searchParams.set('tab', 'report');
        url.searchParams.set('company', companyName);
        if (id) url.searchParams.set('id', id); else url.searchParams.delete('id');
        if (source) url.searchParams.set('source', source); else url.searchParams.delete('source');
        url.searchParams.delete('month');
        url.searchParams.delete('hub');
        window.history.pushState({}, '', url.toString());
      }
    } catch {
      // Ignore navigation history errors
    }
  };
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isAdminPortalOpen, setIsAdminPortalOpen] = useState(false);
  const [assignTargetPayload, setAssignTargetPayload] = useState<
    (Partial<LeadTrackerCreatePayload> & { company_name: string }) | null
  >(null);
  const [isMobileFilterOpen, setIsMobileFilterOpen] = useState(false);
  const { isCollapsed: isSidebarCollapsed, toggleCollapse: toggleSidebarCollapse } = useSidebarCollapse();
  const { showToast } = useToast();

  const { data: adminStats } = useQuery({
    queryKey: ['admin-stats'],
    queryFn: fetchAdminStats,
    enabled: !!currentUser && hasUserPermission(currentUser, 'admin_portal'),
    refetchInterval: 30000,
  });

  // Row selection initialized to clean empty state
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  const [isExporting, setIsExporting] = useState(false);
  const [selectedDrawerLead, setSelectedDrawerLead] = useState<Lead | null>(null);
  const [selectedEmailLead, setSelectedEmailLead] = useState<Lead | null>(null);

  const {
    filters,
    applyFilters,
    setSearch,
    setTab,
    setPage,
    toggleArrayFilter,
    toggleBooleanFilter,
    toggleStatusFilter,
    removeFilterItem,
    clearFilterCategory,
    clearAllFilters,
  } = useLeadsFilter();

  // Distinguish between Entity-Scoped Mode (company selected) and Global Browsing Mode
  const isEntityScoped = Boolean(
    (filters.organizationId && filters.organizationId.trim()) ||
    (filters.company && filters.company.trim())
  );

  // In Entity-Scoped Mode, sub-filters (q, departments, locations, status, jobTitles, tab)
  // are decoupled from queryKey so changing them NEVER triggers a network refetch!
  const leadsQueryKey = isEntityScoped
    ? ['leads', 'entity', filters.organizationId, filters.company]
    : ['leads', 'global', filters];

  const fetchLeadsFn = () => {
    if (isEntityScoped) {
      return fetchApolloPeopleLeads({
        organizationId: filters.organizationId,
        company: filters.company,
        page: 1,
        limit: 250,
      });
    }
    return fetchApolloPeopleLeads(filters);
  };

  // Fetch live Apollo logistics decision-makers synchronized with URL filters
  const { data, isLoading, isFetching, isError, error, refetch } = useQuery<LeadsResponse>({
    queryKey: leadsQueryKey,
    queryFn: fetchLeadsFn,
    enabled: !!currentUser && isApolloCategory && apolloSubTab === 'people',
    gcTime: isEntityScoped ? 1000 * 60 * 3 : 1000 * 60 * 5, // Prunes inactive company batches from browser memory after 3 mins
    staleTime: 1000 * 60 * 2,
    placeholderData: (prev, prevQuery) => {
      if (isEntityScoped) {
        const prevKey = prevQuery?.queryKey;
        if (
          prevKey &&
          prevKey[0] === 'leads' &&
          prevKey[1] === 'entity' &&
          prevKey[2] === filters.organizationId &&
          prevKey[3] === filters.company
        ) {
          return prev;
        }
        return undefined;
      }
      const prevFilters = prevQuery?.queryKey?.[2] as FilterParams | undefined;
      if (
        prevFilters &&
        prevFilters.organizationId === filters.organizationId &&
        prevFilters.company === filters.company &&
        prevFilters.q === filters.q &&
        prevFilters.tab === filters.tab
      ) {
        return prev;
      }
      return undefined;
    },
  });

  // In-memory filtered leads for active company entity or server items in global mode
  const filteredLeads = useMemo(() => {
    if (isEntityScoped) {
      return filterLeadsInMemory(data?.items || [], filters);
    }
    return data?.items || [];
  }, [isEntityScoped, data?.items, filters]);

  // Client-side pagination for Entity-Scoped Mode
  const page = filters.page || 1;
  const limit = filters.limit || 25;

  const items = useMemo(() => {
    return isEntityScoped
      ? filteredLeads.slice((page - 1) * limit, page * limit)
      : (data?.items || []);
  }, [isEntityScoped, filteredLeads, page, limit, data?.items]);

  // Responsive LeadsResponse passed to PeopleView
  const effectiveData = useMemo<LeadsResponse | undefined>(() => {
    if (!data) return undefined;
    if (isEntityScoped) {
      const total = filteredLeads.length;
      const totalPages = Math.max(1, Math.ceil(total / limit));
      const totalFormatted = total >= 1000 ? `${(total / 1000).toFixed(1)}k` : String(total);

      const baseItems = data.items || [];
      const newCount = baseItems.filter((l) => (l.decisionMaker ?? (l.status === 'NET NEW')) === true).length;

      return {
        items,
        totalEstimate: total,
        totalFormatted,
        page,
        limit,
        totalPages,
        audienceCounts: {
          all: baseItems.length,
          new: newCount,
        },
      };
    }
    return {
      ...data,
      items,
    };
  }, [data, isEntityScoped, filteredLeads.length, limit, page, items]);

  // Selection calculations
  const selectedLeadIds = useMemo(
    () => Object.keys(rowSelection).filter((id) => rowSelection[id]),
    [rowSelection]
  );
  const selectedCount = selectedLeadIds.length;
  const isAllOnPageSelected =
    items.length > 0 && items.every((lead) => rowSelection[lead.id]);
  const isSomeOnPageSelected =
    items.some((lead) => rowSelection[lead.id]) && !isAllOnPageSelected;

  const handleToggleSelectAllPage = () => {
    if (isAllOnPageSelected) {
      setRowSelection({});
    } else {
      const next: RowSelectionState = {};
      items.forEach((lead) => {
        next[lead.id] = true;
      });
      setRowSelection(next);
    }
  };

  const handleSelectAllPage = () => {
    const next: RowSelectionState = {};
    items.forEach((lead) => {
      next[lead.id] = true;
    });
    setRowSelection(next);
  };

  const handleSelectAllTotal = () => {
    const next: RowSelectionState = {};
    const allToSelect = isEntityScoped ? filteredLeads : items;
    allToSelect.forEach((l) => {
      next[l.id] = true;
    });
    setRowSelection(next);
  };

  const handleDeselectAll = () => {
    setRowSelection({});
  };

  const rowSelectionRef = useRef<RowSelectionState>(rowSelection);
  rowSelectionRef.current = rowSelection;
  const selectedPeopleMapRef = useRef<Map<string, Lead>>(new Map());
  useEffect(() => {
    const activeIds = new Set(
      Object.keys(rowSelectionRef.current).filter((id) => rowSelectionRef.current[id])
    );
    updateBoundedSelectionMap(
      selectedPeopleMapRef.current,
      [...(data?.items || []), ...items],
      activeIds
    );
  }, [data?.items, items]);

  // Indexed unified map of leads in memory for O(1) lookups during batch operations
  const getUnifiedLeadMap = () => {
    const map = new Map<string, Lead>(selectedPeopleMapRef.current);
    (data?.items || []).forEach((l) => map.set(l.id, l));
    filteredLeads.forEach((l) => map.set(l.id, l));
    items.forEach((l) => map.set(l.id, l));
    return map;
  };

  // Functional CSV Export download handler with direct client-side generation
  const handleExportCsv = async () => {
    if (!hasUserPermission(currentUser, 'export_csv')) return;
    try {
      setIsExporting(true);

      // If user selected specific rows, export directly from memory with 100% data fidelity
      if (selectedLeadIds.length > 0) {
        const leadMap = getUnifiedLeadMap();
        const leadsToExport = selectedLeadIds
          .map((id) => leadMap.get(id))
          .filter((l): l is Lead => Boolean(l));

        if (leadsToExport.length > 0) {
          const blob = createCsvBlob(
            ['ID', 'Name', 'Title', 'Company', 'Industry', 'Department', 'Status', 'Location', 'Email', 'Phone', 'Employees', 'Revenue', 'Funding'],
            leadsToExport.map((l) => [
              l.id, l.name, l.title, l.company, l.industry, l.department || '', l.status, l.location, l.email, l.phone, l.employees, l.revenue, l.funding
            ])
          );
          triggerCsvDownload(blob, `apollo_leads_export.csv`);
          showToast(`Exported ${leadsToExport.length} leads to apollo_leads_export.csv`);
          return;
        }
      }

      // Export loaded/filtered People directory leads directly via RFC-4180 CSV generator
      const fallbackLeads = isEntityScoped ? filteredLeads : (data?.items || items);
      if (fallbackLeads.length > 0) {
        const blob = createCsvBlob(
          ['ID', 'Name', 'Title', 'Company', 'Industry', 'Department', 'Status', 'Location', 'Email', 'Phone', 'Employees', 'Revenue', 'Funding'],
          fallbackLeads.map((l) => [
            l.id, l.name, l.title, l.company, l.industry, l.department || '', l.status, l.location, l.email, l.phone, l.employees, l.revenue, l.funding
          ])
        );
        triggerCsvDownload(blob, 'apollo_leads_export.csv');
        showToast(`Exported ${fallbackLeads.length} leads to apollo_leads_export.csv`);
      } else {
        showToast('No leads available to export with current filters.', 'info');
      }
    } catch (err: unknown) {
      showToast(
        (err as Error)?.message || 'Export failed. Please check network connection.',
        'error'
      );
    } finally {
      setIsExporting(false);
    }
  };

  // Open Email Reveal Modal
  const handleViewEmail = (lead: Lead) => {
    setSelectedEmailLead(lead);
  };

  // Open Lead Detail Slide-Over Drawer
  const handleLeadClick = (lead: Lead) => {
    setSelectedDrawerLead(lead);
  };

  // Sync drawer lead with latest query data if present
  const activeDrawerLead = useMemo(() => {
    if (!selectedDrawerLead) return null;
    return (data?.items || items).find((l) => l.id === selectedDrawerLead.id) || selectedDrawerLead;
  }, [data?.items, items, selectedDrawerLead]);

  // JFLL Customers filter and state management
  const {
    filters: jfllFilters,
    setSearch: setJfllSearch,
    setTab: setJfllTab,
    setCustomerStatus: setJfllCustomerStatus,
    setPage: setJfllPage,
    setLimit: setJfllLimit,
    toggleCustomerGroup: toggleJfllCustomerGroup,
    toggleType: toggleJfllType,
    toggleCreditStatus: toggleJfllCreditStatus,
    toggleSalesPerson: toggleJfllSalesPerson,
    toggleRevenueRange: toggleJfllRevenueRange,
    toggleApproachStatus: toggleJfllApproachStatus,
    setApproachStatuses: setJfllApproachStatuses,
    toggleContactOption: toggleJfllContactOption,
    handleSortChange: handleJfllSortChange,
    clearAllFilters: clearAllJfllFilters,
  } = useJfllCustomersFilter();

  const {
    data: jfllData,
    isLoading: isJfllLoading,
    isFetching: isJfllFetching,
    isError: isJfllError,
    error: jfllError,
    refetch: refetchJfll,
  } = useQuery({
    queryKey: ['jfll-customers', jfllFilters],
    queryFn: () => fetchJfllCustomersFromApi(jfllFilters),
    enabled: canViewJfllCustomers && isJfllCategory,
    placeholderData: (prev) => prev,
  });

  const emptyJfllResponse = useMemo<JfllCustomersResponse>(
    () => ({
      items: [],
      totalEstimate: 0,
      totalFormatted: '0',
      page: jfllFilters.page || 1,
      limit: jfllFilters.limit || 25,
      totalPages: 0,
      audienceCounts: {
        all: 0,
        shippers: 0,
        subagents: 0,
        overseas: 0,
        withContacts: 0,
        activeTotal: 0,
        inactiveTotal: 0,
        allTotal: 0,
      },
    }),
    [jfllFilters.page, jfllFilters.limit]
  );

  const jfllQuery = useMemo(() => jfllData ?? emptyJfllResponse, [jfllData, emptyJfllResponse]);
  const [jfllRowSelection, setJfllRowSelection] = useState<RowSelectionState>({});
  const [selectedJfllCustomer, setSelectedJfllCustomer] = useState<JfllCustomer | null>(null);
  const [isExportingJfll, setIsExportingJfll] = useState(false);

  // JFLL Selection calculations + cross-page selection cache
  const jfllItems = jfllQuery.items;
  const jfllRowSelectionRef = useRef<RowSelectionState>(jfllRowSelection);
  jfllRowSelectionRef.current = jfllRowSelection;
  const selectedJfllMapRef = useRef<Map<string, JfllCustomer>>(new Map());
  useEffect(() => {
    const activeIds = new Set(
      Object.keys(jfllRowSelectionRef.current).filter((id) => jfllRowSelectionRef.current[id])
    );
    updateBoundedSelectionMap(selectedJfllMapRef.current, jfllItems, activeIds);
  }, [jfllItems]);

  const selectedJfllIds = useMemo(
    () => Object.keys(jfllRowSelection).filter((id) => jfllRowSelection[id]),
    [jfllRowSelection]
  );
  const selectedJfllCount = selectedJfllIds.length;
  const isAllJfllOnPageSelected =
    jfllItems.length > 0 && jfllItems.every((c) => jfllRowSelection[c.id]);
  const isSomeJfllOnPageSelected =
    jfllItems.some((c) => jfllRowSelection[c.id]) && !isAllJfllOnPageSelected;

  const handleToggleSelectAllJfllPage = () => {
    if (isAllJfllOnPageSelected) {
      setJfllRowSelection({});
    } else {
      const next: RowSelectionState = {};
      jfllItems.forEach((c) => {
        next[c.id] = true;
      });
      setJfllRowSelection(next);
    }
  };

  const handleDeselectAllJfll = () => {
    setJfllRowSelection({});
  };

  const handleExportJfllCsv = () => {
    if (!hasUserPermission(currentUser, 'export_csv')) return;
    try {
      setIsExportingJfll(true);
      const selected = selectedJfllIds
        .map((id) => jfllItems.find((c) => c.id === id) || selectedJfllMapRef.current.get(id))
        .filter(Boolean) as JfllCustomer[];
      const exportList = selected.length > 0 ? selected : jfllItems;
      const blob = exportJfllCustomersCsv(exportList);
      const statusSuffix = jfllFilters.customerStatus || 'all';
      triggerCsvDownload(blob, `jfll_${statusSuffix}_customers_export.csv`);
      showToast(
        `Exported ${exportList.length} JFLL ${
          statusSuffix === 'all' ? 'total' : statusSuffix
        } customers to CSV`
      );
    } catch {
      showToast('Export failed. Please check network connection.', 'error');
    } finally {
      setIsExportingJfll(false);
    }
  };

  // DataMyne Leads filter and state management
  const {
    filters: datamyneFilters,
    setDataset: setDatamyneDataset,
    setTab: setDatamyneTab,
    setSearch: setDatamyneSearch,
    setHsCode: setDatamyneHsCode,
    setPage: setDatamynePage,
    setLimit: setDatamyneLimit,
    toggleCountry: toggleDatamyneCountry,
    toggleTransportMode: toggleDatamyneTransportMode,
    toggleCategory: toggleDatamyneCategory,
    toggleSubcategory: toggleDatamyneSubcategory,
    toggleRole: toggleDatamyneRole,
    toggleCity: toggleDatamyneCity,
    toggleTradeLane: toggleDatamyneTradeLane,
    toggleContactStatus: toggleDatamyneContactStatus,
    toggleApproachStatus: toggleDatamyneApproachStatus,
    setApproachStatuses: setDatamyneApproachStatuses,
    toggleHasDirectors: toggleDatamyneHasDirectors,
    setMinShipments: setDatamyneMinShipments,
    setMinTradedValueUsd: setDatamyneMinTradedValueUsd,
    clearAllFilters: clearAllDatamyneFilters,
    activeFilterCount: datamyneActiveFilterCount,
  } = useDatamyneFilter();

  const [datamyneDatasetVersion, setDatamyneDatasetVersion] = useState(0);
  const [isDatamyneLoading, setIsDatamyneLoading] = useState(() => isDatamyneDatasetLoading());

  useEffect(() => {
    const unsubscribe = subscribeToDatamyneDataset(() => {
      setDatamyneDatasetVersion((v) => v + 1);
      setIsDatamyneLoading(isDatamyneDatasetLoading());
    });
    if (topTab === 'datamyne') {
      loadFullDatamyneDataset().catch(() => {});
    }
    setIsDatamyneLoading(isDatamyneDatasetLoading());
    return unsubscribe;
  }, [topTab]);

  const datamyneQuery = useMemo(() => {
    return queryDatamyneLeads(datamyneFilters);
  }, [datamyneFilters, datamyneDatasetVersion]);

  const [datamyneRowSelection, setDatamyneRowSelection] = useState<RowSelectionState>({});
  const [selectedDatamyneLead, setSelectedDatamyneLead] = useState<DatamyneLead | null>(null);
  const [isExportingDatamyne, setIsExportingDatamyne] = useState(false);

  // Sales Approach & Quick Add Lead Modal States
  const [isQuickAddLeadOpen, setIsQuickAddLeadOpen] = useState(false);
  const [approachModalTarget, setApproachModalTarget] = useState<{
    entityType: ApproachEntityType;
    entityId: string;
    companyName: string;
    currentStatus: SalesStatus;
  } | null>(null);

  const [convertModalTarget, setConvertModalTarget] = useState<{
    entityType: 'datamyne' | 'jfll_customer';
    entityId: string;
    companyName: string;
  } | null>(null);

  // Flush any pending offline outbox on mount
  useEffect(() => {
    syncPendingApproachOutbox().catch(() => {});
  }, []);

  // Redirect non-admin sessions away from admin-only JFLL Customers section
  useEffect(() => {
    if (!canViewJfllCustomers && (topTab === 'jfll-customers' || activeNav === 'jfll-customers')) {
      setTopTab('apollo');
      setActiveNav('companies');
      setSelectedJfllCustomer(null);
      try {
        if (typeof window !== 'undefined' && window.localStorage?.getItem(STORAGE_TAB_KEY) === 'jfll-customers') {
          window.localStorage.setItem(STORAGE_TAB_KEY, 'apollo');
        }
      } catch {
        // Ignore storage errors
      }
    }
  }, [canViewJfllCustomers, topTab, activeNav]);

  // Throttled bulk status refresh across login & tab switches
  const bulkStatusFetchedAtRef = useRef<Record<string, number>>({});
  const bulkStatusUserRef = useRef<string | null>(null);
  useEffect(() => {
    if (!currentUser) {
      bulkStatusFetchedAtRef.current = {};
      bulkStatusUserRef.current = null;
      return;
    }
    const userKey = currentUser.email || currentUser.name || 'active';
    if (bulkStatusUserRef.current !== userKey) {
      bulkStatusFetchedAtRef.current = {};
      bulkStatusUserRef.current = userKey;
    }

    const isRelevantTab =
      topTab === 'datamyne' ||
      topTab === 'hot-leads' ||
      topTab === 'tracker' ||
      topTab === 'jfll-customers';
    if (!isRelevantTab && Object.keys(bulkStatusFetchedAtRef.current).length > 0) {
      return;
    }

    const typesToCheck: ApproachEntityType[] = ['datamyne', 'hot_leads'];
    if (canViewJfllCustomers) {
      typesToCheck.push('jfll_customer');
    }

    const now = Date.now();
    for (const entityType of typesToCheck) {
      if (shouldRefreshBulkStatus(bulkStatusFetchedAtRef.current, entityType, now)) {
        bulkStatusFetchedAtRef.current[entityType] = now;
        fetchBulkStatuses(entityType).catch(() => {
          delete bulkStatusFetchedAtRef.current[entityType];
        });
      }
    }
  }, [currentUser, topTab, canViewJfllCustomers]);

  // Listen for approach status updates to ensure tables re-query with latest data
  useEffect(() => {
    const handleApproachUpdate = () => {
      setDatamyneDatasetVersion((v) => v + 1);
      if (canViewJfllCustomers && isJfllCategory) {
        refetchJfll();
      }
    };
    window.addEventListener(APPROACH_STATUS_CHANGED_EVENT, handleApproachUpdate);
    return () => window.removeEventListener(APPROACH_STATUS_CHANGED_EVENT, handleApproachUpdate);
  }, [canViewJfllCustomers, isJfllCategory, refetchJfll]);

  const handleOpenDatamyneApproach = useCallback((lead: DatamyneLead) => {
    setApproachModalTarget({
      entityType: 'datamyne',
      entityId: lead.id,
      companyName: lead.company_name,
      currentStatus: getCachedApproachStatus('datamyne', lead.id, lead.company_name),
    });
  }, []);

  const handleOpenDatamyneConvert = useCallback((lead: DatamyneLead) => {
    setConvertModalTarget({
      entityType: 'datamyne',
      entityId: lead.id,
      companyName: lead.company_name,
    });
  }, []);

  const handleOpenJfllApproach = useCallback((customer: JfllCustomer) => {
    setApproachModalTarget({
      entityType: 'jfll_customer',
      entityId: customer.id,
      companyName: customer.fullName,
      currentStatus: getCachedApproachStatus('jfll_customer', customer.id, customer.fullName),
    });
  }, []);

  const handleOpenJfllConvert = useCallback((customer: JfllCustomer) => {
    setConvertModalTarget({
      entityType: 'jfll_customer',
      entityId: customer.id,
      companyName: customer.fullName,
    });
  }, []);

  const handleOpenHotLeadApproach = useCallback((lead: HotLead) => {
    setApproachModalTarget({
      entityType: 'hot_leads',
      entityId: String(lead.srNo),
      companyName: lead.customerName,
      currentStatus: getCachedApproachStatus('hot_leads', String(lead.srNo), lead.customerName),
    });
  }, []);

  // DataMyne Selection calculations
  const datamyneItems = datamyneQuery.items;
  const selectedDatamyneIds = useMemo(
    () => Object.keys(datamyneRowSelection).filter((id) => datamyneRowSelection[id]),
    [datamyneRowSelection]
  );
  const selectedDatamyneCount = selectedDatamyneIds.length;
  const isAllDatamyneOnPageSelected =
    datamyneItems.length > 0 && datamyneItems.every((d) => datamyneRowSelection[d.id]);
  const isSomeDatamyneOnPageSelected =
    datamyneItems.some((d) => datamyneRowSelection[d.id]) && !isAllDatamyneOnPageSelected;

  const handleToggleSelectAllDatamynePage = () => {
    if (isAllDatamyneOnPageSelected) {
      setDatamyneRowSelection({});
    } else {
      const next: RowSelectionState = {};
      datamyneItems.forEach((d) => {
        next[d.id] = true;
      });
      setDatamyneRowSelection(next);
    }
  };

  const handleDeselectAllDatamyne = () => {
    setDatamyneRowSelection({});
  };

  const handleExportDatamyneCsv = () => {
    if (!hasUserPermission(currentUser, 'export_csv')) return;
    try {
      setIsExportingDatamyne(true);
      const allLeads = getLoadedDatamyneDataset();
      const allTierLeads = getLoadedTierDataset();
      const selected = selectedDatamyneIds
        .map(
          (id) =>
            datamyneItems.find((d) => d.id === id) ||
            allLeads.find((d) => d.id === id) ||
            (allTierLeads as unknown as DatamyneLead[]).find((d) => d.id === id)
        )
        .filter(Boolean) as DatamyneLead[];
      const exportList = selected.length > 0 ? selected : datamyneItems;
      const blob = exportDatamyneLeadsCsv(exportList);
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `datamyne_${datamyneFilters.dataset || 'valid'}_leads_export.csv`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      showToast(`Exported ${exportList.length} DataMyne leads to CSV`);
    } catch {
      showToast('Export failed. Please check network connection.', 'error');
    } finally {
      setIsExportingDatamyne(false);
    }
  };

  // Cross-Navigation: Search inside People directory for decision-makers at this company
  const handleFindDecisionMakersInPeople = (
    companyName: string,
    organizationId?: string,
    domain?: string,
    director?: string
  ) => {
    setSelectedApolloDbLead(null);
    setSelectedDatamyneLead(null);
    setApolloSubTab('people');
    setTopTab('apollo');
    setActiveNav('search');
    applyFilters({
      tab: 'all',
      q: director ? director : undefined,
      company: companyName,
      domain: domain || undefined,
      organizationId: organizationId || undefined,
      page: 1,
      limit: filters.limit || 25,
      sortBy: undefined,
      sortOrder: 'asc',
      departments: [],
      jobTitles: [],
      seniority: [],
      locations: [],
      industries: [],
      status: [],
      companySize: [],
      logisticsOnly: false,
      decisionMakersOnly: false,
      hasEmailOnly: false,
      hasLinkedinOnly: false,
    });
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        window.localStorage.setItem(STORAGE_TAB_KEY, 'people');
      }
    } catch {
      // Ignore
    }
    showToast(`Showing verified decision-makers for "${companyName}"`);
  };

  const handleSwitchToPeople = () => {
    setApolloSubTab('people');
    setTopTab('people');
    setActiveNav('search');
  };

  const handleSwitchToCompanies = (companySearchTerm?: string) => {
    setApolloSubTab('companies');
    setTopTab('companies');
    setActiveNav('companies');
    if (companySearchTerm && companySearchTerm !== 'Selected Organization') {
      setApolloDbSearch(companySearchTerm);
    }
  };

  // Apollo Commercial Shippers Leads filter and state management
  const {
    filters: apolloDbFilters,
    setTab: setApolloDbTab,
    setSearch: setApolloDbSearch,
    setPage: setApolloDbPage,
    setLimit: setApolloDbLimit,
    toggleIndustry: toggleApolloDbIndustry,
    toggleCountry: toggleApolloDbCountry,
    toggleEmployeeTier: toggleApolloDbEmployeeTier,
    toggleRevenueRange: toggleApolloDbRevenueRange,
    toggleHasWebsite: toggleApolloDbHasWebsite,
    toggleHasLinkedin: toggleApolloDbHasLinkedin,
    clearAllFilters: clearAllApolloDbFilters,
    clearCategory: clearApolloDbCategory,
    activeFilterCount: apolloDbActiveFilterCount,
  } = useApolloFilter();

  const {
    data: apolloDbData,
    isLoading: isApolloDbLoading,
    isFetching: isApolloDbFetching,
    isError: isApolloDbError,
    error: apolloDbError,
    refetch: refetchApolloDb,
  } = useQuery({
    queryKey: ['apollo-db-leads', apolloDbFilters],
    queryFn: () => fetchApolloLeadsFromApi(apolloDbFilters),
    enabled: !!currentUser && isApolloCategory && apolloSubTab === 'companies',
    staleTime: 60000,
  });

  const [apolloDbRowSelection, setApolloDbRowSelection] = useState<RowSelectionState>({});
  const [selectedApolloDbLead, setSelectedApolloDbLead] = useState<ApolloLead | null>(null);
  const [isExportingApolloDb, setIsExportingApolloDb] = useState(false);

  // Apollo Selection calculations
  const apolloDbItems = apolloDbData?.items || [];
  const selectedApolloDbIds = useMemo(
    () => Object.keys(apolloDbRowSelection).filter((id) => apolloDbRowSelection[id]),
    [apolloDbRowSelection]
  );
  const selectedApolloDbCount = selectedApolloDbIds.length;
  const isAllApolloDbOnPageSelected =
    apolloDbItems.length > 0 && apolloDbItems.every((d) => apolloDbRowSelection[d.organization_id]);
  const isSomeApolloDbOnPageSelected =
    apolloDbItems.some((d) => apolloDbRowSelection[d.organization_id]) && !isAllApolloDbOnPageSelected;

  const handleToggleSelectAllApolloDbPage = () => {
    if (isAllApolloDbOnPageSelected) {
      setApolloDbRowSelection({});
    } else {
      const next: RowSelectionState = {};
      apolloDbItems.forEach((d) => {
        next[d.organization_id] = true;
      });
      setApolloDbRowSelection(next);
    }
  };

  const handleDeselectAllApolloDb = () => {
    setApolloDbRowSelection({});
  };

  const handleExportApolloDbCsv = () => {
    if (!hasUserPermission(currentUser, 'export_csv')) return;
    try {
      setIsExportingApolloDb(true);
      const selected = selectedApolloDbIds
        .map((id) => apolloDbItems.find((d) => d.organization_id === id))
        .filter(Boolean) as ApolloLead[];
      const exportList = selected.length > 0 ? selected : apolloDbItems;
      exportApolloLeadsCsv(exportList, 'apollo_freight_leads_export.csv');
      showToast(`Exported ${exportList.length} Apollo freight leads to CSV`);
    } catch {
      showToast('Export failed. Please check network connection.', 'error');
    } finally {
      setIsExportingApolloDb(false);
    }
  };

  const apolloActiveFilterCount = useMemo(() => {
    let count = 0;
    if (filters.jobTitles?.length) count += filters.jobTitles.length;
    if (filters.departments?.length) count += filters.departments.length;
    if (filters.seniority?.length) count += filters.seniority.length;
    if (filters.locations?.length) count += filters.locations.length;
    if (filters.industries?.length) count += filters.industries.length;
    if (filters.companySize?.length) count += filters.companySize.length;
    if (filters.status?.length) count += filters.status.length;
    if (filters.company || filters.organizationId) count += 1;
    if (filters.decisionMakersOnly) count += 1;
    if (filters.hasEmailOnly) count += 1;
    if (filters.hasLinkedinOnly) count += 1;
    if (filters.logisticsOnly === false) count += 1;
    return count;
  }, [filters]);

  const jfllActiveFilterCount = useMemo(() => {
    let count = 0;
    if (jfllFilters.customerGroups?.length) count += jfllFilters.customerGroups.length;
    if (jfllFilters.types?.length) count += jfllFilters.types.length;
    if (jfllFilters.hasPhone) count += 1;
    if (jfllFilters.hasEmail) count += 1;
    if (jfllFilters.hasContactPerson) count += 1;
    return count;
  }, [jfllFilters]);

  const currentActiveFilterCount = isTrackerCategory || isHotLeadsCategory
    ? 0
    : isDatamyneCategory
    ? datamyneActiveFilterCount
    : isJfllCategory
    ? jfllActiveFilterCount
    : isApolloCategory && apolloSubTab === 'companies'
    ? apolloDbActiveFilterCount
    : apolloActiveFilterCount;

  // Cleanly handles switching between top-level global directory tabs
  const handleAudienceTabChange = (tabId: string) => {
    let normalizedTab = tabId;
    if (normalizedTab === 'jfll-customers' && !canViewJfllCustomers) {
      normalizedTab = 'apollo';
      setApolloSubTab('companies');
    } else if (tabId === 'companies') {
      normalizedTab = 'apollo';
      setApolloSubTab('companies');
    } else if (tabId === 'people') {
      normalizedTab = 'apollo';
      setApolloSubTab('people');
    }
    setTopTab(normalizedTab);
    setIsMobileFilterOpen(false);

    try {
      if (typeof window !== 'undefined') {
        if (window.localStorage) {
          const storageValue = normalizedTab === 'apollo' ? apolloSubTab : normalizedTab;
          window.localStorage.setItem(STORAGE_TAB_KEY, storageValue);
        }
        if (window.history?.replaceState) {
          const url = new URL(window.location.href);
          url.searchParams.set('tab', normalizedTab);
          if (normalizedTab !== 'report') {
            url.searchParams.delete('company');
            url.searchParams.delete('id');
            url.searchParams.delete('source');
          }
          if (normalizedTab === 'commodity-radar') {
            url.searchParams.set('month', String(commodityMonth));
            url.searchParams.set('hub', commodityHub);
          } else {
            url.searchParams.delete('month');
            url.searchParams.delete('hub');
          }
          if (normalizedTab === 'hot-leads') {
            if (hotLeadsSegment && hotLeadsSegment !== 'all') {
              url.searchParams.set('segment', hotLeadsSegment);
            }
            if (hotLeadsSearch && hotLeadsSearch.trim()) {
              url.searchParams.set('q', hotLeadsSearch.trim());
            }
            if (hotLeadsRegion && hotLeadsRegion !== 'all') {
              url.searchParams.set('region', hotLeadsRegion);
            }
          } else {
            url.searchParams.delete('segment');
            url.searchParams.delete('q');
            url.searchParams.delete('region');
          }
          window.history.replaceState({}, '', url.toString());
        }
      }
    } catch {
      // Ignore storage errors
    }

    const wasEntityScoped = Boolean(filters.company || filters.organizationId || filters.q);

    if (normalizedTab === 'tracker') {
      setActiveNav('tracker');
    } else if (normalizedTab === 'datamyne') {
      setActiveNav('datamyne');
    } else if (normalizedTab === 'commodity-radar') {
      setActiveNav('commodity-radar');
    } else if (normalizedTab === 'hot-leads') {
      setActiveNav('hot-leads');
    } else if (normalizedTab === 'jfll-customers') {
      setActiveNav('jfll-customers');
    } else if (normalizedTab === 'report') {
      setActiveNav('report');
    } else if (normalizedTab === 'apollo') {
      setActiveNav(apolloSubTab === 'people' ? 'search' : 'companies');
    } else {
      setActiveNav('search');
    }

    // Clean entity-scoped filters when switching directories or resetting People
    if (wasEntityScoped) {
      applyFilters(
        (prev) => ({
          ...prev,
          company: undefined,
          organizationId: undefined,
          q: undefined,
          page: 1,
        }),
        true
      );
    }
  };

  const handleAudienceTabChangeRef = useRef(handleAudienceTabChange);
  handleAudienceTabChangeRef.current = handleAudienceTabChange;

  const handleAssignToTracker = useCallback(
    (lead: DatamyneLead | ApolloLead) => {
      const payload = buildTrackerAssignPayload(lead, currentUser);
      setAssignTargetPayload(payload);
    },
    [currentUser]
  );

  const handleAssignHotLeadToTracker = useCallback(
    (lead: HotLead) => {
      setAssignTargetPayload({
        company_name: lead.customerName,
        assigned_to: currentUser?.name || STANDARD_SALES_REPS[0]?.name || 'Snehal Birje',
        assigned_by: currentUser?.name || 'Admin',
        branch: lead.region === 'Mumbai' ? 'Mumbai' : lead.region || 'Mumbai',
        status: 'Assigned',
        transport_mode: 'Air Freight',
        routing_type: 'Freehand',
        contact_person: lead.apolloDecisionMaker !== '-' ? lead.apolloDecisionMaker : undefined,
        contact_phone: lead.phone !== '-' ? lead.phone : undefined,
        contact_email: lead.email !== '-' ? lead.email : undefined,
        linked_entity_type: 'hot_leads',
        linked_entity_id: String(lead.srNo),
        lead_source: 'Hot Leads',
      });
    },
    [currentUser]
  );

  return (
    <AppLayout
      activeNav={activeNav}
      onNavChange={(navId) => {
        if (navId === 'tracker') {
          handleAudienceTabChange('tracker');
        } else if (navId === 'datamyne') {
          handleAudienceTabChange('datamyne');
        } else if (navId === 'jfll-customers') {
          handleAudienceTabChange('jfll-customers');
        } else if (navId === 'report') {
          handleAudienceTabChange('report');
        } else if (navId === 'home' || navId === 'companies') {
          setTopTab('apollo');
          setApolloSubTab('companies');
          setActiveNav('companies');
        } else if (navId === 'search') {
          setTopTab('apollo');
          setApolloSubTab('people');
          setActiveNav('search');
        } else {
          setActiveNav(navId);
        }
      }}
      activeTab={isTrackerCategory ? 'tracker' : isReportCategory ? 'report' : isApolloCategory ? 'apollo' : topTab}
      onTabChange={handleAudienceTabChange}
      searchQuery={
        isTrackerCategory
          ? ''
          : isHotLeadsCategory
          ? hotLeadsSearch
          : isDatamyneCategory
          ? datamyneFilters.q || ''
          : isJfllCategory
          ? jfllFilters.q || ''
          : isApolloCategory && apolloSubTab === 'companies'
          ? apolloDbFilters.q || ''
          : filters.q || ''
      }
      onSearchChange={(q) => {
        if (isTrackerCategory) {
          // LeadStatusTrackerView manages its own search
        } else if (isHotLeadsCategory) {
          setHotLeadsSearch(q);
        } else if (isDatamyneCategory) {
          setDatamyneSearch(q);
        } else if (isJfllCategory) {
          setJfllSearch(q);
        } else if (isApolloCategory && apolloSubTab === 'companies') {
          setApolloDbSearch(q);
        } else {
          setSearch(q);
        }
      }}
      onSearchSubmit={(q) => {
        if (isTrackerCategory) {
          // LeadStatusTrackerView manages its own search
        } else if (isHotLeadsCategory) {
          setHotLeadsSearch(q);
        } else if (isDatamyneCategory) {
          setDatamyneSearch(q);
        } else if (isJfllCategory) {
          setJfllSearch(q);
        } else if (isApolloCategory && apolloSubTab === 'companies') {
          setApolloDbSearch(q);
        } else {
          setSearch(q);
        }
      }}
      onOpenSettings={() => setIsSettingsOpen(true)}
      onOpenAdminPortal={() => setIsAdminPortalOpen(true)}
      pendingRequestsCount={adminStats?.pending_requests_count}
      onLogout={onLogout}
      currentUser={currentUser}
      onToggleMobileFilter={() => setIsMobileFilterOpen((prev) => !prev)}
      onToggleSidebar={toggleSidebarCollapse}
      isSidebarCollapsed={isSidebarCollapsed}
      activeFilterCount={currentActiveFilterCount}
      onQuickAddLead={() => setIsQuickAddLeadOpen(true)}
    >
      {isTrackerCategory ? (
        <LeadStatusTrackerView
          currentUser={currentUser}
          isSidebarCollapsed={isSidebarCollapsed}
          onToggleSidebarCollapse={toggleSidebarCollapse}
          isMobileOpen={isMobileFilterOpen}
          onCloseMobile={() => setIsMobileFilterOpen(false)}
          onLeadClick={(_lead) => {}}
        />
      ) : isDatamyneCategory ? (
        <DatamyneView
          filters={datamyneFilters}
          query={datamyneQuery}
          isLoading={isDatamyneLoading}
          rowSelection={datamyneRowSelection}
          onRowSelectionChange={setDatamyneRowSelection}
          selectedCount={selectedDatamyneCount}
          isAllOnPageSelected={isAllDatamyneOnPageSelected}
          isSomeOnPageSelected={isSomeDatamyneOnPageSelected}
          onToggleSelectAllPage={handleToggleSelectAllDatamynePage}
          onDeselectAll={handleDeselectAllDatamyne}
          onExport={handleExportDatamyneCsv}
          isExporting={isExportingDatamyne}
          onSearchChange={setDatamyneSearch}
          setHsCode={setDatamyneHsCode}
          onDatasetChange={setDatamyneDataset}
          onTabChange={setDatamyneTab}
          onPageChange={setDatamynePage}
          toggleCountry={toggleDatamyneCountry}
          toggleTransportMode={toggleDatamyneTransportMode}
          toggleCategory={toggleDatamyneCategory}
          toggleSubcategory={toggleDatamyneSubcategory}
          toggleRole={toggleDatamyneRole}
          toggleCity={toggleDatamyneCity}
          toggleTradeLane={toggleDatamyneTradeLane}
          toggleContactStatus={toggleDatamyneContactStatus}
          toggleApproachStatus={toggleDatamyneApproachStatus}
          setApproachStatuses={setDatamyneApproachStatuses}
          toggleHasDirectors={toggleDatamyneHasDirectors}
          setMinShipments={setDatamyneMinShipments}
          setMinTradedValueUsd={setDatamyneMinTradedValueUsd}
          clearAllFilters={clearAllDatamyneFilters}
          activeFilterCount={datamyneActiveFilterCount}
          onLeadClick={(lead) => setSelectedDatamyneLead(lead)}
          onFindDecisionMakers={(companyName, domain, director) =>
            handleFindDecisionMakersInPeople(companyName, undefined, domain, director)
          }
          onLogApproach={handleOpenDatamyneApproach}
          onConvertToActive={handleOpenDatamyneConvert}
          isSidebarCollapsed={isSidebarCollapsed}
          onToggleSidebarCollapse={toggleSidebarCollapse}
          isMobileOpen={isMobileFilterOpen}
          onCloseMobile={() => setIsMobileFilterOpen(false)}
          currentUser={currentUser}
          canExportCsv={hasUserPermission(currentUser, 'export_csv')}
        />
      ) : isJfllCategory ? (
        <JfllCustomersView
          filters={jfllFilters}
          query={jfllQuery}
          isLoading={isJfllLoading || isJfllFetching}
          isError={isJfllError}
          error={jfllError}
          refetch={refetchJfll}
          rowSelection={jfllRowSelection}
          onRowSelectionChange={setJfllRowSelection}
          selectedCount={selectedJfllCount}
          isAllOnPageSelected={isAllJfllOnPageSelected}
          isSomeOnPageSelected={isSomeJfllOnPageSelected}
          onToggleSelectAllPage={handleToggleSelectAllJfllPage}
          onDeselectAll={handleDeselectAllJfll}
          onExport={handleExportJfllCsv}
          isExporting={isExportingJfll}
          onSearchChange={setJfllSearch}
          onCustomerStatusChange={setJfllCustomerStatus}
          onTabChange={setJfllTab}
          onPageChange={setJfllPage}
          onSortChange={handleJfllSortChange}
          toggleCustomerGroup={toggleJfllCustomerGroup}
          toggleType={toggleJfllType}
          toggleCreditStatus={toggleJfllCreditStatus}
          toggleSalesPerson={toggleJfllSalesPerson}
          toggleRevenueRange={toggleJfllRevenueRange}
          toggleApproachStatus={toggleJfllApproachStatus}
          setApproachStatuses={setJfllApproachStatuses}
          toggleContactOption={toggleJfllContactOption}
          clearAllFilters={clearAllJfllFilters}
          onCustomerClick={(c) => setSelectedJfllCustomer(c)}
          onLogApproach={handleOpenJfllApproach}
          onConvertToActive={handleOpenJfllConvert}
          isSidebarCollapsed={isSidebarCollapsed}
          onToggleSidebarCollapse={toggleSidebarCollapse}
          isMobileOpen={isMobileFilterOpen}
          onCloseMobile={() => setIsMobileFilterOpen(false)}
          currentUser={currentUser}
          canExportCsv={hasUserPermission(currentUser, 'export_csv')}
        />
      ) : isReportCategory ? (
        <ReportView
          initialCompany={selectedReportTarget?.name}
          initialLeadId={selectedReportTarget?.id}
          initialSource={selectedReportTarget?.source}
          currentUser={currentUser}
          onSignInAgain={onLogout}
        />
      ) : isCommodityRadarCategory ? (
        <CommodityRadarView
          initialMonth={commodityMonth}
          initialHub={commodityHub}
          onFilterChange={(m, h) => {
            setCommodityMonth(m);
            setCommodityHub(h);
            try {
              if (typeof window !== 'undefined' && window.history?.replaceState) {
                const url = new URL(window.location.href);
                url.searchParams.set('tab', 'commodity-radar');
                url.searchParams.set('month', String(m));
                url.searchParams.set('hub', h);
                window.history.replaceState({}, '', url.toString());
              }
            } catch {
              // Ignore navigation history errors
            }
          }}
          onFindInDatamyne={(query) => {
            handleAudienceTabChange('datamyne');
            setDatamyneSearch(query);
          }}
          onFindInApollo={(query) => {
            handleAudienceTabChange('apollo');
            setApolloSubTab('people');
            setSearch(query);
          }}
          onNavigateToReport={(companyName) => {
            handleNavigateToReport(companyName, undefined, 'Commodity Radar');
          }}
        />
      ) : isHotLeadsCategory ? (
        <HotLeadsView
          initialSegment={hotLeadsSegment}
          onAssignToTracker={handleAssignHotLeadToTracker}
          initialSearchQuery={hotLeadsSearch}
          initialRegion={hotLeadsRegion}
          onFilterChange={(seg, q, reg) => {
            setHotLeadsSegment(seg);
            setHotLeadsSearch(q);
            setHotLeadsRegion(reg);
            try {
              if (typeof window !== 'undefined' && window.history?.replaceState) {
                const url = new URL(window.location.href);
                url.searchParams.set('tab', 'hot-leads');
                if (seg && seg !== 'all') {
                  url.searchParams.set('segment', seg);
                } else {
                  url.searchParams.delete('segment');
                }
                if (q && q.trim()) {
                  url.searchParams.set('q', q.trim());
                } else {
                  url.searchParams.delete('q');
                }
                if (reg && reg !== 'all') {
                  url.searchParams.set('region', reg);
                } else {
                  url.searchParams.delete('region');
                }
                window.history.replaceState({}, '', url.toString());
              }
            } catch {
              // Ignore navigation history errors
            }
          }}
          onFindInDatamyne={(query) => {
            handleAudienceTabChange('datamyne');
            setDatamyneSearch(query);
          }}
          onFindInApollo={(query) => {
            handleAudienceTabChange('apollo');
            setApolloSubTab('people');
            setSearch(query);
          }}
          onNavigateToReport={(companyName, id, source) => {
            handleNavigateToReport(companyName, id, source || 'hot_leads');
          }}
          onLogApproach={handleOpenHotLeadApproach}
          currentUser={currentUser}
        />
      ) : isApolloCategory && apolloSubTab === 'companies' ? (
        <ApolloCompaniesView
          filters={apolloDbFilters}
          data={apolloDbData}
          isLoading={isApolloDbLoading || isApolloDbFetching}
          isError={isApolloDbError}
          error={apolloDbError}
          refetch={refetchApolloDb}
          rowSelection={apolloDbRowSelection}
          onRowSelectionChange={setApolloDbRowSelection}
          selectedCount={selectedApolloDbCount}
          isAllOnPageSelected={isAllApolloDbOnPageSelected}
          isSomeOnPageSelected={isSomeApolloDbOnPageSelected}
          onToggleSelectAllPage={handleToggleSelectAllApolloDbPage}
          onDeselectAll={handleDeselectAllApolloDb}
          onExport={handleExportApolloDbCsv}
          isExporting={isExportingApolloDb}
          currentUser={currentUser}
          canExportCsv={hasUserPermission(currentUser, 'export_csv')}
          onSearchChange={setApolloDbSearch}
          onToggleIndustry={toggleApolloDbIndustry}
          onToggleCountry={toggleApolloDbCountry}
          onToggleEmployeeTier={toggleApolloDbEmployeeTier}
          onToggleRevenueRange={toggleApolloDbRevenueRange}
          onToggleHasWebsite={toggleApolloDbHasWebsite}
          onToggleHasLinkedin={toggleApolloDbHasLinkedin}
          onClearCategory={clearApolloDbCategory}
          onClearAllFilters={clearAllApolloDbFilters}
          onTabChange={setApolloDbTab}
          onPageChange={setApolloDbPage}
          onLeadClick={(lead) => setSelectedApolloDbLead(lead)}
          onFindDecisionMakers={(companyName, organizationId) => {
            setApolloSubTab('people');
            handleFindDecisionMakersInPeople(companyName, organizationId);
          }}
          onSwitchToPeople={handleSwitchToPeople}
          subTabHeader={
            <ApolloSubTabSwitcher
              activeSubTab="companies"
              onSubTabChange={(tab) => {
                setApolloSubTab(tab);
                setActiveNav(tab === 'people' ? 'search' : 'companies');
              }}
              companiesCount={apolloDbData?.totalFormatted || '686.7k'}
              peopleCount={effectiveData?.totalFormatted || '684.1k'}
            />
          }
          isSidebarCollapsed={isSidebarCollapsed}
          onToggleSidebarCollapse={toggleSidebarCollapse}
          isMobileOpen={isMobileFilterOpen}
          onCloseMobile={() => setIsMobileFilterOpen(false)}
        />
      ) : (
        <PeopleView
          filters={filters}
          data={effectiveData}
          isLoading={isLoading || isFetching}
          isError={isError}
          error={error}
          refetch={refetch}
          items={items}
          rowSelection={rowSelection}
          onRowSelectionChange={setRowSelection}
          selectedCount={selectedCount}
          isAllOnPageSelected={isAllOnPageSelected}
          isSomeOnPageSelected={isSomeOnPageSelected}
          onToggleSelectAllPage={handleToggleSelectAllPage}
          onSelectAllPage={handleSelectAllPage}
          onSelectAllTotal={handleSelectAllTotal}
          onDeselectAll={handleDeselectAll}
          onExport={handleExportCsv}
          isExporting={isExporting}
          onSearchChange={setSearch}
          onToggleArrayFilter={toggleArrayFilter}
          onToggleBooleanFilter={toggleBooleanFilter}
          onToggleStatusFilter={toggleStatusFilter}
          onClearCategory={clearFilterCategory}
          onRemoveFilter={removeFilterItem}
          onClearAllFilters={clearAllFilters}
          onTabChange={setTab}
          onPageChange={setPage}
          onLeadClick={handleLeadClick}
          onViewEmail={handleViewEmail}
          onSwitchToCompanies={(companyName) => {
            handleSwitchToCompanies(companyName);
          }}
          subTabHeader={
            isApolloCategory ? (
              <ApolloSubTabSwitcher
                activeSubTab="people"
                onSubTabChange={(tab) => {
                  setApolloSubTab(tab);
                  setActiveNav(tab === 'people' ? 'search' : 'companies');
                }}
                companiesCount={apolloDbData?.totalFormatted || '686.7k'}
                peopleCount={effectiveData?.totalFormatted || '684.1k'}
              />
            ) : null
          }
          isSidebarCollapsed={isSidebarCollapsed}
          onToggleSidebarCollapse={toggleSidebarCollapse}
          isMobileOpen={isMobileFilterOpen}
          onCloseMobile={() => setIsMobileFilterOpen(false)}
          currentUser={currentUser}
          isViewer={isViewerUser(currentUser)}
          canExportCsv={hasUserPermission(currentUser, 'export_csv')}
        />
      )}

      {/* Slide-over Lead Detail Drawer */}
      <ErrorBoundary
        fallbackTitle="Unable to display lead details"
        onReset={() => setSelectedDrawerLead(null)}
      >
        <LeadDetailDrawer
          isOpen={!!selectedDrawerLead}
          lead={activeDrawerLead}
          onClose={() => setSelectedDrawerLead(null)}
          onCopy={(_text, _type) => {}}
          onAddToSequence={(_l) => {}}
          onComposeEmail={(_l) => {}}
        />
      </ErrorBoundary>

      {/* Slide-over JFLL Customer Details Drawer (Admin-only) */}
      {canViewJfllCustomers && (
        <ErrorBoundary
          fallbackTitle="Unable to display JFLL customer profile"
          onReset={() => setSelectedJfllCustomer(null)}
        >
          <JfllCustomerDetailDrawer
            isOpen={!!selectedJfllCustomer}
            customer={selectedJfllCustomer}
            onClose={() => setSelectedJfllCustomer(null)}
            onLogApproach={handleOpenJfllApproach}
            onConvertToActive={handleOpenJfllConvert}
          />
        </ErrorBoundary>
      )}

      {/* Slide-over DataMyne Lead Details Drawer */}
      <ErrorBoundary
        fallbackTitle="Unable to display DataMyne lead details"
        onReset={() => setSelectedDatamyneLead(null)}
      >
        <DatamyneDetailDrawer
          isOpen={!!selectedDatamyneLead}
          lead={selectedDatamyneLead}
          onClose={() => setSelectedDatamyneLead(null)}
          onFindDecisionMakers={(companyName, domain, director) =>
            handleFindDecisionMakersInPeople(companyName, undefined, domain, director)
          }
          onLogApproach={handleOpenDatamyneApproach}
          onAssignToTracker={handleAssignToTracker}
          onConvertToActive={handleOpenDatamyneConvert}
          onGenerateReport={(name, id, source) => {
            setSelectedDatamyneLead(null);
            handleNavigateToReport(name, id, source);
          }}
        />
      </ErrorBoundary>

      {/* Slide-over Apollo Commercial Shipper Details Drawer */}
      <ErrorBoundary
        fallbackTitle="Unable to display Apollo shipper profile"
        onReset={() => setSelectedApolloDbLead(null)}
      >
        <ApolloDetailDrawer
          isOpen={!!selectedApolloDbLead}
          lead={selectedApolloDbLead}
          onClose={() => setSelectedApolloDbLead(null)}
          onFindDecisionMakers={handleFindDecisionMakersInPeople}
          onAssignToTracker={handleAssignToTracker}
          onGenerateReport={(name, id, source) => {
            setSelectedApolloDbLead(null);
            handleNavigateToReport(name, id, source);
          }}
        />
      </ErrorBoundary>


      {/* Quick Email Reveal Dialog */}
      <EmailRevealDialog
        isOpen={!!selectedEmailLead}
        lead={selectedEmailLead}
        onClose={() => setSelectedEmailLead(null)}
        onViewProfile={(l) => {
          setSelectedEmailLead(null);
          setSelectedDrawerLead(l);
        }}
      />

      {/* Prospecting Settings Modal */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        pageSize={
          isJfllCategory
            ? jfllFilters.limit || 25
            : isDatamyneCategory
            ? datamyneFilters.limit || 25
            : isApolloCategory && apolloSubTab === 'companies'
            ? apolloDbFilters.limit || 25
            : filters.limit || 25
        }
        onPageSizeChange={(size) => {
          applyFilters((prev) => ({ ...prev, limit: size, page: 1 }));
          setJfllLimit(size);
          setDatamyneLimit(size);
          setApolloDbLimit(size);
        }}
      />

      {/* Root Administration Access Portal */}
      <AdminPortalModal
        isOpen={isAdminPortalOpen}
        onClose={() => setIsAdminPortalOpen(false)}
        currentUserEmail={currentUser?.email}
      />

      {/* Global Streamlined Salesperson Quick Add Lead Modal */}
      <QuickAddLeadModal
        isOpen={isQuickAddLeadOpen}
        onClose={() => setIsQuickAddLeadOpen(false)}
        currentUser={currentUser}
        onCreated={(lead) => {
          showToast(`Saved "${lead.company_name}" to AWS Lead Database`);
        }}
      />

      {/* Shared Admin/User Lead Assignment Modal */}
      <AssignLeadModal
        isOpen={!!assignTargetPayload}
        onClose={() => setAssignTargetPayload(null)}
        currentUser={currentUser}
        initialData={assignTargetPayload}
        onAssigned={(lead) => {
          showToast(`Assigned "${lead.company_name}" to ${lead.assigned_to}`);
          setSelectedDatamyneLead(null);
          setSelectedApolloDbLead(null);
          handleAudienceTabChangeRef.current('tracker');
        }}
      />

      {/* Sales Coordinator Approach Logging Modal */}
      {approachModalTarget && (
        <LogApproachModal
          isOpen={!!approachModalTarget}
          onClose={() => setApproachModalTarget(null)}
          entityType={approachModalTarget.entityType}
          entityId={approachModalTarget.entityId}
          companyName={approachModalTarget.companyName}
          currentStatus={approachModalTarget.currentStatus}
          onSuccess={() => {
            if (canViewJfllCustomers && approachModalTarget.entityType === 'jfll_customer') {
              refetchJfll();
            }
          }}
        />
      )}

      {/* Convert Inactive Client to Active Modal */}
      {convertModalTarget && (
        <ConvertToActiveModal
          isOpen={!!convertModalTarget}
          onClose={() => setConvertModalTarget(null)}
          entityType={convertModalTarget.entityType}
          entityId={convertModalTarget.entityId}
          companyName={convertModalTarget.companyName}
          onSuccess={() => {
            if (canViewJfllCustomers) {
              refetchJfll();
            }
          }}
        />
      )}
    </AppLayout>
  );
};

export const App: React.FC = () => {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<UserSession | null>(getStoredSession);
  const [isSessionSuperseded, setIsSessionSuperseded] = useState(false);

  const purgeClientCaches = useCallback(() => {
    clearStoredSession();
    clearApproachLogCaches(true);
    clearLeadTrackerCache(true);
    queryClient.clear();
  }, [queryClient]);

  // Listen for session superseded/revoked events and cross-tab storage changes
  useEffect(() => {
    const handleSuperseded = () => {
      purgeClientCaches();
      setSession(null);
      setIsSessionSuperseded(true);
    };

    const handleRevoked = () => {
      purgeClientCaches();
      setSession(null);
    };

    const handleStorageChange = (e: StorageEvent) => {
      if (e.key === AUTH_STORAGE_KEY) {
        if (e.newValue) {
          try {
            setSession(JSON.parse(e.newValue));
            setIsSessionSuperseded(false);
          } catch {
            setSession(null);
          }
        } else {
          setSession(null);
        }
      }
    };

    window.addEventListener(SESSION_SUPERSEDED_EVENT, handleSuperseded);
    window.addEventListener(SESSION_REVOKED_EVENT, handleRevoked);
    window.addEventListener('storage', handleStorageChange);
    return () => {
      window.removeEventListener(SESSION_SUPERSEDED_EVENT, handleSuperseded);
      window.removeEventListener(SESSION_REVOKED_EVENT, handleRevoked);
      window.removeEventListener('storage', handleStorageChange);
    };
  }, [purgeClientCaches]);

  // Immediate mount check + periodic heartbeat every 60 seconds for single-device session integrity
  useEffect(() => {
    if (!session?.token || isOfflineSession(session)) return;
    let cancelled = false;

    const runHeartbeat = async () => {
      const res = await checkSessionHeartbeat(session.token);
      if (cancelled) return;
      if (res.superseded) {
        purgeClientCaches();
        setSession(null);
        setIsSessionSuperseded(true);
      } else if (res.revoked || !res.active) {
        purgeClientCaches();
        setSession(null);
      }
    };

    void runHeartbeat();
    const interval = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        return; // Skip background polling when tab is hidden
      }
      void runHeartbeat();
    }, 60000);

    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [session, purgeClientCaches]);

  const handleLoginSuccess = (newSession: UserSession) => {
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        const defaultTab = canAccessJfllCustomers(newSession)
          ? DEFAULT_ADMIN_TOP_TAB
          : DEFAULT_SALES_TOP_TAB;
        window.localStorage.setItem(STORAGE_TAB_KEY, defaultTab);
      }
    } catch {
      // Ignore
    }
    setStoredSession(newSession);
    setSession(newSession);
    setIsSessionSuperseded(false);
  };

  const handleLogout = () => {
    purgeClientCaches();
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        window.localStorage.removeItem(STORAGE_TAB_KEY);
      }
    } catch {
      // Ignore
    }
    setSession(null);
  };

  if (!session) {
    return (
      <>
        <LoginPage onLoginSuccess={handleLoginSuccess} />
        <SessionSupersededModal
          isOpen={isSessionSuperseded}
          onAcknowledge={() => setIsSessionSuperseded(false)}
        />
      </>
    );
  }

  return (
    <ToastProvider>
      <AppContent onLogout={handleLogout} currentUser={session} />
      <SessionSupersededModal
        isOpen={isSessionSuperseded}
        onAcknowledge={() => setIsSessionSuperseded(false)}
      />
    </ToastProvider>
  );
};

export default App;
