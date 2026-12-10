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
