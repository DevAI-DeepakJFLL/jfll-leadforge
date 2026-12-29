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
  'Mumbai',
  'Delhi NCR',
  'Gujarat',
  'South India',
  'East India',
  'Other',
];

export const JET_FREIGHT_REPORT_BRANCHES: readonly string[] = [
  'Mumbai',
  'Delhi NCR',
  'Ahmedabad',
  'Bengaluru',
  'Chennai',
  'Hyderabad',
  'Kolkata',
  'Pune',
  'Other',
];

export type TrackerFollowupStatus = 'overdue' | 'due_today' | 'upcoming' | 'none';

export type RateValidityStatus = 'valid' | 'expiring_soon' | 'expired' | 'none';

export interface SalesRep {
  name: string;
  branch: string;
  email: string;
}

export const STANDARD_SALES_REPS: readonly SalesRep[] = [
  { name: 'Snehal Birje', branch: 'Mumbai', email: 'snehal.birje@jfll.com' },
  { name: 'Akash Dhara', branch: 'Mumbai', email: 'akash.dhara@jfll.com' },
  { name: 'Deepak Naidu', branch: 'Mumbai', email: 'deepak@jfll.com' },
  { name: 'Tyra Theknath', branch: 'Mumbai', email: 'tyra.theknath@jfll.com' },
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
  pipeline_status?: PipelineStatusBucket | string | null;
  pipeline_remarks?: string | null;
}
