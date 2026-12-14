import {
  DEV_AUTHORIZED_USERS,
  DEV_DEMO_PASSWORD,
  DEV_TRACKER_ALLOWED_EMAILS,
} from '@/mocks/authFixtures';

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

export const DEFAULT_DEMO_PASSWORD = import.meta.env.PROD ? '' : DEV_DEMO_PASSWORD;

function resolveAuthorizedUsers(): AuthorizedUser[] {
  if (import.meta.env.PROD) {
    return [];
  }

  // 1. Resolve from build-time/local .env variables in dev/test only
  const envUsersRaw = import.meta.env.VITE_AUTHORIZED_USERS as string | undefined;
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

  const envEmailsRaw = import.meta.env.VITE_ALLOWED_EMAILS as string | undefined;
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

  // 2. Default enterprise roles for offline dev/test fallback only
  return DEV_AUTHORIZED_USERS;
}

export const AUTHORIZED_USERS: AuthorizedUser[] = import.meta.env.PROD
  ? []
  : resolveAuthorizedUsers();

export const LEAD_TRACKER_ALLOWED_EMAILS: string[] = import.meta.env.PROD
  ? []
  : DEV_TRACKER_ALLOWED_EMAILS;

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

const ALLOWED_EMAILS_SET = new Set(
  import.meta.env.PROD ? [] : LEAD_TRACKER_ALLOWED_EMAILS.map((e) => e.toLowerCase())
);
const COORDINATOR_ROLES_SET = new Set(LEAD_TRACKER_COORDINATOR_ROLES.map((r) => r.toLowerCase()));
const COORDINATOR_ONLY_ROLES_SET = new Set(['sales coordinator', 'coordinator']);

const ALL_PERMISSIONS = [
  'view_leads',
  'log_approach',
  'generate_report',
  'export_docx',
  'export_csv',
  'enrich_web',
  'admin_portal',
  'manage_users',
] as const;

const SALES_PERMISSIONS = new Set<string>([
  'view_leads',
  'log_approach',
  'generate_report',
  'export_docx',
  'export_csv',
  'enrich_web',
]);

const LEADERSHIP_PERMISSIONS = new Set<string>([
  'view_leads',
  'log_approach',
  'generate_report',
  'export_docx',
  'export_csv',
  'enrich_web',
  'admin_portal',
]);

const OPERATIONS_PERMISSIONS = new Set<string>([
  'view_leads',
  'log_approach',
  'generate_report',
  'export_docx',
]);

const VIEWER_PERMISSIONS = new Set<string>(['view_leads']);

export const CANONICAL_ROLE_PERMISSIONS: Record<string, ReadonlySet<string>> = {
  'root admin': new Set(ALL_PERMISSIONS),
  'tech lead': new Set(ALL_PERMISSIONS),
  admin: new Set(ALL_PERMISSIONS),
  leadership: LEADERSHIP_PERMISSIONS,
  commercial: SALES_PERMISSIONS,
  'commercial lead': SALES_PERMISSIONS,
  'sales executive': SALES_PERMISSIONS,
  'sales representative': SALES_PERMISSIONS,
  'sales rep': SALES_PERMISSIONS,
  sales: SALES_PERMISSIONS,
  'sales coordinator': SALES_PERMISSIONS,
  coordinator: SALES_PERMISSIONS,
  operations: OPERATIONS_PERMISSIONS,
  viewer: VIEWER_PERMISSIONS,
};

export type RbacUserLike =
  | UserSession
  | { email?: string; role?: string; permissions?: string[] }
  | null
  | undefined;

export function isViewerUser(
  user?: UserSession | { role?: string } | null
): boolean {
  return (user?.role || '').trim().toLowerCase() === 'viewer';
}

export function hasUserPermission(session: RbacUserLike, perm: string): boolean {
  if (!session) {
    return false;
  }

  const normalizedPerm = perm.trim().toLowerCase();
  if (!normalizedPerm) {
    return false;
  }

  if (isViewerUser(session)) {
    if (normalizedPerm !== 'view_leads') {
      return false;
    }
    if (Array.isArray(session.permissions)) {
      return session.permissions.some((p) => p.trim().toLowerCase() === 'view_leads');
    }
    return true;
  }

  if (Array.isArray(session.permissions)) {
    return session.permissions.some((p) => p.trim().toLowerCase() === normalizedPerm);
  }

  const role = (session.role || '').trim().toLowerCase();
  if (!role) {
    return false;
  }

  return Boolean(CANONICAL_ROLE_PERMISSIONS[role]?.has(normalizedPerm));
}

export function canAccessLeadTracker(user?: RbacUserLike): boolean {
  if (!user || !user.email) return false;
  if (isViewerUser(user)) return false;

  if (Array.isArray(user.permissions)) {
    return hasUserPermission(user, 'log_approach');
  }

  const email = user.email.trim().toLowerCase();
  return (
    hasUserPermission(user, 'log_approach') ||
    (!import.meta.env.PROD && ALLOWED_EMAILS_SET.has(email))
  );
}

export function canAssignTrackerLeadToOthers(user?: RbacUserLike): boolean {
  if (!user || !user.email) return false;
  if (isViewerUser(user)) return false;

  const role = (user.role || '').trim().toLowerCase();
  if (Array.isArray(user.permissions)) {
    return (
      hasUserPermission(user, 'admin_portal') ||
      (COORDINATOR_ONLY_ROLES_SET.has(role) && hasUserPermission(user, 'log_approach'))
    );
  }

  const email = user.email.trim().toLowerCase();
  return (
    hasUserPermission(user, 'admin_portal') ||
    COORDINATOR_ROLES_SET.has(role) ||
    (!import.meta.env.PROD && ALLOWED_EMAILS_SET.has(email))
  );
}

export const ADMIN_PORTAL_ROLES = new Set(['root admin', 'admin', 'leadership', 'tech lead']);

export function canAccessAdminPortal(user?: RbacUserLike): boolean {
  if (!user || !user.email) return false;
  if (isViewerUser(user)) return false;
  return hasUserPermission(user, 'admin_portal');
}

export function canAccessJfllCustomers(user?: RbacUserLike): boolean {
  return canAccessAdminPortal(user);
}

/**
 * Resolves whether CSV export actions are permitted for the current user/props.
 * Preserves standalone component test defaults when neither user nor explicit flag is passed.
 */
export function resolveCanExportCsv(
  user?: RbacUserLike,
  canExportCsv?: boolean,
  isViewer?: boolean
): boolean {
  if (isViewer || isViewerUser(user)) {
    return false;
  }
  if (canExportCsv !== undefined) {
    return canExportCsv;
  }
  if (user !== undefined && user !== null) {
    return hasUserPermission(user, 'export_csv');
  }
  return true;
}


