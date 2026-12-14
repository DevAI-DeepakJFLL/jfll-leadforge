export type LeadStatus = 'NET NEW' | 'COLD' | 'IN SEQUENCE';

export type AudienceTab = 'all' | 'new';

export interface Lead {
  id: string;
  name: string;
  title: string;
  company: string;
  companyLogo: string;
  logoBgColor?: string;
  logoTextColor?: string;
  logoInitials?: string;
  industry: string;
  department?: string;
  status: LeadStatus;
  location: string;
  city?: string;
  state?: string;
  country?: string;
  email: string;
  phone: string;
  workPhone?: string;
  linkedin?: string;
  employees: string;
  revenue: string;
  funding: string;
  technologies?: string[];
  jobChange?: boolean;
  createdAt?: string;
  decisionMaker?: boolean;
  seniority?: string;
  employeeCount?: number;
}

export interface FilterParams {
  q?: string;
  organizationId?: string;
  company?: string;
  domain?: string;
  jobTitles?: string[];
  departments?: string[];
  seniority?: string[];
  locations?: string[];
  industries?: string[];
  status?: LeadStatus[];
  companySize?: string[];
  logisticsOnly?: boolean;
  decisionMakersOnly?: boolean;
  hasEmailOnly?: boolean;
  hasLinkedinOnly?: boolean;
  page: number;
  limit: number;
  sortBy?: string;
  sortOrder: 'asc' | 'desc';
  tab: AudienceTab;
}

export interface AudienceCounts {
  all: number;
  new: number;
}

export interface LeadsResponse {
  items: Lead[];
  totalEstimate: number;
  totalFormatted: string;
  page: number;
  limit: number;
  totalPages: number;
  audienceCounts: AudienceCounts;
}

export interface FilterOption {
  value: string;
  label: string;
  count: number;
}

export interface FilterOptionsResponse {
  jobTitles: FilterOption[];
  departments: FilterOption[];
  locations: FilterOption[];
  industries: FilterOption[];
  status: FilterOption[];
  companySize: FilterOption[];
}

export interface ExportRequest {
  leadIds?: string[];
  filters?: Partial<FilterParams>;
  format?: 'csv' | 'json';
}
