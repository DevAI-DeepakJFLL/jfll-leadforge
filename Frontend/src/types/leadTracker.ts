/**
 * Phase 2 Lead Status Tracker TypeScript Types and Domain Enums.
 * Aligns with freight forwarding operational concepts: Transport Mode, Routing Control,
 * Rate Negotiation, and Follow-up Cadence.
 */

export type TrackerStatus =
  | 'Assigned'
  | 'Contacted'
  | 'Meeting Scheduled'
  | 'Quoted'
  | 'Report Sent'
  | 'Feedback Received'
  | 'Trial Shipment'
  | 'Won'
  | 'On Hold'
  | 'Closed / Lost';

export const ALL_TRACKER_STATUSES: TrackerStatus[] = [
  'Assigned',
  'Contacted',
  'Meeting Scheduled',
  'Quoted',
  'Report Sent',
  'Feedback Received',
  'Trial Shipment',
  'Won',
  'On Hold',
  'Closed / Lost',
];

export const CLOSED_TRACKER_STATUSES: readonly TrackerStatus[] = [
  'Won',
  'Closed / Lost',
];

export const ACTIVE_TRACKER_STATUSES: readonly TrackerStatus[] = [
  'Assigned',
  'Contacted',
  'Meeting Scheduled',
  'Quoted',
  'Report Sent',
  'Feedback Received',
  'Trial Shipment',
  'On Hold',
];

export function getTrackerStatusLabel(status: TrackerStatus | string): string {
  if (status === 'Quoted') return 'Report Generated';
  return status;
}

export type PipelineStatusBucket = 'PENDING' | 'FOLLOW-UP' | 'COLD' | 'LUKEWARM' | 'HOT';

export const ALL_PIPELINE_STATUS_BUCKETS: readonly PipelineStatusBucket[] = [
  'HOT',
  'LUKEWARM',
  'FOLLOW-UP',
  'PENDING',
  'COLD',
];

export const PIPELINE_STATUS_DEFAULT_REMARKS: Record<PipelineStatusBucket, string> = {
  PENDING: 'Profile shared with customer',
  'FOLLOW-UP': 'Follow-up on getting new enquiries & meetings',
  COLD: 'Not interested (with reason)',
  LUKEWARM: 'Enquiry stage',
  HOT: 'Meeting done',
};

export const OTHER_PIPELINE_REMARKS: readonly string[] = [
  'KYC done',
  'No business opportunity',
  'Not responding / Not answering',
  'Re-started business',
];

export const ALL_STANDARD_PIPELINE_REMARKS: readonly string[] = [
  PIPELINE_STATUS_DEFAULT_REMARKS.PENDING,
  PIPELINE_STATUS_DEFAULT_REMARKS['FOLLOW-UP'],
  PIPELINE_STATUS_DEFAULT_REMARKS.COLD,
  PIPELINE_STATUS_DEFAULT_REMARKS.LUKEWARM,
  PIPELINE_STATUS_DEFAULT_REMARKS.HOT,
  ...OTHER_PIPELINE_REMARKS,
];

export type TransportMode =
  | 'Air Freight'
  | 'Ocean FCL'
  | 'Ocean LCL'
  | 'Courier / Express'
  | 'CHA Brokerage'
  | 'Multimodal';

export const ALL_TRANSPORT_MODES: TransportMode[] = [
  'Air Freight',
  'Ocean FCL',
  'Ocean LCL',
  'Courier / Express',
  'CHA Brokerage',
  'Multimodal',
];

export type RoutingType = 'Freehand' | 'Nominated' | 'Not Specified';

export const ALL_ROUTING_TYPES: RoutingType[] = [
  'Freehand',
  'Nominated',
  'Not Specified',
];

export const ALL_LEAD_SOURCES: readonly string[] = [
  'Cold Call',
  'Referral',
  'Inbound Inquiry',
  'Field Visit',
  'Exhibition / Event',
  'LinkedIn / Web',
  'Existing Customer Cross-Sell',
  'Other',
];

export const ALL_TRACKER_BRANCHES: readonly string[] = [
  'Mumbai Branch',
  'New Delhi Branch',
  'Ahmedabad Branch',
  'Bangalore Branch',
  'Hyderabad Branch',
  'Chennai Branch',
  'Calicut Branch',
  'Mumbai Branch - Perishables',
  'Brazil',
  'Gujarat',
  'South India',
  'East India',
  'Other',
];

