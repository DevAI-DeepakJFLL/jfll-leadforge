export interface UserSession {
  email: string;
  name: string;
  role: string;
  avatar?: string;
  token: string;
  expiresAt?: string;
  isOffline?: boolean;
  requires_password_setup?: boolean;
  permissions?: string[];
}

export interface AuthorizedUser {
  email: string;
  name: string;
  role: string;
  avatar?: string;
  defaultPassword?: string;
}

export const DEFAULT_DEMO_PASSWORD = 'Jet@123';

function resolveAuthorizedUsers(): AuthorizedUser[] {
  // 1. Resolve from secure build-time/local .env variables
  const envUsersRaw = (typeof import.meta !== 'undefined' && import.meta.env?.VITE_AUTHORIZED_USERS) as string | undefined;
  if (envUsersRaw) {
    try {
      const parsed = JSON.parse(envUsersRaw);
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed.map((u: AuthorizedUser) => ({
          ...u,
          defaultPassword: u.defaultPassword || DEFAULT_DEMO_PASSWORD,
        }));
      }
    } catch {
      // fallback
    }
  }

  const envEmailsRaw = (typeof import.meta !== 'undefined' && import.meta.env?.VITE_ALLOWED_EMAILS) as string | undefined;
  if (envEmailsRaw) {
    return envEmailsRaw.split(',').map((item) => {
      const email = item.trim().toLowerCase();
      const derivedName = email.split('@')[0].replace(/[._]/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
      return {
        email,
        name: derivedName || 'Internal Team Member',
        role: 'Internal Team',
        defaultPassword: DEFAULT_DEMO_PASSWORD,
      };
    });
  }

  // 2. Default enterprise roles for offline fallback (development and test environments only)
  // shortcut: do not bundle hardcoded executive directory into production client bundles
  if (typeof import.meta !== 'undefined' && import.meta.env?.PROD && !envEmailsRaw && !envUsersRaw) {
    return [];
  }

  return [
    {
      email: 'deepak@jfll.com',
      name: 'Deepak Naidu',
      role: 'Tech Lead',
      defaultPassword: DEFAULT_DEMO_PASSWORD,
    },
    {
      email: 'tyra.theknath@jfll.com',
      name: 'Tyra Theknath',
      role: 'Leadership',
      defaultPassword: DEFAULT_DEMO_PASSWORD,
    },
    {
      email: 'akash.dhara@jfll.com',
      name: 'Akash Dhara',
      role: 'Operations',
      defaultPassword: DEFAULT_DEMO_PASSWORD,
    },
    {
      email: 'snehal.birje@jfll.com',
      name: 'Snehal Birje',
      role: 'Commercial',
      defaultPassword: DEFAULT_DEMO_PASSWORD,
    },
    {
      email: 'admin@jfll.com',
      name: 'Administrator',
      role: 'Leadership',
      defaultPassword: DEFAULT_DEMO_PASSWORD,
    },
    {
      email: 'team@jfll.com',
      name: 'Operations Team',
      role: 'Operations',
      defaultPassword: DEFAULT_DEMO_PASSWORD,
    },
  ];
}

export const AUTHORIZED_USERS: AuthorizedUser[] = resolveAuthorizedUsers();

export const LEAD_TRACKER_ALLOWED_EMAILS = [
  'deepak@jfll.com',
  'tyra.theknath@jfll.com',
  'tyra@jfll.com',
];

export const LEAD_TRACKER_ALLOWED_ROLES = [
  'root admin',
  'admin',
  'leadership',
  'tech lead',
  'commercial lead',
  'commercial',
  'sales executive',
  'sales representative',
  'sales rep',
  'sales',
  'sales coordinator',
  'coordinator',
  'operations',
];

export const LEAD_TRACKER_COORDINATOR_ROLES = [
  'root admin',
  'admin',
  'leadership',
  'tech lead',
  'sales coordinator',
  'coordinator',
];

const ALLOWED_EMAILS_SET = new Set(LEAD_TRACKER_ALLOWED_EMAILS.map((e) => e.toLowerCase()));
const ALLOWED_ROLES_SET = new Set(LEAD_TRACKER_ALLOWED_ROLES.map((r) => r.toLowerCase()));
const COORDINATOR_ROLES_SET = new Set(LEAD_TRACKER_COORDINATOR_ROLES.map((r) => r.toLowerCase()));

export function canAccessLeadTracker(
  user?: UserSession | { email?: string; role?: string; permissions?: string[] } | null
): boolean {
  if (!user || !user.email) return false;
  const email = user.email.trim().toLowerCase();
  const role = (user.role || '').trim().toLowerCase();
  if (role === 'viewer') return false;

  return (
    ALLOWED_EMAILS_SET.has(email) ||
    ALLOWED_ROLES_SET.has(role) ||
    Boolean(user.permissions?.includes('log_approach'))
  );
}

export function canAssignTrackerLeadToOthers(
  user?: UserSession | { email?: string; role?: string } | null
): boolean {
  if (!user || !user.email) return false;
  const email = user.email.trim().toLowerCase();
  const role = (user.role || '').trim().toLowerCase();
  return ALLOWED_EMAILS_SET.has(email) || COORDINATOR_ROLES_SET.has(role);
}

export const ADMIN_PORTAL_ROLES = new Set(['root admin', 'admin', 'leadership', 'tech lead']);

export function canAccessAdminPortal(
  user?: UserSession | { email?: string; role?: string; permissions?: string[] } | null
): boolean {
  if (!user || !user.email) return false;
  const email = user.email.trim().toLowerCase();
  const role = (user.role || '').trim().toLowerCase();
  return (
    ALLOWED_EMAILS_SET.has(email) ||
    ADMIN_PORTAL_ROLES.has(role) ||
    Boolean(user.permissions?.includes('admin_portal'))
  );
}

export function canAccessJfllCustomers(
  user?: UserSession | { email?: string; role?: string; permissions?: string[] } | null
): boolean {
  return canAccessAdminPortal(user);
}

export function isViewerUser(
  user?: UserSession | { role?: string } | null
): boolean {
  return (user?.role || '').trim().toLowerCase() === 'viewer';
}


