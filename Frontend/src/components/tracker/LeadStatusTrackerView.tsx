import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Building2,
  AlertTriangle,
  Plus,
  RefreshCw,
  TrendingUp,
  LayoutList,
  Columns3,
  TableProperties,
} from 'lucide-react';
import {
  CLOSED_TRACKER_STATUSES,
  LeadTrackerFilterParams,
  LeadTrackerItem,
  TrackerStatus,
} from '@/types/leadTracker';
import { canAssignTrackerLeadToOthers, UserSession } from '@/types/auth';
import {
  computeTrackerKPIsInMemory,
  exportTrackedLeadsCsv,
  fetchTrackedLeads,
  updateTrackedLead,
  TRACKER_UPDATED_EVENT,
} from '@/services/leadTrackerService';
import { triggerCsvDownload } from '@/utils/csv';
import { LeadTrackerTable } from './LeadTrackerTable';
import { LeadTrackerPipelineTable } from './LeadTrackerPipelineTable';
import { LeadTrackerKanban } from './LeadTrackerKanban';
import { LeadTrackerDrawer } from './LeadTrackerDrawer';
import { LeadTrackerFilterSidebar } from './LeadTrackerFilterSidebar';
import { QuickAddLeadModal } from './QuickAddLeadModal';
import { ExportCsvButton, useToastOptional } from '@/components/ui';

export type TrackerLeadScope = 'all' | 'direct' | 'mine';

export interface LeadStatusTrackerViewProps {
  initialBranch?: string;
  initialRep?: string;
  initialScope?: TrackerLeadScope;
  todayStr?: string;
  currentUser?: UserSession | null;
  onLeadClick?: (lead: LeadTrackerItem) => void;
  isMobileOpen?: boolean;
  onCloseMobile?: () => void;
  isSidebarCollapsed?: boolean;
  onToggleSidebarCollapse?: () => void;
  className?: string;
}

