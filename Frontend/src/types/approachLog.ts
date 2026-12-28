export type SalesAction =
  | 'Called customer'
  | 'Left voicemail'
  | 'Sent email'
  | 'Sent WhatsApp'
  | 'Sent report'
  | 'Sent quote'
  | 'Held meeting'
  | 'Follow-up scheduled'
  | 'Internal work (no customer contact)'
  | 'Other';

export const ALL_SALES_ACTIONS: SalesAction[] = [
  'Called customer',
  'Left voicemail',
  'Sent email',
  'Sent WhatsApp',
  'Sent report',
  'Sent quote',
  'Held meeting',
  'Follow-up scheduled',
  'Internal work (no customer contact)',
  'Other',
];

export type SalesStatus =
  | 'Not Contacted'
  | 'Contacted'
  | 'Report Generated'
  | 'Report Sent'
  | 'Working on It'
  | 'In Progress'
  | 'On Hold'
  | 'No Response'
  | 'Not Interested'
  | 'Converted to Active';

export const ALL_SALES_STATUSES: SalesStatus[] = [
  'Not Contacted',
  'Contacted',
  'Report Generated',
  'Report Sent',
  'Working on It',
  'In Progress',
  'On Hold',
  'No Response',
  'Not Interested',
  'Converted to Active',
];

/**
 * Standard selectable statuses for the approach log dropdown.
 * Excludes 'Converted to Active' as it must be triggered via the dedicated button.
 */
export const STANDARD_SELECTABLE_STATUSES: SalesStatus[] = [
  'Not Contacted',
  'Contacted',
  'Report Generated',
  'Report Sent',
  'Working on It',
  'In Progress',
  'On Hold',
  'No Response',
  'Not Interested',
];

export const FUNNEL_RANKS: Record<SalesStatus, number> = {
  'Not Contacted': 0,
  'Contacted': 1,
  'Report Generated': 2,
  'Report Sent': 3,
  'Working on It': 4,
  'In Progress': 5,
  'On Hold': 6,
  'No Response': 7,
  'Not Interested': 8,
  'Converted to Active': 9,
};

export const MANDATORY_NOTE_STATUSES = new Set<SalesStatus>([
  'On Hold',
  'No Response',
  'Not Interested',
]);

export function getSalesStatusLabel(status: SalesStatus | string): string {
  if (status === 'On Hold') return 'On Hold / No Response';
  return status;
}

export interface ApproachLogEntry {
  id: string;
  action: SalesAction;
  previous_status: SalesStatus;
  status: SalesStatus;
  note?: string | null;
  report_sent_to?: string | null;
  report_sent_branch?: string | null;
  company_name?: string | null;
  salesperson_name: string;
  salesperson_email: string;
  created_at: string;
}

export type ApproachEntityType = 'datamyne' | 'jfll_customer' | 'hot_leads';

export interface EntityApproachHistory {
  entity_type: ApproachEntityType;
  entity_id: string;
  current_status: SalesStatus;
  is_active_converted: boolean;
  converted_at?: string | null;
  conversion_start_date?: string | null;
  logs: ApproachLogEntry[];
  is_offline_pending?: boolean;
}

export interface ApproachLogCreatePayload {
  action: SalesAction;
  status: SalesStatus;
  note?: string | null;
  company_name?: string | null;
  report_sent_to?: string | null;
  report_sent_branch?: string | null;
}

export interface ConvertToActivePayload {
  start_date: string; // YYYY-MM-DD
  note?: string | null;
}

export interface UserStatusSummary {
  user_name: string;
  user_email: string;
  status: SalesStatus;
  note?: string | null;
}

export interface BulkStatusesResponse {
  entity_type: ApproachEntityType;
  total_tracked: number;
  statuses: Record<string, SalesStatus>;
  notes?: Record<string, string>;
  company_statuses?: Record<string, SalesStatus>;
  company_notes?: Record<string, string>;
  user_statuses?: Record<string, UserStatusSummary[]>;
  company_user_statuses?: Record<string, UserStatusSummary[]>;
}