export const JET_FREIGHT_REPORT_BRANCHES: readonly string[] = [
  'Mumbai Branch',
  'Mumbai Branch - Perishables',
  'New Delhi Branch',
  'Ahmedabad Branch',
  'Bangalore Branch',
  'Calicut Branch',
  'Chennai Branch',
  'Hyderabad Branch',
  'Brazil',
  'Kolkata Branch',
  'Pune Branch',
  'Other',
];

export interface ReportBranchDirectoryEntry {
  employeeCode?: string;
  name: string;
  email?: string;
  phone?: string;
  branchLabel: string;
  branch: string;
  secondaryBranches?: readonly string[];
  cadre?: string;
  aliases?: readonly string[];
}

export const JET_FREIGHT_REPORT_DIRECTORY: readonly ReportBranchDirectoryEntry[] = [
  {
    employeeCode: 'JFL1019',
    name: 'Sidhartha Charan Jana',
    email: 'sidhartha.jana@jfll.com',
    phone: '9818780117',
    branchLabel: 'New Delhi Branch',
    branch: 'New Delhi Branch',
    cadre: 'Vice President',
    aliases: ['Sidhartha Jana', 'Sidharth Jana', 'Sidhartha', 'Sidharth'],
  },
  {
    employeeCode: 'JFL203',
    name: 'Mohnish Sunil Arora',
    email: 'mohnish.arora@jfll.com',
    phone: '9819483329',
    branchLabel: 'Mumbai Branch',
    branch: 'Mumbai Branch',
    cadre: 'Associate Vice President',
    aliases: ['Mohnish Arora', 'Mohnish'],
  },
  {
    employeeCode: 'JFL1001',
    name: 'Hetal Shah',
    email: 'hetal.shah@jfll.com',
    phone: '7434839888',
    branchLabel: 'Ahmedabad Branch',
    branch: 'Ahmedabad Branch',
    cadre: 'Vice President',
    aliases: ['Hetal'],
  },
  {
    employeeCode: 'JFL1171',
    name: 'Avinash Kumar Kaswan',
    email: 'avinash.kaswan@jfll.com',
    phone: '7799974141',
    branchLabel: 'Hyderabad Branch',
    branch: 'Hyderabad Branch',
    secondaryBranches: ['Chennai Branch'],
    cadre: 'Branch Manager - Hyderabad and Chennai',
    aliases: ['Avinash Kaswan', 'Avinash'],
  },
  {
    employeeCode: 'JFL1172',
    name: 'Samuel Prabhu Kumar W',
    email: 'samuel.prabhu@jfll.com',
    phone: '7871012206',
    branchLabel: 'Bangalore Branch',
    branch: 'Bangalore Branch',
    cadre: 'General Manager',
    aliases: ['Samuel Prabhu', 'Samuel'],
  },
  {
    employeeCode: 'JFL1131',
    name: 'Jayanthra Rao LS',
    email: 'jay@jfll.com',
    phone: '9845177776',
    branchLabel: 'Bangalore Branch',
    branch: 'Bangalore Branch',
    cadre: 'General Manager',
    aliases: ['Jayanthra Rao', 'Jayanthra', 'Jay'],
  },
  {
    employeeCode: 'JFL687',
    name: 'Ranjith Kaniyil',
    email: 'ranjith.kaniyil@jfll.com',
    phone: '9847000673',
    branchLabel: 'Calicut Branch',
    branch: 'Calicut Branch',
    cadre: 'Assistant General Manager',
    aliases: ['Ranjith'],
  },
  {
    employeeCode: 'JFL596',
    name: 'Edward Dsouza',
    email: 'edward.dsouza@jfll.com',
    phone: '9819646200',
    branchLabel: 'Mumbai Branch',
    branch: 'Mumbai Branch',
    cadre: 'Assistant General Manager',
    aliases: ["Edward D'Souza", 'Edward'],
  },
  {
    employeeCode: 'JFL612',
    name: 'Narendra Gupta',
    email: 'narendra.gupta@jfll.com',
    phone: '8169065031',
    branchLabel: 'Mumbai Branch',
    branch: 'Mumbai Branch',
    cadre: 'Assistant General Manager',
    aliases: ['Narendra'],
  },
  {
    employeeCode: 'JFL188',
    name: 'Irfan Buran Shaikh',
    email: 'irfan.shaikh@jfll.com',
    phone: '7666731297',
    branchLabel: 'Mumbai Branch - Perishables',
    branch: 'Mumbai Branch - Perishables',
    cadre: 'Assistant General Manager',
    aliases: ['Irfan Shaikh', 'Irfan'],
  },
  {
    employeeCode: 'JFL786',
    name: 'Sweety Lalitkumar Soni',
    email: 'sweety.soni@jfll.com',
    phone: '8348616400',
    branchLabel: 'Mumbai Branch',
    branch: 'Mumbai Branch',
    cadre: 'Assistant General Manager',
    aliases: ['Sweety Soni', 'Sweety'],
  },
  {
    name: 'Alexandre Veneziani',
    branchLabel: 'Brazil',
    branch: 'Brazil',
    aliases: [
      'Alexandre',
      'Alexander',
      'Alex',
      'Brazil',
      'Brazil Region',
      'Brazil Sales Rep',
    ],
  },
];

