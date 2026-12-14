import { describe, it, expect, vi } from 'vitest';
import { renderToString } from 'react-dom/server';
import { PeopleView } from '@/components/views/PeopleView';
import { TableActionBar } from '@/components/leads/TableActionBar';
import { DatamyneActionBar } from '@/components/datamyne/DatamyneActionBar';
import { JfllCustomerActionBar } from '@/components/jfll/JfllCustomerActionBar';
import { ApolloActionBar } from '@/components/apollo/ApolloActionBar';
import {
  UserSession,
  canAccessAdminPortal,
  canAccessLeadTracker,
  canAssignTrackerLeadToOthers,
  hasUserPermission,
  isViewerUser,
} from '@/types/auth';
import { FilterParams, LeadsResponse } from '@/types/lead';

describe('Task 8 RBAC Parity & PeopleView Viewer Export Shielding', () => {
  const baseFilters: FilterParams = {
    jobTitles: [],
    departments: [],
    seniority: [],
    locations: [],
    industries: [],
    companySize: [],
    logisticsOnly: true,
    decisionMakersOnly: false,
    hasEmailOnly: false,
    hasLinkedinOnly: false,
    page: 1,
    limit: 25,
    sortOrder: 'asc',
    tab: 'all',
  };

  const sampleData: LeadsResponse = {
    items: [],
    totalEstimate: 0,
    totalFormatted: '0',
    page: 1,
    limit: 25,
    totalPages: 1,
    audienceCounts: { all: 0, new: 0 },
  };

  it('blocks Viewer (case-insensitive) from exporting CSVs in PeopleView', () => {
    const viewerSession: UserSession = {
      email: 'viewer@jfll.com',
      name: 'Read Only Viewer',
      role: 'viewer',
      token: 'jwt-viewer',
    };
    const onExportSpy = vi.fn();

    const html = renderToString(
      <PeopleView
        filters={baseFilters}
        data={sampleData}
        isLoading={false}
        isError={false}
        refetch={() => {}}
        items={[]}
        rowSelection={{}}
        onRowSelectionChange={() => {}}
        selectedCount={2}
        isAllOnPageSelected={false}
        isSomeOnPageSelected={false}
        onToggleSelectAllPage={() => {}}
        onSelectAllPage={() => {}}
        onSelectAllTotal={() => {}}
        onDeselectAll={() => {}}
        onExport={onExportSpy}
        isExporting={false}
        onSearchChange={() => {}}
        onToggleArrayFilter={() => {}}
        onToggleStatusFilter={() => {}}
        onClearCategory={() => {}}
        onRemoveFilter={() => {}}
        onClearAllFilters={() => {}}
        onTabChange={() => {}}
        onPageChange={() => {}}
        onLeadClick={() => {}}
        onViewEmail={() => {}}
        isMobileOpen={false}
        onCloseMobile={() => {}}
        currentUser={viewerSession}
        isViewer={isViewerUser(viewerSession)}
      />
    );

    expect(html).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(html).toContain('disabled=""');
    expect(html).toContain('opacity-60');

    const currentUserOnlyHtml = renderToString(
      <PeopleView
        filters={baseFilters}
        data={sampleData}
        isLoading={false}
        isError={false}
        refetch={() => {}}
        items={[]}
        rowSelection={{}}
        onRowSelectionChange={() => {}}
        selectedCount={1}
        isAllOnPageSelected={false}
        isSomeOnPageSelected={false}
        onToggleSelectAllPage={() => {}}
        onSelectAllPage={() => {}}
        onSelectAllTotal={() => {}}
        onDeselectAll={() => {}}
        onExport={onExportSpy}
        isExporting={false}
        onSearchChange={() => {}}
        onToggleArrayFilter={() => {}}
        onToggleStatusFilter={() => {}}
        onClearCategory={() => {}}
        onRemoveFilter={() => {}}
        onClearAllFilters={() => {}}
        onTabChange={() => {}}
        onPageChange={() => {}}
        onLeadClick={() => {}}
        onViewEmail={() => {}}
        isMobileOpen={false}
        onCloseMobile={() => {}}
        currentUser={{ ...viewerSession, role: ' Viewer ' }}
      />
    );
    expect(currentUserOnlyHtml).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(currentUserOnlyHtml).toContain('disabled=""');
    expect(currentUserOnlyHtml).toContain('opacity-60');
  });

  it('honors explicit session.permissions overrides in canAssignTrackerLeadToOthers', () => {
    expect(
      canAssignTrackerLeadToOthers({
        email: 'leader@jfll.com',
        role: 'Leadership',
        permissions: ['view_leads', 'log_approach'],
      })
    ).toBe(false);

    expect(
      canAssignTrackerLeadToOthers({
        email: 'coord@jfll.com',
        role: 'Sales Coordinator',
        permissions: ['view_leads'],
      })
    ).toBe(false);

    expect(
      canAssignTrackerLeadToOthers({
        email: 'coord@jfll.com',
        role: 'Sales Coordinator',
        permissions: ['view_leads', 'log_approach'],
      })
    ).toBe(false);

    expect(
      canAssignTrackerLeadToOthers({
        email: 'tyra.theknath@jfll.com',
        role: 'Leadership',
      })
    ).toBe(true);

    expect(
      canAssignTrackerLeadToOthers({
        email: 'delegate@jfll.com',
        role: 'Commercial',
        permissions: ['view_leads', 'admin_portal'],
      })
    ).toBe(true);
  });

  it('aligns canAccessAdminPortal and canAccessLeadTracker with session.permissions and denies demoted Viewer', () => {
    expect(
      canAccessAdminPortal({
        email: 'deepak@jfll.com',
        role: 'Viewer',
      })
    ).toBe(false);

    expect(
      canAccessAdminPortal({
        email: 'tyra.theknath@jfll.com',
        role: 'Leadership',
        permissions: ['view_leads'],
      })
    ).toBe(false);

    expect(
      canAccessAdminPortal({
        email: 'delegate@jfll.com',
        role: 'Commercial',
        permissions: ['view_leads', 'admin_portal'],
      })
    ).toBe(true);

    expect(
      canAccessLeadTracker({
        email: 'tyra.theknath@jfll.com',
        role: 'Leadership',
        permissions: ['view_leads'],
      })
    ).toBe(false);

    expect(
      canAccessLeadTracker({
        email: 'custom@jfll.com',
        role: 'Auditor',
        permissions: ['view_leads', 'LOG_APPROACH'],
      })
    ).toBe(true);
  });

  it('disables CSV export in PeopleView and all ActionBars for Operations and users lacking export_csv permission', () => {
    const opsSession: UserSession = {
      email: 'ops@jfll.com',
      name: 'Ops User',
      role: 'Operations',
      token: 'jwt-ops',
    };
    const strippedSalesSession: UserSession = {
      email: 'sales@jfll.com',
      name: 'Stripped Sales',
      role: 'Sales Executive',
      permissions: ['view_leads'],
      token: 'jwt-stripped',
    };

    expect(hasUserPermission(opsSession, 'export_csv')).toBe(false);
    expect(hasUserPermission(strippedSalesSession, 'export_csv')).toBe(false);

    for (const user of [opsSession, strippedSalesSession]) {
      const peopleHtml = renderToString(
        <PeopleView
          filters={baseFilters}
          data={sampleData}
          isLoading={false}
          isError={false}
          refetch={() => {}}
          items={[]}
          rowSelection={{}}
          onRowSelectionChange={() => {}}
          selectedCount={2}
          isAllOnPageSelected={false}
          isSomeOnPageSelected={false}
          onToggleSelectAllPage={() => {}}
          onSelectAllPage={() => {}}
          onSelectAllTotal={() => {}}
          onDeselectAll={() => {}}
          onExport={vi.fn()}
          isExporting={false}
          onSearchChange={() => {}}
          onToggleArrayFilter={() => {}}
          onToggleStatusFilter={() => {}}
          onClearCategory={() => {}}
          onRemoveFilter={() => {}}
          onClearAllFilters={() => {}}
          onTabChange={() => {}}
          onPageChange={() => {}}
          onLeadClick={() => {}}
          onViewEmail={() => {}}
          isMobileOpen={false}
          onCloseMobile={() => {}}
          currentUser={user}
          isViewer={isViewerUser(user)}
        />
      );
      expect(peopleHtml).toContain('disabled=""');
      expect(peopleHtml).toContain('cursor-not-allowed');
      expect(peopleHtml).not.toContain('Viewing Mode · Contact Admin for Export Privileges');

      const tableBarHtml = renderToString(
        <TableActionBar
          selectedCount={1}
          totalOnPage={25}
          isAllOnPageSelected={false}
          isIndeterminate={false}
          onToggleSelectAllPage={() => {}}
          onExport={vi.fn()}
          currentUser={user}
        />
      );
      expect(tableBarHtml).toContain('disabled=""');
      expect(tableBarHtml).toContain('cursor-not-allowed');

      const datamyneBarHtml = renderToString(
        <DatamyneActionBar
          selectedCount={1}
          isAllOnPageSelected={false}
          isIndeterminate={false}
          onToggleSelectAllPage={() => {}}
          onDeselectAll={() => {}}
          onExport={vi.fn()}
          onDownloadSummaryReport={vi.fn()}
          currentUser={user}
        />
      );
      expect(datamyneBarHtml).toContain('disabled=""');
      expect(datamyneBarHtml).toContain('cursor-not-allowed');
      expect(datamyneBarHtml).not.toContain('Viewing Mode · Contact Admin for Export Privileges');

      const jfllBarHtml = renderToString(
        <JfllCustomerActionBar
          selectedCount={1}
          isAllOnPageSelected={false}
          isIndeterminate={false}
          onToggleSelectAllPage={() => {}}
          onDeselectAll={() => {}}
          onExport={vi.fn()}
          onDownloadSummaryReport={vi.fn()}
          currentUser={user}
        />
      );
      expect(jfllBarHtml).toContain('disabled=""');
      expect(jfllBarHtml).toContain('cursor-not-allowed');
      expect(jfllBarHtml).not.toContain('Viewing Mode · Contact Admin for Export Privileges');

      const apolloBarHtml = renderToString(
        <ApolloActionBar
          selectedCount={1}
          isAllOnPageSelected={false}
          isIndeterminate={false}
          onToggleSelectAllPage={() => {}}
          onDeselectAll={() => {}}
          onExport={vi.fn()}
          currentUser={user}
        />
      );
      expect(apolloBarHtml).toContain('disabled=""');
      expect(apolloBarHtml).toContain('cursor-not-allowed');
    }
  });
});