export const LeadStatusTrackerView: React.FC<LeadStatusTrackerViewProps> = ({
  initialBranch = 'All',
  initialRep = 'All',
  initialScope = 'all',
  todayStr,
  currentUser,
  onLeadClick,
  isMobileOpen = false,
  onCloseMobile,
  isSidebarCollapsed = false,
  onToggleSidebarCollapse,
  className = '',
}) => {
  // Leads state
  const [rawLeads, setRawLeads] = useState<LeadTrackerItem[]>([]);
  const kpis = React.useMemo(
    () => computeTrackerKPIsInMemory(rawLeads, todayStr),
    [rawLeads, todayStr]
  );
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [trackerError, setTrackerError] = useState<string | null>(null);
  const toast = useToastOptional();
  const toastRef = useRef(toast);
  toastRef.current = toast;

  // Filters & Scope Tabs state
  const [leadScope, setLeadScope] = useState<TrackerLeadScope>(initialScope);
  const [selectedBranch, setSelectedBranch] = useState<string>(initialBranch);
  const [selectedReportSentBranch, setSelectedReportSentBranch] = useState<string>('All');
  const [selectedRep, setSelectedRep] = useState<string>(initialRep);
  const [selectedStatus, setSelectedStatus] = useState<string>('All');
  const [selectedTransportMode, setSelectedTransportMode] = useState<string>('All');
  const [selectedRoutingType, setSelectedRoutingType] = useState<string>('All');
  const [selectedSourceType, setSelectedSourceType] = useState<string>('All');
  const [isOverdueOnly, setIsOverdueOnly] = useState<boolean>(false);
  const [searchQuery, setSearchQuery] = useState<string>('');

  // View mode switcher: Table View vs Pipeline Board (Kanban) vs Pipeline Status Summary
  const [viewMode, setViewMode] = useState<'table' | 'kanban' | 'pipeline'>('table');

  // Sorting state
  const [sortBy, setSortBy] = useState<string>('updated_at');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');

  // Drawer & Quick Add Modal state
  const [selectedLead, setSelectedLead] = useState<LeadTrackerItem | null>(null);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [drawerMode, setDrawerMode] = useState<'edit' | 'create'>('edit');
  const [isQuickAddOpen, setIsQuickAddOpen] = useState(false);

  /**
   * Loads both tracked leads and KPI telemetry.
   */
  const loadTrackerData = useCallback(async (silent = false) => {
    if (!silent) setIsLoading(true);
    else setIsRefreshing(true);
    setTrackerError(null);

    try {
      const filters: LeadTrackerFilterParams = {
        branch: selectedBranch,
        report_sent_branch: selectedReportSentBranch,
        assigned_to: selectedRep,
        status: selectedStatus === 'Active' ? 'All' : selectedStatus,
        overdue_only: isOverdueOnly,
        search: searchQuery.trim() || undefined,
        sort_by: sortBy,
        order: sortOrder,
      };

      const loadedLeads = await fetchTrackedLeads(filters);

      let resultLeads = loadedLeads;
      if (selectedStatus === 'Active') {
        resultLeads = resultLeads.filter((l) => !CLOSED_TRACKER_STATUSES.includes(l.status));
      }
      if (selectedTransportMode && selectedTransportMode !== 'All') {
        resultLeads = resultLeads.filter((l) => l.transport_mode === selectedTransportMode);
      }
      if (selectedRoutingType && selectedRoutingType !== 'All') {
        resultLeads = resultLeads.filter((l) => l.routing_type === selectedRoutingType);
      }
      if (selectedSourceType && selectedSourceType !== 'All') {
        resultLeads = resultLeads.filter((l) => l.linked_entity_type === selectedSourceType);
      }

      setRawLeads(resultLeads);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load tracked leads.';
      setTrackerError(msg);
      toastRef.current?.showToast(msg, 'error');
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, [
    selectedBranch,
    selectedReportSentBranch,
    selectedRep,
    selectedStatus,
    selectedTransportMode,
    selectedRoutingType,
    selectedSourceType,
    isOverdueOnly,
    searchQuery,
    sortBy,
    sortOrder,
  ]);

  const isLeadCreatedByCurrentUser = useCallback(
    (lead: LeadTrackerItem): boolean => {
      if (!currentUser) return false;
      const userEmail = currentUser.email?.trim().toLowerCase();
      const userName = currentUser.name?.trim().toLowerCase();
      if (userEmail) {
        if (lead.created_by_email?.trim().toLowerCase() === userEmail) return true;
        if (lead.assigned_to_email?.trim().toLowerCase() === userEmail && lead.linked_entity_type === 'custom') {
          return true;
        }
      }
      if (userName) {
        if (lead.created_by?.trim().toLowerCase() === userName) return true;
        if (lead.assigned_to?.trim().toLowerCase() === userName && lead.linked_entity_type === 'custom') {
          return true;
        }
      }
      return false;
    },
    [currentUser]
  );

  const directEntriesCount = React.useMemo(
    () => rawLeads.filter((l) => l.linked_entity_type === 'custom').length,
    [rawLeads]
  );

  const myAddedCount = React.useMemo(
    () => rawLeads.filter(isLeadCreatedByCurrentUser).length,
    [rawLeads, isLeadCreatedByCurrentUser]
  );

  const leads = React.useMemo(() => {
    if (leadScope === 'direct') {
      return rawLeads.filter((l) => l.linked_entity_type === 'custom');
    }
    if (leadScope === 'mine') {
      return rawLeads.filter(isLeadCreatedByCurrentUser);
    }
    return rawLeads;
  }, [rawLeads, leadScope, isLeadCreatedByCurrentUser]);

  // Initial fetch and reload on filter changes
  useEffect(() => {
    loadTrackerData();
  }, [loadTrackerData]);

  // Listen for global custom event when another tab adds a lead
  useEffect(() => {
    const handleRemoteUpdate = () => {
      loadTrackerData(true);
    };

    if (typeof window !== 'undefined') {
      window.addEventListener(TRACKER_UPDATED_EVENT, handleRemoteUpdate);
      return () => {
        window.removeEventListener(TRACKER_UPDATED_EVENT, handleRemoteUpdate);
      };
    }
  }, [loadTrackerData]);

  // Multi-user team synchronization: 30-second background cadence & tab visibility refocus
  useEffect(() => {
    if (typeof document === 'undefined') return;

    const intervalId = setInterval(() => {
      if (document.visibilityState === 'visible') {
        loadTrackerData(true);
      }
    }, 30000);

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        loadTrackerData(true);
      }
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [loadTrackerData]);

  // Handlers for drawer / modal actions
  const handleOpenAddLead = () => {
    setIsQuickAddOpen(true);
  };

  const handleSelectLead = (lead: LeadTrackerItem) => {
    setSelectedLead(lead);
    setDrawerMode('edit');
    setIsDrawerOpen(true);
    onLeadClick?.(lead);
  };

  const handleCloseDrawer = () => {
    setIsDrawerOpen(false);
    setSelectedLead(null);
  };

  const handleLeadSaved = (updated: LeadTrackerItem) => {
    setSelectedLead(updated);
    loadTrackerData(true);
  };

  const handleLeadCreated = () => {
    loadTrackerData(true);
  };

  const handleLeadDeleted = () => {
    setSelectedLead(null);
    setIsDrawerOpen(false);
    loadTrackerData(true);
  };

  const handleExportCsv = () => {
    if (isExporting || leads.length === 0) return;
    setIsExporting(true);
    try {
      const blob = exportTrackedLeadsCsv(leads);
      const dateStr = new Date().toISOString().slice(0, 10);
      triggerCsvDownload(blob, `jfll_lead_tracker_export_${dateStr}.csv`);
    } finally {
      setIsExporting(false);
    }
  };

  // Quick inline status change handler with optimistic update and rollback on error
  const handleInlineStatusChange = async (leadId: string, newStatus: TrackerStatus) => {
    const existingLead = rawLeads.find((l) => l.id === leadId);
    const previousStatus = existingLead?.status;
    if (previousStatus === newStatus) return;

    if (
      newStatus === 'Report Sent' &&
      existingLead &&
      (!existingLead.report_sent_to?.trim() || !existingLead.report_sent_branch?.trim())
    ) {
      setSelectedLead({ ...existingLead, status: 'Report Sent' });
      setDrawerMode('edit');
      setIsDrawerOpen(true);
      toastRef.current?.showToast(
        'Please enter Report sent to and branch before saving Report Sent.',
        'info'
      );
      return;
    }

    setTrackerError(null);
    setRawLeads((prev) =>
      prev.map((l) => (l.id === leadId ? { ...l, status: newStatus } : l))
    );

    try {
      await updateTrackedLead(leadId, { status: newStatus });
      loadTrackerData(true);
    } catch (err) {
      if (previousStatus !== undefined) {
        setRawLeads((prev) =>
          prev.map((l) => (l.id === leadId ? { ...l, status: previousStatus } : l))
        );
      }
      const msg = err instanceof Error ? err.message : 'Failed to update lead status.';
      setTrackerError(msg);
      toastRef.current?.showToast(msg, 'error');
    }
  };

  // Sort change handler
  const handleSortChange = (field: string) => {
    if (sortBy === field) {
      setSortOrder((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(field);
      setSortOrder('asc');
    }
  };

  const handleResetFilters = () => {
    setLeadScope('all');
    setSelectedBranch('All');
    setSelectedReportSentBranch('All');
    setSelectedRep('All');
    setSelectedStatus('All');
    setSelectedTransportMode('All');
    setSelectedRoutingType('All');
    setSelectedSourceType('All');
    setIsOverdueOnly(false);
    setSearchQuery('');
  };

  const activeFilterCount =
    (leadScope !== 'all' ? 1 : 0) +
    (selectedBranch !== 'All' ? 1 : 0) +
    (selectedReportSentBranch !== 'All' ? 1 : 0) +
    (selectedRep !== 'All' ? 1 : 0) +
    (selectedStatus !== 'All' ? 1 : 0) +
    (selectedTransportMode !== 'All' ? 1 : 0) +
    (selectedRoutingType !== 'All' ? 1 : 0) +
    (selectedSourceType !== 'All' ? 1 : 0) +
    (isOverdueOnly ? 1 : 0) +
    (searchQuery.trim() ? 1 : 0);

  return (
    <div className={`flex-1 flex w-full h-full min-h-0 overflow-hidden bg-white ${className}`}>
      {/* 1. Dedicated Left Filter Sidebar (Desktop Persistent + Mobile Drawer) */}
      <LeadTrackerFilterSidebar
        selectedBranch={selectedBranch}
        onSelectBranch={setSelectedBranch}
        selectedReportSentBranch={selectedReportSentBranch}
        onSelectReportSentBranch={setSelectedReportSentBranch}
        selectedRep={selectedRep}
        onSelectRep={setSelectedRep}
        selectedStatus={selectedStatus}
        onSelectStatus={setSelectedStatus}
        isOverdueOnly={isOverdueOnly}
        onToggleOverdueOnly={() => setIsOverdueOnly((prev) => !prev)}
        selectedTransportMode={selectedTransportMode}
        onSelectTransportMode={setSelectedTransportMode}
        selectedRoutingType={selectedRoutingType}
        onSelectRoutingType={setSelectedRoutingType}
        selectedSourceType={selectedSourceType}
        onSelectSourceType={setSelectedSourceType}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        onResetFilters={handleResetFilters}
        activeFilterCount={activeFilterCount}
        kpis={kpis}
        leads={leads}
        isCollapsed={isSidebarCollapsed}
        onToggleCollapse={onToggleSidebarCollapse}
        isMobileOpen={isMobileOpen}
        onCloseMobile={onCloseMobile}
        canFilterByRep={!currentUser || canAssignTrackerLeadToOthers(currentUser)}
      />

      {/* 2. Main Workspace Frame */}
      <div className="flex-1 flex flex-col min-w-0 h-full overflow-hidden bg-slate-50">
        {/* Top Header Toolbar: Structured 2-row hierarchy (Title & CTAs on row 1, Scope & View Switchers on row 2) */}
        <header className="bg-white border-b border-slate-200/90 shrink-0">
          {/* Row 1: Identity & Primary Actions */}
          <div className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 border-b border-slate-100">
            <div className="flex items-center gap-2.5 min-w-0">
              <h1 className="text-sm font-bold text-slate-900 tracking-tight flex items-center gap-1.5 whitespace-nowrap">
                <Building2 className="w-4 h-4 text-blue-600 shrink-0" aria-hidden="true" />
                <span>Lead Status Tracker</span>
                {isRefreshing && <RefreshCw className="w-3.5 h-3.5 text-blue-600 animate-spin shrink-0" aria-hidden="true" />}
              </h1>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold bg-blue-50 text-blue-800 border border-blue-200 uppercase tracking-wider whitespace-nowrap">
                <TrendingUp className="w-3 h-3 text-blue-700 shrink-0" aria-hidden="true" />
                <span>
                  {!currentUser || canAssignTrackerLeadToOthers(currentUser)
                    ? 'Executive Sales Command'
                    : 'My Assigned Leads'}
                </span>
              </span>
            </div>

            {/* Action CTAs */}
            <div className="flex items-center gap-2 shrink-0">
              <span className="text-[11px] text-slate-600 hidden md:inline mr-1 tabular-nums whitespace-nowrap">
                Showing <strong className="text-slate-900 font-semibold">{leads.length}</strong> leads
                {selectedBranch !== 'All' && ` in ${selectedBranch}`}
                {selectedRep !== 'All' && ` (${selectedRep})`}
              </span>

              <ExportCsvButton
                onClick={handleExportCsv}
                isExporting={isExporting}
                disabled={leads.length === 0}
                currentUser={currentUser}
                title={`Export ${leads.length} filtered Lead Tracker records to Excel-compatible CSV`}
              />

              <button
                type="button"
                onClick={() => loadTrackerData(true)}
                disabled={isRefreshing}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium text-slate-700 bg-white hover:bg-slate-50 border border-slate-200 rounded-lg shadow-2xs transition-colors cursor-pointer whitespace-nowrap"
                title="Refresh lead tracker data"
              >
                <RefreshCw className={`w-3.5 h-3.5 text-slate-600 ${isRefreshing ? 'animate-spin' : ''}`} aria-hidden="true" />
                <span className="hidden sm:inline">Refresh</span>
              </button>

              <button
                type="button"
                onClick={handleOpenAddLead}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-2xs transition-colors cursor-pointer whitespace-nowrap"
              >
                <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Add Lead</span>
              </button>
            </div>
          </div>

          {/* Row 2: Scope Navigation Tabs & View Mode Switcher */}
          <div className="px-4 py-2 bg-slate-50/70 flex flex-wrap items-center justify-between gap-2.5">
            {/* Dedicated Scope Sub-Tabs: All Leads | Direct Entries | Added by Me */}
            <div
              role="tablist"
              aria-label="Lead Record Scope"
              className="inline-flex flex-nowrap p-0.5 bg-slate-200/70 border border-slate-200 rounded-lg text-xs font-medium overflow-x-auto max-w-full"
            >
              <button
                type="button"
                role="tab"
                data-testid="scope-tab-all"
                aria-selected={leadScope === 'all'}
                onClick={() => setLeadScope('all')}
                className={`px-2.5 py-1 rounded-md transition-all flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                  leadScope === 'all'
                    ? 'bg-white text-slate-900 font-semibold shadow-2xs'
                    : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <span>All Leads</span>
                <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-slate-200/90 text-slate-800 font-semibold tabular-nums">
                  {rawLeads.length}
                </span>
              </button>
              <button
                type="button"
                role="tab"
                data-testid="scope-tab-direct"
                aria-selected={leadScope === 'direct'}
                onClick={() => setLeadScope('direct')}
                className={`px-2.5 py-1 rounded-md transition-all flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                  leadScope === 'direct'
                    ? 'bg-white text-blue-800 font-semibold shadow-2xs'
                    : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <span>Direct Entries</span>
                <span
                  className={`text-[10px] px-1.5 py-0.2 rounded-full font-semibold tabular-nums ${
                    leadScope === 'direct' ? 'bg-blue-100 text-blue-800' : 'bg-slate-200/90 text-slate-800'
                  }`}
                >
                  {directEntriesCount}
                </span>
              </button>
              {currentUser && (
                <button
                  type="button"
                  role="tab"
                  data-testid="scope-tab-mine"
                  aria-selected={leadScope === 'mine'}
                  onClick={() => setLeadScope('mine')}
                  className={`px-2.5 py-1 rounded-md transition-all flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                    leadScope === 'mine'
                      ? 'bg-white text-emerald-800 font-semibold shadow-2xs'
                      : 'text-slate-700 hover:text-slate-900'
                  }`}
                >
                  <span>Added by Me</span>
                  <span
                    className={`text-[10px] px-1.5 py-0.2 rounded-full font-semibold tabular-nums ${
                      leadScope === 'mine' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200/90 text-slate-800'
                    }`}
                  >
                    {myAddedCount}
                  </span>
                </button>
              )}
            </div>

            {/* Segmented View Mode Switcher */}
            <div
              role="tablist"
              aria-label="Tracker View Mode"
              className="inline-flex flex-nowrap p-0.5 bg-slate-200/70 border border-slate-200 rounded-lg text-xs font-medium overflow-x-auto max-w-full"
            >
              <button
                type="button"
                role="tab"
                data-testid="view-toggle-table"
                aria-selected={viewMode === 'table'}
                onClick={() => setViewMode('table')}
                className={`relative px-3 py-1 rounded-md transition-all flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                  viewMode === 'table'
                    ? 'bg-white text-slate-900 font-semibold shadow-2xs border-b-2 border-b-slate-900'
                    : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <LayoutList className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Table View</span>
              </button>
              <button
                type="button"
                role="tab"
                data-testid="view-toggle-kanban"
                aria-selected={viewMode === 'kanban'}
                onClick={() => setViewMode('kanban')}
                className={`relative px-3 py-1 rounded-md transition-all flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                  viewMode === 'kanban'
                    ? 'bg-white text-slate-900 font-semibold shadow-2xs border-b-2 border-b-slate-900'
                    : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <Columns3 className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Pipeline Board</span>
              </button>
              <button
                type="button"
                role="tab"
                data-testid="view-toggle-pipeline"
                aria-selected={viewMode === 'pipeline'}
                onClick={() => setViewMode('pipeline')}
                className={`relative px-3 py-1 rounded-md transition-all flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                  viewMode === 'pipeline'
                    ? 'bg-white text-slate-900 font-semibold shadow-2xs border-b-2 border-b-slate-900'
                    : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <TableProperties className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Pipeline Status</span>
              </button>
            </div>
          </div>
        </header>

        {/* Error Banner */}
        {trackerError && (
          <div
            role="alert"
            className="mx-3 sm:mx-4 mt-3 px-3.5 py-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center justify-between gap-2 shrink-0"
          >
            <div className="flex items-center gap-2 min-w-0">
              <AlertTriangle className="w-3.5 h-3.5 text-rose-600 shrink-0" />
              <span className="truncate">{trackerError}</span>
            </div>
            <button
              type="button"
              onClick={() => setTrackerError(null)}
              className="text-rose-600 hover:text-rose-800 font-semibold text-[11px] shrink-0 cursor-pointer"
              aria-label="Dismiss tracker error"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* 3. Main Data Content Area (Scrollable flex container) */}
        <div className="flex-1 min-h-0 overflow-hidden flex flex-col p-3 sm:p-4">
          {viewMode === 'table' ? (
            <LeadTrackerTable
              leads={leads}
              isLoading={isLoading}
              onSelectLead={handleSelectLead}
              onStatusChange={handleInlineStatusChange}
              sortBy={sortBy}
              sortOrder={sortOrder}
              onSortChange={handleSortChange}
              todayStr={todayStr}
              emptyStateAction={
                <button
                  type="button"
                  onClick={handleResetFilters}
                  className="text-xs px-3 py-1.5 bg-blue-50 text-blue-700 font-semibold rounded-lg hover:bg-blue-100 transition-colors cursor-pointer"
                >
                  Reset Filters
                </button>
              }
            />
          ) : viewMode === 'pipeline' ? (
            <LeadTrackerPipelineTable
              leads={leads}
              isLoading={isLoading}
              onSelectLead={handleSelectLead}
              emptyStateAction={
                <button
                  type="button"
                  onClick={handleResetFilters}
                  className="text-xs px-3 py-1.5 bg-blue-50 text-blue-700 font-semibold rounded-lg hover:bg-blue-100 transition-colors cursor-pointer"
                >
                  Reset Filters
                </button>
              }
            />
          ) : (
            <LeadTrackerKanban
              leads={leads}
              isLoading={isLoading}
              onSelectLead={handleSelectLead}
              onStatusChange={handleInlineStatusChange}
              todayStr={todayStr}
              emptyStateAction={
                <button
                  type="button"
                  onClick={handleResetFilters}
                  className="text-xs px-3 py-1.5 bg-blue-50 text-blue-700 font-semibold rounded-lg hover:bg-blue-100 transition-colors cursor-pointer"
                >
                  Reset Filters
                </button>
              }
            />
          )}
        </div>
      </div>

      {/* 4. Slide-Over Detail / Touchpoint Drawer */}
      <LeadTrackerDrawer
        isOpen={isDrawerOpen}
        lead={selectedLead}
        mode={drawerMode}
        onClose={handleCloseDrawer}
        onLeadUpdated={handleLeadSaved}
        onLeadCreated={handleLeadCreated}
        onLeadDeleted={handleLeadDeleted}
        currentUser={
          currentUser
            ? { name: currentUser.name || currentUser.email, email: currentUser.email }
            : undefined
        }
      />
      {/* 5. Streamlined Salesperson Quick Add Lead Modal */}
      <QuickAddLeadModal
        isOpen={isQuickAddOpen}
        onClose={() => setIsQuickAddOpen(false)}
        onCreated={handleLeadCreated}
        currentUser={currentUser}
      />
    </div>
  );
};
