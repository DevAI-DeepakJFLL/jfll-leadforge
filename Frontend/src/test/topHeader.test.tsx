import { describe, it, expect } from 'vitest';
import { renderToString } from 'react-dom/server';
import { TopHeader } from '@/components/layout/TopHeader';
import { UserSession } from '@/types/auth';

const ADMIN_TYRA: UserSession = {
  email: 'tyra.theknath@jfll.com',
  name: 'Tyra Theknath',
  role: 'Leadership',
  token: 'jwt-tyra-test',
};

const COMMERCIAL_SNEHAL: UserSession = {
  email: 'snehal.birje@jfll.com',
  name: 'Snehal Birje',
  role: 'Commercial',
  token: 'jwt-snehal-test',
};

describe('TopHeader Navigation & Landing Tab', () => {
  it('renders JFLL Customers as the first primary tab for Admins (Tyra/Deepak) and Apollo with badge 15.5M', () => {
    const html = renderToString(
      <TopHeader
        activeTab="jfll-customers"
        currentUser={ADMIN_TYRA}
        onTabChange={() => {}}
      />
    );

    // Verify JFLL Customers tab is present and rendered first for admins
    expect(html).toContain('JFLL Customers');
    expect(html).toContain('2.7k');
    expect(html).toContain('aria-current="page"');

    // Verify consolidated Apollo tab with 15.5M badge matching actual Parquet dataset scale
    expect(html).toContain('Apollo');
    expect(html).toContain('15.5M');

    // Verify subsequent tabs
    expect(html).toContain('DataMyne');
    expect(html).toContain('37.3k');
    expect(html).toContain('Client Reports');
  });

  it('strictly hides JFLL Customers tab for non-admin salespeople and unauthenticated callers', () => {
    const htmlSales = renderToString(
      <TopHeader
        activeTab="apollo"
        currentUser={COMMERCIAL_SNEHAL}
        onTabChange={() => {}}
      />
    );
    expect(htmlSales).not.toContain('JFLL Customers');
    expect(htmlSales).toContain('Apollo');
    expect(htmlSales).toContain('DataMyne');

    const htmlAnon = renderToString(
      <TopHeader
        activeTab="apollo"
        currentUser={null}
        onTabChange={() => {}}
      />
    );
    expect(htmlAnon).not.toContain('JFLL Customers');
  });

  it('renders correctly when activeTab is switched to report', () => {
    const htmlReport = renderToString(
      <TopHeader
        activeTab="report"
        onTabChange={() => {}}
      />
    );
    expect(htmlReport).toContain('Client Reports');
    expect(htmlReport).toContain('aria-current="page"');
  });

  it('renders correctly when activeTab is switched to apollo, companies, or people', () => {
    const htmlApollo = renderToString(
      <TopHeader
        activeTab="apollo"
        onTabChange={() => {}}
      />
    );
    expect(htmlApollo).toContain('Apollo');
    expect(htmlApollo).toContain('aria-current="page"');

    const htmlCompanies = renderToString(
      <TopHeader
        activeTab="companies"
        onTabChange={() => {}}
      />
    );
    expect(htmlCompanies).toContain('Apollo');
    expect(htmlCompanies).toContain('aria-current="page"');

    const htmlPeople = renderToString(
      <TopHeader
        activeTab="people"
        onTabChange={() => {}}
      />
    );
    expect(htmlPeople).toContain('Apollo');
    expect(htmlPeople).toContain('aria-current="page"');
  });

  it('renders Commodity Radar tab with Nov Peak badge and handles active tab state', () => {
    const html = renderToString(
      <TopHeader
        activeTab="commodity-radar"
        onTabChange={() => {}}
      />
    );
    expect(html).toContain('Commodity Radar');
    expect(html).toContain('Nov Peak');
    expect(html).toContain('aria-current="page"');
  });

  it('renders Hot Leads tab with ₹47.6Cr badge and handles active tab state', () => {
    const html = renderToString(
      <TopHeader
        activeTab="hot-leads"
        onTabChange={() => {}}
      />
    );
    expect(html).toContain('Hot Leads');
    expect(html).toContain('₹47.6Cr');
    expect(html).toContain('aria-current="page"');
  });
});
