import { describe, it, expect } from 'vitest';
import { renderToString } from 'react-dom/server';
import { JfllCustomerActionBar } from '@/components/jfll/JfllCustomerActionBar';
import { DatamyneActionBar } from '@/components/datamyne/DatamyneActionBar';
import { TableActionBar } from '@/components/leads/TableActionBar';

describe('Table Action Bars with Inline Search Bar', () => {
  it('renders JfllCustomerActionBar with search bar placed next to Select option', () => {
    const html = renderToString(
      <JfllCustomerActionBar
        selectedCount={0}
        totalOnPage={25}
        totalCount={2010}
        isAllOnPageSelected={false}
        isIndeterminate={false}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        searchQuery="RAO CLEARING"
        onSearchChange={() => {}}
        searchPlaceholder="Search customers by company, contact, phone, email..."
      />
    );

    // Verify Select option is present
    expect(html).toContain('Select');
    expect(html).toContain('Toggle select all on page');

    // Verify Search input is present in the same action bar
    expect(html).toContain('Search customers by company, contact, phone, email...');
    expect(html).toContain('value="RAO CLEARING"');
    expect(html).toContain('Clear search');
    expect(html).toContain('Export CSV');
  });

  it('renders JfllCustomerActionBar with Summary Report button enabled when onDownloadSummaryReport is provided', () => {
    const html = renderToString(
      <JfllCustomerActionBar
        selectedCount={4}
        totalOnPage={25}
        totalCount={2857}
        isAllOnPageSelected={false}
        isIndeterminate={true}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
      />
    );

    expect(html).toContain('Summary Report (4)');
    expect(html).toContain('border-apollo/30');
  });

  it('renders DatamyneActionBar with search bar placed next to Select option', () => {
    const html = renderToString(
      <DatamyneActionBar
        selectedCount={3}
        totalOnPage={25}
        totalCount={37269}
        isAllOnPageSelected={false}
        isIndeterminate={true}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        searchQuery="Pharma"
        onSearchChange={() => {}}
        searchPlaceholder="Search DataMyne by company, description, country..."
      />
    );

    // Verify Select counter and clear selection
    expect(html).toContain('Selected');
    expect(html).toContain('3');
    expect(html).toContain('Clear selection');

    // Verify Search bar
    expect(html).toContain('Search DataMyne by company, description, country...');
    expect(html).toContain('value="Pharma"');
    expect(html).toContain('Export CSV');

    // Verify Summary Report button is enabled with selected count badge
    expect(html).toContain('Summary Report (3)');
    expect(html).toContain('border-apollo/30');
  });

  it('renders DatamyneActionBar with smart enabled Summary Report button when selectedCount is 0 for current page export', () => {
    const html = renderToString(
      <DatamyneActionBar
        selectedCount={0}
        totalOnPage={25}
        totalCount={37269}
        isAllOnPageSelected={false}
        isIndeterminate={false}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        searchQuery=""
        onSearchChange={() => {}}
      />
    );

    // Verify Summary Report button is enabled with smart current-page export affordance
    expect(html).toContain('Summary Report');
    expect(html).toContain('border-slate-300');
    expect(html).toContain('Download senior management executive summary report for current page');
  });

  it('renders DatamyneActionBar with active spinner when isExportingSummary is true', () => {
    const html = renderToString(
      <DatamyneActionBar
        selectedCount={2}
        totalOnPage={25}
        totalCount={37269}
        isAllOnPageSelected={false}
        isIndeterminate={true}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        isExportingSummary={true}
        searchQuery=""
        onSearchChange={() => {}}
      />
    );

    expect(html).toContain('animate-spin');
    expect(html).toContain('disabled=""');
  });

  it('renders TableActionBar with search bar placed next to Select option', () => {
    const html = renderToString(
      <TableActionBar
        selectedCount={0}
        totalOnPage={25}
        totalCount={2500000}
        isAllOnPageSelected={false}
        isIndeterminate={false}
        onToggleSelectAllPage={() => {}}
        onSelectAllPage={() => {}}
        onSelectAllTotal={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        searchQuery=""
        onSearchChange={() => {}}
        searchPlaceholder="Search leads by name, title, location..."
      />
    );

    // Verify Select dropdown
    expect(html).toContain('Select');
    expect(html).toContain('Select all visible leads');

    // Verify Search bar and keyboard shortcut indicator
    expect(html).toContain('Search leads by name, title, location...');
    expect(html).toContain('⌘K');

    // Verify action buttons
    expect(html).not.toContain('Save Leads');
    expect(html).not.toContain('Add to List');
    expect(html).toContain('Export All');
  });

  it('disables export and shows viewing mode badge in DatamyneActionBar for Viewer users', () => {
    const viewerUser = { email: 'viewer@jfll.com', name: 'Viewer User', role: 'Viewer', token: 'tok' };
    const html = renderToString(
      <DatamyneActionBar
        selectedCount={5}
        totalOnPage={25}
        totalCount={100}
        isAllOnPageSelected={false}
        isIndeterminate={true}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        currentUser={viewerUser}
      />
    );

    expect(html).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(html).toContain('opacity-60');
  });

  it('disables export and shows viewing mode badge in JfllCustomerActionBar for Viewer users', () => {
    const viewerUser = { email: 'viewer@jfll.com', name: 'Viewer User', role: 'Viewer', token: 'tok' };
    const html = renderToString(
      <JfllCustomerActionBar
        selectedCount={2}
        totalOnPage={25}
        totalCount={50}
        isAllOnPageSelected={false}
        isIndeterminate={true}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        currentUser={viewerUser}
      />
    );

    expect(html).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(html).toContain('opacity-60');
  });

  it('disables export case-insensitively for viewer roles across TableActionBar, DatamyneActionBar, and JfllCustomerActionBar', () => {
    const lowercaseViewer = { email: 'viewer@jfll.com', name: 'Viewer', role: ' viewer ', token: 'tok' };

    const tableHtml = renderToString(
      <TableActionBar
        selectedCount={1}
        totalOnPage={10}
        isAllOnPageSelected={false}
        isIndeterminate={false}
        onExport={() => {}}
        currentUser={lowercaseViewer}
      />
    );
    expect(tableHtml).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(tableHtml).toContain('opacity-60');
    expect(tableHtml).toContain('disabled=""');

    const datamyneHtml = renderToString(
      <DatamyneActionBar
        selectedCount={1}
        totalOnPage={10}
        isAllOnPageSelected={false}
        isIndeterminate={false}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        currentUser={lowercaseViewer}
      />
    );
    expect(datamyneHtml).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(datamyneHtml).toContain('opacity-60');

    const jfllHtml = renderToString(
      <JfllCustomerActionBar
        selectedCount={1}
        totalOnPage={10}
        isAllOnPageSelected={false}
        isIndeterminate={false}
        onToggleSelectAllPage={() => {}}
        onDeselectAll={() => {}}
        onExport={() => {}}
        onDownloadSummaryReport={() => {}}
        currentUser={lowercaseViewer}
      />
    );
    expect(jfllHtml).toContain('Viewing Mode · Contact Admin for Export Privileges');
    expect(jfllHtml).toContain('opacity-60');
  });
});
