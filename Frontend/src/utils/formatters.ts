/**
 * Formats large counts into human-readable shorthand (e.g., 2500000 -> "2.5m", 48400 -> "48.4k")
 */
export function formatAudienceCount(count?: number | null, fallback = '0'): string {
  if (count === undefined || count === null) return fallback;
  if (count >= 1000000) {
    const val = count / 1000000;
    return val % 1 === 0 ? `${val}m` : `${val.toFixed(2).replace(/\.?0+$/, '')}m`;
  }
  if (count >= 10000) {
    const val = count / 1000;
    return val % 1 === 0 ? `${val}k` : `${val.toFixed(1).replace(/\.?0+$/, '')}k`;
  }
  return count.toLocaleString();
}

/**
 * Formats ISO date string to readable short date (e.g. "Oct 10, 2026")
 */
export function formatDate(dateString?: string): string {
  if (!dateString) return 'Recent';
  try {
    const d = new Date(dateString);
    if (isNaN(d.getTime())) return dateString;
    return d.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    });
  } catch {
    return dateString;
  }
}

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;

/**
 * Formats ISO or YYYY-MM-DD date string to a human readable short date: "16 Aug 2026".
 * Parses YYYY-MM-DD manually to prevent UTC timezone date-shifting across international locales.
 */
export function formatDisplayDate(dateStr?: string | null, fallback = '—'): string {
  if (!dateStr || !dateStr.trim()) return fallback;
  const clean = dateStr.trim();
  try {
    // If exact YYYY-MM-DD, parse parts directly to eliminate timezone jitter
    if (/^\d{4}-\d{2}-\d{2}$/.test(clean)) {
      const [year, month, day] = clean.split('-');
      const mIdx = parseInt(month, 10) - 1;
      return `${parseInt(day, 10)} ${MONTH_NAMES[mIdx] || month} ${year}`;
    }
    const d = new Date(clean);
    if (isNaN(d.getTime())) return clean;
    return d.toLocaleDateString('en-GB', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    });
  } catch {
    return clean;
  }
}

/**
 * Short date formatter alias compatible with CRM Lead Tracker components.
 */
export function formatShortDate(dateStr?: string | null): string {
  return formatDisplayDate(dateStr, '—');
}

/**
 * Formats ISO timestamp to Indian English formatted date and time: "16 Aug 2026, 02:30 pm".
 */
export function formatDateTime(isoString?: string | null, fallback = '—'): string {
  if (!isoString || !isoString.trim()) return fallback;
  const clean = isoString.trim();
  try {
    const d = new Date(clean);
    if (isNaN(d.getTime())) return clean;
    return d.toLocaleString('en-IN', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    });
  } catch {
    return clean;
  }
}

/**
 * Formats ISO timestamp into separate date and time strings for timeline displays.
 */
export function formatTimelineDateTime(isoString?: string | null): { date: string; time: string } {
  if (!isoString || !isoString.trim()) return { date: '—', time: '' };
  const clean = isoString.trim();
  try {
    const d = new Date(clean);
    if (isNaN(d.getTime())) return { date: clean, time: '' };
    const date = d.toLocaleDateString('en-IN', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    });
    const time = d.toLocaleTimeString('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    });
    return { date, time };
  } catch {
    return { date: clean, time: '' };
  }
}

/**
 * Formats cargo weight in kilograms to metric tons (`MT`) when >= 1,000 kg or `kg` otherwise.
 * Returns `'—'` for empty, non-finite, or non-positive values.
 */
export function formatCargoWeight(weightKg?: number | null, decimals = 1): string {
  if (weightKg === undefined || weightKg === null || !Number.isFinite(weightKg) || weightKg <= 0) {
    return '—';
  }
  if (weightKg >= 1000) {
    return `${(weightKg / 1000).toFixed(decimals)} MT`;
  }
  return `${Math.round(weightKg).toLocaleString('en-US')} kg`;
}

/**
 * Formats USD trade values into compact shorthand (e.g. "$1.23M", "$45.6K", "$123").
 * Returns `'—'` for empty, non-finite, or non-positive values.
 */
export function formatCompactUsd(valueUsd?: number | null): string {
  if (valueUsd === undefined || valueUsd === null || !Number.isFinite(valueUsd) || valueUsd <= 0) {
    return '—';
  }
  if (valueUsd >= 1_000_000) {
    return `$${(valueUsd / 1_000_000).toFixed(2)}M`;
  }
  if (valueUsd >= 1_000) {
    return `$${(valueUsd / 1_000).toFixed(1)}K`;
  }
  return `$${valueUsd.toFixed(0)}`;
}

/**
 * Toggles an item in an array immutably.
 * If the item is present, returns an array without it; otherwise returns an array with it appended.
 */
export function toggleArrayItem<T>(list: readonly T[] | T[] | undefined, item: T): T[] {
  const current = list || [];
  return current.includes(item)
    ? current.filter((x) => x !== item)
    : [...current, item];
}
