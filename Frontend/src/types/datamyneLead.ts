export interface DatamyneLead {
  id: string;
  company_name: string;
  country?: string;
  role: string; // "Exporter" | "Importer" | "Both"
  transport_mode: TransportMode;
  category: string; // "Perishables" | "Pharma & Healthcare" | "Textiles & Apparel" | ...
  subcategory: string; // e.g. "Fresh Produce", "Fabrics & Technical Textiles"
  contact_type: string; // "Both Phone & Email" | "Phone only" | "Email only" | "Missing Phone & Email"
  phone: string;
  email: string;
  tax_id: string;
  city: string;
  address: string;
  pin_code: string;
  directors: string;
  trade_lanes: string;
  top_hs_codes: string;
  total_shipments: number;
  total_value_usd: number;
  total_weight_kg?: number;
  website?: string;
  linked_partners?: string;
  latest_activity_date: string;
  dataset_type: 'valid' | 'missing';
  _normCity?: string;
}

export type TransportMode = 'Air' | 'Ocean' | 'Air & Ocean';

export type DatamyneDatasetType = 'valid' | 'missing' | 'all';

export type DatamyneAudienceTab =
  | 'all'
  | 'perishables'
  | 'pharma'
  | 'textiles'
  | 'engineering'
  | 'chemicals'
  | 'electronics'
  | 'automotive'
  | 'general';

export const TAB_TO_CATEGORY_MAP: Record<DatamyneAudienceTab, string | null> = {
  all: null,
  perishables: 'Perishables',
  pharma: 'Pharma & Healthcare',
  textiles: 'Textiles & Apparel',
  engineering: 'Engineering & Machinery',
  chemicals: 'Chemicals & Materials',
  electronics: 'Electronics & Electrical',
  automotive: 'Automotive & EV',
  general: 'General Cargo',
};

export const CATEGORY_TO_TAB_MAP: Record<string, DatamyneAudienceTab> = {
  'Perishables': 'perishables',
  'Pharma & Healthcare': 'pharma',
  'Textiles & Apparel': 'textiles',
  'Engineering & Machinery': 'engineering',
  'Chemicals & Materials': 'chemicals',
  'Electronics & Electrical': 'electronics',
  'Automotive & EV': 'automotive',
  'General Cargo': 'general',
};

export interface DatamyneFilterParams {
  q?: string;
  hsCode?: string;
  dataset?: DatamyneDatasetType;
  tab?: DatamyneAudienceTab;
  countries?: string[];
  transportModes?: TransportMode[];
  categories?: string[];
  subcategories?: string[];
  roles?: string[];
  cities?: string[];
  tradeLanes?: string[];
  contactStatus?: string[]; // "both" | "phone_only" | "email_only" | "missing"
  approachStatuses?: string[];
  minShipments?: number;
  minTradedValueUsd?: number;
  hasDirectors?: boolean;
  page?: number;
  limit?: number;
}

export interface DatamyneAudienceCounts {
  all: number;
  perishables: number;
  pharma: number;
  textiles: number;
  engineering: number;
  chemicals: number;
  electronics: number;
  automotive: number;
  general: number;
  validTotal: number;
  missingTotal: number;
}

export interface DatamyneResponse {
  items: DatamyneLead[];
  totalEstimate: number;
  totalFormatted: string;
  page: number;
  limit: number;
  totalPages: number;
  audienceCounts: DatamyneAudienceCounts;
  datasetCounts: {
    valid: number;
    missing: number;
    all: number;
  };
}

export const INDIA_CITIES = [
  'MUMBAI',
  'NEW DELHI',
  'BENGALURU',
  'CHENNAI',
  'PUNE',
  'AHMEDABAD',
  'KOLKATA',
  'HYDERABAD',
  'SURAT',
  'JAIPUR',
] as const;

export const BRAZIL_CITIES = [
  'SÃO PAULO',
  'GUARULHOS',
  'RIO DE JANEIRO',
  'CURITIBA',
  'SOROCABA',
  'SUMARÉ',
  'SANTOS',
] as const;

export const TURKEY_CITIES = [
  'ISTANBUL',
  'ANTALYA',
  'IZMIR',
  'ANKARA',
  'TEKIRDAG',
  'MERSIN',
] as const;

export const INDIA_CORRIDORS = [
  { id: 'PER/AIR', label: 'PER/AIR (Perishables Air)' },
  { id: 'GCR/Air', label: 'GCR/Air (General Cargo Air)' },
  { id: 'EX-China_INDIA', label: 'EX-China_INDIA (China Imports)' },
  { id: 'India-Turkey', label: 'India-Turkey (Trade Lane)' },
] as const;

export const BRAZIL_CORRIDORS = [
  { id: 'India-Brazil/Air', label: 'India-Brazil (Air Export)' },
  { id: 'Brazil-India/Air', label: 'Brazil-India (Air Import)' },
  { id: 'Brazil-India/Ocean', label: 'Brazil-India (Ocean Import)' },
] as const;

export const TURKEY_CORRIDORS = [
  { id: 'India-Turkey', label: 'India-Turkey (Trade Lane)' },
] as const;

export interface DatamyneCorridorOption {
  readonly id: string;
  readonly label: string;
}

export const COUNTRY_CITIES_MAP: Record<string, readonly string[]> = {
  India: INDIA_CITIES,
  Brazil: BRAZIL_CITIES,
  Turkey: TURKEY_CITIES,
};

export const COUNTRY_CORRIDORS_MAP: Record<string, readonly DatamyneCorridorOption[]> = {
  India: INDIA_CORRIDORS,
  Brazil: BRAZIL_CORRIDORS,
  Turkey: TURKEY_CORRIDORS,
};

