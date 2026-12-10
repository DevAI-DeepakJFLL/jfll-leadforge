import type { AllowlistEntry } from '@/types/admin';
import type { AuthorizedUser } from '@/types/auth';

export const DEV_DEMO_PASSWORD = 'Jet@123';

export const DEV_AUTHORIZED_USERS: AuthorizedUser[] = [
  {
    email: 'deepak@jfll.com',
    name: 'Deepak Naidu',
    role: 'Tech Lead',
    defaultPassword: DEV_DEMO_PASSWORD,
  },
  {
    email: 'tyra.theknath@jfll.com',
    name: 'Tyra Theknath',
    role: 'Leadership',
    defaultPassword: DEV_DEMO_PASSWORD,
  },
  {
    email: 'akash.dhara@jfll.com',
    name: 'Akash Dhara',
    role: 'Operations',
    defaultPassword: DEV_DEMO_PASSWORD,
  },
  {
    email: 'snehal.birje@jfll.com',
    name: 'Snehal Birje',
    role: 'Commercial',
    defaultPassword: DEV_DEMO_PASSWORD,
  },
  {
    email: 'admin@jfll.com',
    name: 'Administrator',
    role: 'Leadership',
    defaultPassword: DEV_DEMO_PASSWORD,
  },
  {
    email: 'team@jfll.com',
    name: 'Operations Team',
    role: 'Operations',
    defaultPassword: DEV_DEMO_PASSWORD,
  },
];

export const DEV_INITIAL_ALLOWLIST: AllowlistEntry[] = [
  {
    email: 'deepak@jfll.com',
    name: 'Deepak Naidu',
    role: 'Tech Lead',
    status: 'active',
    added_at: '2026-10-20T00:00:00Z',
    added_by: 'system_bootstrap',
  },
  {
    email: 'tyra.theknath@jfll.com',
    name: 'Tyra Theknath',
    role: 'Leadership',
    status: 'active',
    added_at: '2026-10-20T00:00:00Z',
    added_by: 'system_bootstrap',
  },
  {
    email: 'akash.dhara@jfll.com',
    name: 'Akash Dhara',
    role: 'Operations',
    status: 'active',
    added_at: '2026-10-20T00:00:00Z',
    added_by: 'system_bootstrap',
  },
  {
    email: 'snehal.birje@jfll.com',
    name: 'Snehal Birje',
    role: 'Commercial',
    status: 'active',
    added_at: '2026-10-20T00:00:00Z',
    added_by: 'system_bootstrap',
  },
];

export const DEV_TRACKER_ALLOWED_EMAILS: string[] = [
  'deepak@jfll.com',
  'tyra.theknath@jfll.com',
  'tyra@jfll.com',
];

export const DEV_PROTECTED_ROOT_EMAILS: string[] = [
  'deepak@jfll.com',
  'tyra.theknath@jfll.com',
];
