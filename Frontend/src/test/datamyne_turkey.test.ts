import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { renderToString } from 'react-dom/server';
import { DatamyneLeadSchema } from '@/test/schemas/datamyneLead';
import {
  DatamyneLead,
  TURKEY_CITIES,
  TURKEY_CORRIDORS,
  COUNTRY_CITIES_MAP,
  COUNTRY_CORRIDORS_MAP,
} from '@/types/datamyneLead';
import {
  normalizeCityString,
  queryDatamyneLeads,
  getLoadedDatamyneDataset,
  setLoadedDatamyneDataset,
  exportDatamyneLeadsCsv,
} from '@/services/datamyneService';
import {
  getLoadedTierDataset,
  setLoadedTierDataset,
  queryTierLeadsLocal,
  queryTierCountsLocal,
} from '@/services/tierService';
import { TieredLead } from '@/types/tierSegmentation';
import { pruneFiltersForCountry } from '@/hooks/useDatamyneFilter';
import { DatamyneFilterSidebar } from '@/components/datamyne/DatamyneFilterSidebar';
import { DatamyneTable } from '@/components/datamyne/DatamyneTable';
import {
  DatamyneDetailDrawer,
  getDatamyneReportSource,
} from '@/components/datamyne/DatamyneDetailDrawer';
import { ToastProvider } from '@/components/ui/Toast';

const turkeyLead: DatamyneLead = {
  id: 'dm-tur-00001',
  company_name: 'ANADOLU TEXTILE DIS TICARET A.S.',
  country: 'Turkey',
  role: 'Importer',
  transport_mode: 'Ocean',
  category: 'Textiles & Apparel',
  subcategory: 'Synthetic Filaments & Yarns',
  contact_type: 'Email only',
  phone: '',
  email: 'info@gmail.com',
  tax_id: 'TR-340019283',
  city: 'İSTANBUL',
  address: 'Organize Sanayi Bolgesi, Basaksehir, Istanbul',
  pin_code: '34490',
  directors: '',
  trade_lanes: 'India-Turkey',
  top_hs_codes: '540233, 520512',
  total_shipments: 0,
  total_value_usd: 0,
  total_weight_kg: 18450,
  website: 'https://www.anadolutextile.com.tr',
  linked_partners: 'INDO RAMA SYNTHETICS (INDIA) LTD; VARDHMAN TEXTILES LTD',
  latest_activity_date: '2026-04-15',
  dataset_type: 'valid',
};

const turkeySmallWeightLead: DatamyneLead = {
  id: 'dm-tur-00002',
  company_name: 'EGE PHARMA MEDIKAL LTD.',
  country: 'Turkey',
  role: 'Importer',
  transport_mode: 'Air',
  category: 'Pharma & Healthcare',
  subcategory: 'Pharmaceutical Formulations',
  contact_type: 'Missing Phone & Email',
  phone: '',
  email: '',
  tax_id: '',
  city: 'İZMİR',
  address: 'Ataturk OSB, Cigli, Izmir',
  pin_code: '35620',
  directors: '',
  trade_lanes: 'India-Turkey',
  top_hs_codes: '300490',
  total_shipments: 0,
  total_value_usd: 0,
  total_weight_kg: 450,
  website: 'egepharma.com.tr',
  linked_partners: 'CIPLA LIMITED',
  latest_activity_date: '2026-05-01',
  dataset_type: 'missing',
};

const indiaReferenceLead: DatamyneLead = {
  id: 'dm-val-ref-1',
  company_name: 'MUMBAI EXPORTS PVT LTD',
  country: 'India',
  role: 'Exporter',
  transport_mode: 'Air',
  category: 'Perishables',
  subcategory: 'Fresh Vegetables & Produce',
  contact_type: 'Both Phone & Email',
  phone: '9820012345',
  email: 'exports@mumbaiexports.in',
  tax_id: '0303030303',
  city: 'MUMBAI',
  address: 'Vashi APMC, Navi Mumbai',
  pin_code: '400703',
  directors: 'RAMESH SHARMA',
  trade_lanes: 'PER/AIR',
  top_hs_codes: '070999',
  total_shipments: 32,
  total_value_usd: 215000,
  latest_activity_date: '2026-03-10',
  dataset_type: 'valid',
};

