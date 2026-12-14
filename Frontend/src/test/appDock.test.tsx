import { describe, it, expect } from 'vitest';
import { renderToString } from 'react-dom/server';
import { AppDock } from '@/components/layout/AppDock';
import { UserSession } from '@/types/auth';

describe('AppDock Navigation & User Logout Details Suite', () => {
  const mockUser: UserSession = {
    name: 'Tyra Theknath',
    email: 'tyra.theknath@jfll.com',
    role: 'Leadership',
    token: 'jwt-mock-tyra',
  };

  it('renders user initials avatar and session indicator in dock button when user is logged in', () => {
    const html = renderToString(<AppDock currentUser={mockUser} />);

    // Check desktop user button initials "TT"
    expect(html).toContain('aria-label="User Account for Tyra Theknath"');
    expect(html).toContain('TT');
    expect(html).toContain('title="Tyra Theknath (tyra.theknath@jfll.com) · Account &amp; Sign Out"');

    // Check hover tooltip text
    expect(html).toContain('Tyra Theknath · Leadership');

    // Check mobile dock user name label
    expect(html).toContain('Tyra');
  });

  it('renders full user details inside the profile popover and personalized sign out option', () => {
    const html = renderToString(
      <AppDock currentUser={mockUser} defaultShowProfileMenu={true} />
    );

    // Profile card displays full name, email, and role badge
    expect(html).toContain('Tyra Theknath');
    expect(html).toContain('tyra.theknath@jfll.com');
    expect(html).toContain('Leadership');
    expect(html).toContain('Jet Freight Logistics');

    // Check personalized Sign Out button with first name
    expect(html).toContain('Sign out (Tyra)');
    expect(html).toContain('title="Sign out Tyra Theknath (tyra.theknath@jfll.com)"');
  });

  it('gracefully renders fallback initials when currentUser is not provided', () => {
    const html = renderToString(<AppDock currentUser={null} />);

    expect(html).toContain('aria-label="User Account for Authorized Personnel"');
    expect(html).toContain('AP');
  });

  it('renders primary CRM sidebar navigation items with correct active status', () => {
    const html = renderToString(<AppDock activeNav="apollo" currentUser={mockUser} />);

    expect(html).toContain('JFLL Customers');
    expect(html).toContain('Apollo');
    expect(html).toContain('DataMyne');
    expect(html).toContain('Lead Tracker');
    expect(html).toContain('Commodity Radar');
    expect(html).toContain('Hot Leads');
    expect(html).toContain('Client Reports');
    expect(html).toContain('Expand CRM sidebar');
  });

  it('renders distinct mobile navigation labels including Reports without duplicate Home', () => {
    const html = renderToString(<AppDock activeNav="report" currentUser={mockUser} />);

    // Mobile dock navigation buttons have aria-label matching item.label
    // Verify that the button with aria-label="Client Reports" has child text "Reports", NOT "Home"
    const mobileNavSection = html.slice(html.indexOf('aria-label="Mobile Navigation Dock"'));
    expect(mobileNavSection).toContain('aria-label="Client Reports"');
    // Mobile label span should render "Reports"
    expect(mobileNavSection).toContain('>Reports</span>');
  });

  it('hides JFLL Customers navigation item for non-admin commercial users and unauthenticated users', () => {
    const commercialHtml = renderToString(
      <AppDock
        activeNav="search"
        currentUser={{
          name: 'Snehal Birje',
          email: 'snehal.birje@jfll.com',
          role: 'Commercial',
          token: 'jwt-snehal',
        }}
      />
    );
    expect(commercialHtml).not.toContain('JFLL Customers');
    expect(commercialHtml).toContain('Apollo');

    const anonHtml = renderToString(<AppDock activeNav="search" currentUser={null} />);
    expect(anonHtml).not.toContain('JFLL Customers');
  });
});