const LEGACY_REPORT_BRANCH_MAP: Record<string, string> = {
  delhi: 'New Delhi Branch',
  'new delhi': 'New Delhi Branch',
  'new delhi branch': 'New Delhi Branch',
  'delhi branch': 'New Delhi Branch',
  'delhi ncr': 'New Delhi Branch',
  ncr: 'New Delhi Branch',
  ahmedabad: 'Ahmedabad Branch',
  'ahmedabad branch': 'Ahmedabad Branch',
  hyderabad: 'Hyderabad Branch',
  'hyderabad branch': 'Hyderabad Branch',
  chennai: 'Chennai Branch',
  'chennai branch': 'Chennai Branch',
  bangalore: 'Bangalore Branch',
  'bangalore branch': 'Bangalore Branch',
  bengaluru: 'Bangalore Branch',
  'bengaluru branch': 'Bangalore Branch',
  calicut: 'Calicut Branch',
  'calicut branch': 'Calicut Branch',
  kozhikode: 'Calicut Branch',
  mumbai: 'Mumbai Branch',
  'mumbai branch': 'Mumbai Branch',
  'mumbai - perishables': 'Mumbai Branch - Perishables',
  'mumbai branch - perishables': 'Mumbai Branch - Perishables',
  'mumbai perishable': 'Mumbai Branch - Perishables',
  'mumbai branch - perishable': 'Mumbai Branch - Perishables',
  perishables: 'Mumbai Branch - Perishables',
  brazil: 'Brazil',
  'brazil region': 'Brazil',
  kolkata: 'Kolkata Branch',
  'kolkata branch': 'Kolkata Branch',
  pune: 'Pune Branch',
  'pune branch': 'Pune Branch',
};

export function normalizeReportBranch(branch: string | null | undefined): string {
  const clean = (branch || '').trim();
  if (!clean) return '';
  return LEGACY_REPORT_BRANCH_MAP[clean.toLowerCase()] || clean;
}

function findDirectoryEntry(val: string | null | undefined): ReportBranchDirectoryEntry | undefined {
  const lower = (val || '').trim().toLowerCase();
  if (!lower) return undefined;
  return JET_FREIGHT_REPORT_DIRECTORY.find(
    (entry) =>
      entry.name.toLowerCase() === lower ||
      (entry.email && entry.email.toLowerCase() === lower) ||
      Boolean(entry.aliases?.some((alias) => alias.toLowerCase() === lower))
  );
}

export function getAssigneesForReportBranch(branch: string | null | undefined): ReportBranchDirectoryEntry[] {
  const normalized = normalizeReportBranch(branch).toLowerCase();
  if (!normalized) return [];
  return JET_FREIGHT_REPORT_DIRECTORY.filter(
    (entry) =>
      entry.branch.toLowerCase() === normalized ||
      entry.branchLabel.toLowerCase() === normalized ||
      Boolean(entry.secondaryBranches?.some((sec) => sec.toLowerCase() === normalized))
  );
}

const REDIRECTED_MUMBAI_RECIPIENT_KEYS = new Set([
  'parag mehta',
  'parag.mehta@jfll.com',
  'parag',
  'snehal',
  'snehal birje',
  'snehal.birje@jfll.com',
  'akash',
  'akash dhara',
  'akash.dhara@jfll.com',
  'deepak',
  'deepak naidu',
  'deepak@jfll.com',
  'deepak.naidu@jfll.com',
  'tyra',
  'tyra theknath',
  'tyra.theknath@jfll.com',
]);

const ALEXANDER_TO_BRAZIL_KEYS = new Set([
  'alexandre veneziani',
  'alexandre.veneziani@jfll.com',
  'alexandre',
  'alexander',
  'alexander@jfll.com',
  'alex',
  'brazil',
  'brazil sales rep',
  'brazil sales representative',
  'brazil rep',
  'brazil region lead',
  'brazil sales lead',
]);

