import { z } from 'zod';

export const DatamyneLeadSchema = z.object({
  id: z.string(),
  company_name: z.string(),
  country: z.string().default('India'),
  role: z.string(), // "Exporter" | "Importer" | "Both"
  transport_mode: z.enum(['Air', 'Ocean', 'Air & Ocean']).default('Air'),
  category: z.string(), // "Perishables" | "Pharma & Healthcare" | "Textiles & Apparel" | ...
  subcategory: z.string(), // e.g. "Fresh Produce", "Fabrics & Technical Textiles"
  contact_type: z.string(), // "Both Phone & Email" | "Phone only" | "Email only" | "Missing Phone & Email"
  phone: z.string().default(''),
  email: z.string().default(''),
  tax_id: z.string().default(''),
  city: z.string().default(''),
  address: z.string().default(''),
  pin_code: z.string().default(''),
  directors: z.string().default(''),
  trade_lanes: z.string().default(''),
  top_hs_codes: z.string().default(''),
  total_shipments: z.number().default(0),
  total_value_usd: z.number().default(0),
  total_weight_kg: z.number().optional(),
  website: z.string().optional(),
  linked_partners: z.string().optional(),
  latest_activity_date: z.string().default(''),
  dataset_type: z.enum(['valid', 'missing']).default('valid'),
});