describe('DataMyne Turkey Trade Lane Integration', () => {
  const originalDataset = getLoadedDatamyneDataset();
  const originalTierDataset = getLoadedTierDataset();

  afterEach(() => {
    setLoadedDatamyneDataset(originalDataset);
    setLoadedTierDataset(originalTierDataset);
  });

  it('validates Turkey fields in DatamyneLeadSchema and preserves backward-compatible defaults', () => {
    const parsedTurkey = DatamyneLeadSchema.parse({
      id: 'dm-tur-100',
      company_name: 'MARMARA LOGISTICS A.S.',
      country: 'Turkey',
      role: 'Importer',
      transport_mode: 'Ocean',
      category: 'Chemicals & Materials',
      subcategory: 'Plastics & Polymers',
      contact_type: 'Email only',
      website: 'https://marmara.com.tr',
      total_weight_kg: 12500,
      linked_partners: 'RELIANCE INDUSTRIES LTD; SUPREME PETROCHEM',
    });

    expect(parsedTurkey.country).toBe('Turkey');
    expect(parsedTurkey.website).toBe('https://marmara.com.tr');
    expect(parsedTurkey.total_weight_kg).toBe(12500);
    expect(parsedTurkey.linked_partners).toContain('RELIANCE INDUSTRIES LTD');

    const legacyMinimal = DatamyneLeadSchema.parse({
      id: 'dm-val-legacy',
      company_name: 'LEGACY INDIA EXPORTER',
      role: 'Exporter',
      category: 'General Cargo',
      subcategory: 'General',
      contact_type: 'Missing Phone & Email',
    });

    expect(legacyMinimal.country).toBe('India');
    expect(legacyMinimal.website).toBeUndefined();
    expect(legacyMinimal.total_weight_kg).toBeUndefined();
    expect(legacyMinimal.linked_partners).toBeUndefined();

    expect(COUNTRY_CITIES_MAP.Turkey).toEqual(TURKEY_CITIES);
    expect(COUNTRY_CORRIDORS_MAP.Turkey).toEqual(TURKEY_CORRIDORS);
  });

  it('folds Turkish and Portuguese diacritics cleanly in normalizeCityString', () => {
    expect(normalizeCityString('İSTANBUL')).toBe('ISTANBUL');
    expect(normalizeCityString('İstanbul')).toBe('ISTANBUL');
    expect(normalizeCityString('TEKİRDAĞ')).toBe('TEKIRDAG');
    expect(normalizeCityString('Iğdır')).toBe('IGDIR');
    expect(normalizeCityString('İZMİR')).toBe('IZMIR');
    expect(normalizeCityString('SÃO PAULO')).toBe('SAO PAULO');
    expect(normalizeCityString('SUMARÉ')).toBe('SUMARE');
  });

  it('filters Turkey leads by country, India-Turkey corridor, normalized city, and search query', () => {
    setLoadedDatamyneDataset([turkeyLead, turkeySmallWeightLead, indiaReferenceLead]);

    const byCountry = queryDatamyneLeads({ countries: ['Turkey'], dataset: 'all' });
    expect(byCountry.items.map((i) => i.id)).toEqual(['dm-tur-00001', 'dm-tur-00002']);

    const byCorridor = queryDatamyneLeads({ tradeLanes: ['India-Turkey'], dataset: 'all' });
    expect(byCorridor.items.length).toBe(2);

    const byCity = queryDatamyneLeads({ cities: ['ISTANBUL'], dataset: 'all' });
    expect(byCity.items.map((i) => i.id)).toEqual(['dm-tur-00001']);

    const byPartnerSearch = queryDatamyneLeads({ q: 'VARDHMAN', dataset: 'all' });
    expect(byPartnerSearch.items.map((i) => i.id)).toEqual(['dm-tur-00001']);

    const byWebsiteSearch = queryDatamyneLeads({ q: 'egepharma.com.tr', dataset: 'all' });
    expect(byWebsiteSearch.items.map((i) => i.id)).toEqual(['dm-tur-00002']);
  });

  it('exports CSV with Turkey metadata columns without breaking legacy columns', async () => {
    const blob = exportDatamyneLeadsCsv([turkeyLead]);
    const text = await blob.text();
    expect(text).toContain('Country');
    expect(text).toContain('Total Weight (kg)');
    expect(text).toContain('Website');
    expect(text).toContain('Linked Trade Partners');
    expect(text).toContain('Turkey');
    expect(text).toContain('18450');
    expect(text).toContain('anadolutextile.com.tr');
    expect(text).toContain('INDO RAMA SYNTHETICS');
  });

  it('prunes cities and trade corridors correctly via pruneFiltersForCountry', () => {
    const turkeyOnly = pruneFiltersForCountry(
      ['Turkey'],
      ['MUMBAI', 'SÃO PAULO', 'ISTANBUL', 'MERSIN'],
      ['PER/AIR', 'India-Brazil/Air', 'India-Turkey']
    );
    expect(turkeyOnly.cities).toEqual(['ISTANBUL', 'MERSIN']);
    expect(turkeyOnly.tradeLanes).toEqual(['India-Turkey']);

    const indiaAndTurkey = pruneFiltersForCountry(
      ['India', 'Turkey'],
      ['MUMBAI', 'SÃO PAULO', 'ISTANBUL', 'TEKIRDAG'],
      ['PER/AIR', 'India-Brazil/Air', 'India-Turkey']
    );
    expect(indiaAndTurkey.cities).toEqual(['MUMBAI', 'ISTANBUL', 'TEKIRDAG']);
    expect(indiaAndTurkey.tradeLanes).toEqual(['PER/AIR', 'India-Turkey']);

    const brazilOnly = pruneFiltersForCountry(
      ['Brazil'],
      ['MUMBAI', 'SÃO PAULO', 'ISTANBUL'],
      ['PER/AIR', 'Brazil-India/Air', 'India-Turkey']
    );
    expect(brazilOnly.cities).toEqual(['SÃO PAULO']);
    expect(brazilOnly.tradeLanes).toEqual(['Brazil-India/Air']);
  });

  it('renders Turkey region, cities, and corridors in DatamyneFilterSidebar', () => {
    const baseProps = {
      setSearch: vi.fn(),
      setDataset: vi.fn(),
      toggleCountry: vi.fn(),
      toggleTransportMode: vi.fn(),
      toggleCategory: vi.fn(),
      toggleSubcategory: vi.fn(),
      toggleRole: vi.fn(),
      toggleCity: vi.fn(),
      toggleTradeLane: vi.fn(),
      toggleContactStatus: vi.fn(),
      toggleHasDirectors: vi.fn(),
      setMinShipments: vi.fn(),
      setMinTradedValueUsd: vi.fn(),
      clearAllFilters: vi.fn(),
      activeFilterCount: 0,
    };

    const allHtml = renderToString(
      React.createElement(DatamyneFilterSidebar, {
        ...baseProps,
        filters: { countries: [] },
      })
    );
    expect(allHtml).toContain('Turkey');
    expect(allHtml).toContain('Turkey Corridors');
    expect(allHtml).toContain('Turkey Hubs');
    expect(allHtml).toContain('India-Turkey (Trade Lane)');
    for (const city of TURKEY_CITIES) {
      expect(allHtml).toContain(city);
    }

    const turkeyOnlyHtml = renderToString(
      React.createElement(DatamyneFilterSidebar, {
        ...baseProps,
        filters: { countries: ['Turkey'] },
        activeFilterCount: 1,
      })
    );
    expect(turkeyOnlyHtml).toContain('Trade Corridors (Turkey)');
    expect(turkeyOnlyHtml).toContain('Operational Hubs (Turkey)');
    expect(turkeyOnlyHtml).toContain('ISTANBUL');
    expect(turkeyOnlyHtml).toContain('India-Turkey (Trade Lane)');
    expect(turkeyOnlyHtml).not.toContain('MUMBAI');
    expect(turkeyOnlyHtml).not.toContain('SÃO PAULO');
  });

  it('renders cargo weight cleanly in DatamyneTable when shipments and value are zero', () => {
    const html = renderToString(
      React.createElement(
        ToastProvider,
        null,
        React.createElement(DatamyneTable, {
          leads: [turkeyLead, turkeySmallWeightLead, indiaReferenceLead],
          rowSelection: {},
          onRowSelectionChange: vi.fn(),
          onLeadClick: vi.fn(),
          currentPage: 1,
          totalPages: 1,
          pageSize: 25,
          totalItems: 3,
          onPageChange: vi.fn(),
        })
      )
    );

    const normalizedHtml = html.replace(/<!-- -->/g, '');
    expect(normalizedHtml).toContain('18.4 MT');
    expect(normalizedHtml).toContain('18,450 kg cargo');
    expect(normalizedHtml).toContain('450 kg');
    expect(normalizedHtml).toContain('Cargo weight');
    expect(normalizedHtml).toContain('32 shipments');
    expect(normalizedHtml).toContain('$215.0K');
    expect(normalizedHtml).toContain('anadolutextile.com.tr');
  });

  it('renders Turkey website, Apollo domain fallback, weight metric strip, linked partners, and datamyne_turkey reportSource in DatamyneDetailDrawer', () => {
    expect(getDatamyneReportSource(turkeyLead)).toBe('datamyne_turkey');
    expect(getDatamyneReportSource({ id: 'dm-tur-999', country: undefined })).toBe('datamyne_turkey');
    expect(getDatamyneReportSource({ id: 'dm-bra-001', country: 'Brazil' })).toBe('datamyne_brazil');
    expect(getDatamyneReportSource(indiaReferenceLead)).toBe('datamyne');

    const html = renderToString(
      React.createElement(
        ToastProvider,
        null,
        React.createElement(DatamyneDetailDrawer, {
          isOpen: true,
          lead: turkeyLead,
          onClose: vi.fn(),
          onFindDecisionMakers: vi.fn(),
          onGenerateReport: vi.fn(),
        })
      )
    );

    // Weight replaces $0 Traded USD in Bento metric strip
    expect(html).toContain('Weight');
    expect(html).toContain('18.45 MT');
    expect(html).not.toContain('Traded USD');

    // Clickable external corporate website link + Apollo fallback domain
    expect(html).toContain('href="https://www.anadolutextile.com.tr"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('@anadolutextile.com.tr');

    // Linked trade partners chips
    expect(html).toContain('Linked Trade Partners (Buyers / Suppliers)');
    expect(html).toContain('INDO RAMA SYNTHETICS (INDIA) LTD');
    expect(html).toContain('VARDHMAN TEXTILES LTD');
  });

  it('filters Turkey leads in queryTierLeadsLocal & queryTierCountsLocal by linked_partners, website, case-insensitive country, and Turkish city', () => {
    const scoreBreakdown = {
      frequency_score: 15,
      freight_control_score: 10,
      lane_score: 15,
      commodity_score: 10,
      mode_score: 10,
      volume_trend_score: 10,
      recency_score: 10,
      regulated_plant_bonus: 0,
      cluster_bonus: 0,
    };

    const tieredLeads: TieredLead[] = [
      {
        ...turkeyLead,
        segment_status: 'Tier A',
        tier_reason: 'score',
        total_score: 80,
        base_score: 80,
        bonus_points: 0,
        score_breakdown: scoreBreakdown,
      },
      {
        ...turkeySmallWeightLead,
        segment_status: 'Tier B',
        tier_reason: 'score',
        total_score: 55,
        base_score: 55,
        bonus_points: 0,
        score_breakdown: scoreBreakdown,
      },
      {
        ...indiaReferenceLead,
        segment_status: 'Tier A',
        tier_reason: 'score',
        total_score: 82,
        base_score: 82,
        bonus_points: 0,
        score_breakdown: scoreBreakdown,
      },
    ];

    setLoadedTierDataset(tieredLeads);

    const byCountryExact = queryTierLeadsLocal({ countries: ['Turkey'] });
    expect(byCountryExact.items.map((l) => l.id)).toEqual(['dm-tur-00001', 'dm-tur-00002']);

    const byCountryCaseInsensitive = queryTierLeadsLocal({ countries: [' turkey '] });
    expect(byCountryCaseInsensitive.items.map((l) => l.id)).toEqual(['dm-tur-00001', 'dm-tur-00002']);

    const byPartnerSearch = queryTierLeadsLocal({ search: 'VARDHMAN' });
    expect(byPartnerSearch.items.map((l) => l.id)).toEqual(['dm-tur-00001']);

    const byWebsiteSearch = queryTierLeadsLocal({ search: 'egepharma.com.tr' });
    expect(byWebsiteSearch.items.map((l) => l.id)).toEqual(['dm-tur-00002']);

    const byNormalizedCityFilter = queryTierLeadsLocal({ cities: ['ISTANBUL'] });
    expect(byNormalizedCityFilter.items.map((l) => l.id)).toEqual(['dm-tur-00001']);

    const byTurkishCityFilter = queryTierLeadsLocal({ cities: ['İstanbul'] });
    expect(byTurkishCityFilter.items.map((l) => l.id)).toEqual(['dm-tur-00001']);

    const byCitySearch = queryTierLeadsLocal({ search: 'istanbul' });
    expect(byCitySearch.items.map((l) => l.id)).toEqual(['dm-tur-00001']);

    const turkeyCounts = queryTierCountsLocal({ countries: ['turkey'] });
    expect(turkeyCounts.all).toBe(2);
    expect(turkeyCounts.tier_a).toBe(1);
    expect(turkeyCounts.tier_b).toBe(1);

    const partnerCounts = queryTierCountsLocal({ search: 'VARDHMAN' });
    expect(partnerCounts.all).toBe(1);
    expect(partnerCounts.tier_a).toBe(1);
  });
});