export function isBrazilRepLabel(val: string | null | undefined): boolean {
  const clean = (val || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9@.\s]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (!clean) return false;
  if (ALEXANDER_TO_BRAZIL_KEYS.has(clean)) return true;
  if (/\balexander\b|\balexandre\b/.test(clean)) return true;
  const words = clean.split(' ');
  return (
    clean.includes('brazil') &&
    words.some((w) => ['rep', 'representative', 'sales', 'lead', 'region'].includes(w))
  );
}

export function isPerishableCommodity(category: string | null | undefined): boolean {
  return (category || '').trim().toLowerCase().includes('perish');
}

export function resolveReportBranchForAssignee(assignee: string | null | undefined): string | null {
  const lower = (assignee || '').trim().toLowerCase();
  if (isBrazilRepLabel(assignee)) {
    return 'Brazil';
  }
  if (lower && REDIRECTED_MUMBAI_RECIPIENT_KEYS.has(lower)) {
    return 'Mumbai Branch';
  }
  const match = findDirectoryEntry(assignee);
  return match ? match.branch : null;
}

export function resolveUniqueAssigneeForBranch(
  branch: string | null | undefined,
  commodityCategory?: string | null
): string | null {
  const normalized = normalizeReportBranch(branch);
  if (!normalized) return null;
  if (normalized === 'Mumbai Branch') {
    return isPerishableCommodity(commodityCategory) ? 'Irfan Buran Shaikh' : 'Edward Dsouza';
  }
  if (normalized === 'Mumbai Branch - Perishables') {
    return 'Irfan Buran Shaikh';
  }
  const matches = getAssigneesForReportBranch(normalized);
  return matches.length === 1 ? matches[0].name : null;
}

export function resolveBranchAndAssigneeSelection(
  branch: string | null | undefined,
  commodityCategory?: string | null
): { branch: string; assignee: string | null } {
  const normalized = normalizeReportBranch(branch);
  if (!normalized) return { branch: '', assignee: null };
  if (normalized === 'Mumbai Branch' && isPerishableCommodity(commodityCategory)) {
    return { branch: 'Mumbai Branch - Perishables', assignee: 'Irfan Buran Shaikh' };
  }
  return {
    branch: normalized,
    assignee: resolveUniqueAssigneeForBranch(normalized, commodityCategory),
  };
}

export function splitReportRecipient(
  val?: string | null,
  commodityCategory?: string | null
): { select: string; custom: string } {
  const clean = (val || '').trim();
  if (!clean) return { select: '', custom: '' };
  const lower = clean.toLowerCase();
  if (isBrazilRepLabel(clean)) {
    return { select: 'Alexandre Veneziani', custom: '' };
  }
  if (REDIRECTED_MUMBAI_RECIPIENT_KEYS.has(lower)) {
    return {
      select: isPerishableCommodity(commodityCategory) ? 'Irfan Buran Shaikh' : 'Edward Dsouza',
      custom: '',
    };
  }
  const match = findDirectoryEntry(clean);
  if (match) {
    if (match.name === 'Edward Dsouza' && isPerishableCommodity(commodityCategory)) {
      return { select: 'Irfan Buran Shaikh', custom: '' };
    }
    return { select: match.name, custom: '' };
  }
  return { select: 'Other', custom: clean };
}

export function splitReportBranch(val?: string | null): { select: string; custom: string } {
  const clean = normalizeReportBranch(val);
  if (!clean) return { select: '', custom: '' };
  if (JET_FREIGHT_REPORT_BRANCHES.includes(clean) && clean !== 'Other') {
    return { select: clean, custom: '' };
  }
  return { select: 'Other', custom: clean };
}

export type TrackerFollowupStatus = 'overdue' | 'due_today' | 'upcoming' | 'none';

export type RateValidityStatus = 'valid' | 'expiring_soon' | 'expired' | 'none';

export interface SalesRep {
  name: string;
  branch: string;
  email: string;
}

export const STANDARD_SALES_REPS: readonly SalesRep[] = [
  { name: 'Snehal Birje', branch: 'Mumbai Branch', email: 'snehal.birje@jfll.com' },
  { name: 'Akash Dhara', branch: 'Mumbai Branch', email: 'akash.dhara@jfll.com' },
  { name: 'Deepak Naidu', branch: 'Mumbai Branch', email: 'deepak@jfll.com' },
  { name: 'Tyra Theknath', branch: 'Mumbai Branch', email: 'tyra.theknath@jfll.com' },
];

export interface RateValidityInfo {
  status: RateValidityStatus;
  daysRemaining: number | null;
  label: string;
  badgeClass: string;
  borderClass: string;
}

export interface LeadTrackerLogEntry {
  id: string;
  timestamp: string;
  author_name: string;
  author_email: string;
  action: string;
  notes?: string | null;
}

