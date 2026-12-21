export const MAX_CITY_NORM_CACHE = 5000;

const cityNormCache = new Map<string, string>();

/**
 * Normalizes city names by folding Turkish-specific letters and stripping
 * diacritics/accents before converting to uppercase for cross-geographic
 * matching (e.g. SÃO PAULO <-> SAO PAULO, İSTANBUL <-> ISTANBUL, TEKİRDAĞ <-> TEKIRDAG).
 * Results are cached in a bounded Map to prevent unbounded memory growth.
 */
export function normalizeCityString(str: string): string {
  if (!str) return '';
  const cached = cityNormCache.get(str);
  if (cached !== undefined) return cached;

  const turkishFolded = str
    .replace(/İ/g, 'I')
    .replace(/ı/g, 'I')
    .replace(/[Şş]/g, 'S')
    .replace(/[Ğğ]/g, 'G')
    .replace(/[Üü]/g, 'U')
    .replace(/[Öö]/g, 'O')
    .replace(/[Çç]/g, 'C');

  const normalized = turkishFolded
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .trim()
    .toUpperCase();

  if (cityNormCache.size >= MAX_CITY_NORM_CACHE) {
    const oldestKey = cityNormCache.keys().next().value;
    if (oldestKey !== undefined) {
      cityNormCache.delete(oldestKey);
    }
  }
  cityNormCache.set(str, normalized);
  return normalized;
}

export function getCityNormCacheSize(): number {
  return cityNormCache.size;
}

export function clearCityNormCache(): void {
  cityNormCache.clear();
}

const CITY_ALIAS_MAP: Record<string, readonly string[]> = {
  BENGALURU: ['BENGALURU', 'BANGALORE'],
  BANGALORE: ['BANGALORE', 'BENGALURU'],
  'NEW DELHI': ['NEW DELHI', 'DELHI'],
  DELHI: ['DELHI', 'NEW DELHI'],
};

/** Expand normalized city names with known hub aliases (e.g. BENGALURU <-> BANGALORE). */
export function expandCityAliases(cities: string[]): string[] {
  const expanded: string[] = [];
  for (const raw of cities) {
    const norm = normalizeCityString(raw);
    if (!norm) continue;
    const aliases = CITY_ALIAS_MAP[norm];
    if (aliases) {
      expanded.push(...aliases);
    } else {
      expanded.push(norm);
    }
  }
  return Array.from(new Set(expanded));
}

const PLACEHOLDER_DIRECTORS = new Set([
  'corporate (corporate)',
  'corporate',
  'nan (nan)',
  'nan',
  'n/a',
  'n?a',
  'none',
  '-',
]);

/** Return true only when directors contains a real name rather than an ETL placeholder. */
export function isRealDirector(directors?: string | null): boolean {
  const clean = (directors || '').trim();
  return clean.length > 0 && !PLACEHOLDER_DIRECTORS.has(clean.toLowerCase());
}