export type LinkedEntityType = 'datamyne' | 'apollo' | 'jfll_customer' | 'hot_leads' | 'custom';

export interface LeadTrackerItem {
  id: string; // trk_...
  company_name: string;
  contact_person: string | null;
  contact_phone: string | null;
  contact_email: string | null;
  branch: string; // 'Mumbai' | 'Gujarat' | 'South India' | etc.
  assigned_to: string; // Rep name
  assigned_to_email: string | null;
  assigned_by: string; // e.g. 'Tyra Theknath' | 'Deepak Naidu'
  assigned_date: string; // YYYY-MM-DD
  status: TrackerStatus;
  transport_mode: TransportMode;
  routing_type: RoutingType;
  feedback_notes: string | null;
  next_followup_date: string | null; // YYYY-MM-DD
  next_action: string | null;
  quote_date?: string | null;
  rate_validity_date?: string | null;
  rate_validity_days?: number | null;
  target_shipment_date?: string | null;
  linked_entity_type: LinkedEntityType;
  linked_entity_id: string | null;
  lead_source?: string | null;
  country?: string | null;
  report_sent_to?: string | null;
  report_sent_branch?: string | null;
  commodity_category?: string | null;
  pipeline_status?: PipelineStatusBucket | string | null;
  pipeline_remarks?: string | null;
  created_by?: string;
  created_by_email?: string | null;
  history: LeadTrackerLogEntry[];
  created_at: string;
  updated_at: string;
}

export interface LeadTrackerFilterParams {
  branch?: string;
  report_sent_branch?: string;
  assigned_to?: string;
  status?: string;
  overdue_only?: boolean;
  search?: string;
  sort_by?: string;
  order?: 'asc' | 'desc';
}

export interface TrackerKPIs {
  total_leads: number;
  active_leads: number;
  quoted_leads: number;
  won_leads: number;
  overdue_leads: number;
}

export interface LeadTrackerCreatePayload {
  company_name: string;
  assigned_to?: string;
  contact_person?: string | null;
  contact_phone?: string | null;
  contact_email?: string | null;
  branch?: string;
  assigned_to_email?: string | null;
  assigned_by?: string;
  assigned_date?: string;
  status?: TrackerStatus;
  transport_mode?: TransportMode;
  routing_type?: RoutingType;
  feedback_notes?: string | null;
  next_followup_date?: string | null;
  next_action?: string | null;
  quote_date?: string | null;
  rate_validity_date?: string | null;
  rate_validity_days?: number | null;
  target_shipment_date?: string | null;
  linked_entity_type?: LinkedEntityType;
  linked_entity_id?: string | null;
  lead_source?: string | null;
  country?: string | null;
  report_sent_to?: string | null;
  report_sent_branch?: string | null;
  commodity_category?: string | null;
  pipeline_status?: PipelineStatusBucket | string | null;
  pipeline_remarks?: string | null;
}

export interface LeadTrackerUpdatePayload {
  company_name?: string;
  contact_person?: string | null;
  contact_phone?: string | null;
  contact_email?: string | null;
  branch?: string;
  assigned_to?: string;
  assigned_to_email?: string | null;
  assigned_by?: string;
  assigned_date?: string;
  status?: TrackerStatus;
  transport_mode?: TransportMode;
  routing_type?: RoutingType;
  feedback_notes?: string | null;
  next_followup_date?: string | null;
  next_action?: string | null;
  quote_date?: string | null;
  rate_validity_date?: string | null;
  rate_validity_days?: number | null;
  target_shipment_date?: string | null;
  linked_entity_type?: LinkedEntityType;
  linked_entity_id?: string | null;
  lead_source?: string | null;
  country?: string | null;
  report_sent_to?: string | null;
  report_sent_branch?: string | null;
  commodity_category?: string | null;
  pipeline_status?: PipelineStatusBucket | string | null;
  pipeline_remarks?: string | null;
}

export interface DuplicateLeadMatch {
  id: string;
  company_name: string;
  assigned_to: string;
  branch: string;
  status: string;
}

export interface DuplicateCheckResponse {
  has_duplicates: boolean;
  matches: DuplicateLeadMatch[];
}

export interface TrackerActivityCreatePayload {
  action: string;
  notes?: string | null;
  author_name?: string | null;
  author_email?: string | null;
  status?: TrackerStatus | null;
  next_followup_date?: string | null;
  report_sent_to?: string | null;
  report_sent_branch?: string | null;
  commodity_category?: string | null;
  pipeline_status?: PipelineStatusBucket | string | null;
  pipeline_remarks?: string | null;
}
