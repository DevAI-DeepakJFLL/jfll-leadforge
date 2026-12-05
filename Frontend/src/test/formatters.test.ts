import { describe, expect, it } from 'vitest';
import {
  formatAudienceCount,
  formatCargoWeight,
  formatCompactUsd,
  formatDate,
  formatDateTime,
  formatDisplayDate,
  formatShortDate,
  formatTimelineDateTime,
  toggleArrayItem,
} from '@/utils/formatters';
import { extractDomainFromWebsite } from '@/utils/apolloUtils';

describe('formatters utility suite', () => {
  describe('formatAudienceCount', () => {
    it('returns fallback for null or undefined counts', () => {
      expect(formatAudienceCount(undefined)).toBe('0');
      expect(formatAudienceCount(null, 'N/A')).toBe('N/A');
    });

    it('formats millions with shorthand suffix', () => {
      expect(formatAudienceCount(2000000)).toBe('2m');
      expect(formatAudienceCount(2500000)).toBe('2.5m');
      expect(formatAudienceCount(2550000)).toBe('2.55m');
    });

    it('formats thousands with shorthand suffix', () => {
      expect(formatAudienceCount(10000)).toBe('10k');
      expect(formatAudienceCount(48400)).toBe('48.4k');
      expect(formatAudienceCount(120000)).toBe('120k');
    });

    it('formats numbers below 10k with commas', () => {
      expect(formatAudienceCount(9999)).toBe('9,999');
      expect(formatAudienceCount(500)).toBe('500');
      expect(formatAudienceCount(0)).toBe('0');
    });
  });

  describe('formatDate', () => {
    it('returns Recent when date string is missing or empty', () => {
      expect(formatDate(undefined)).toBe('Recent');
      expect(formatDate('')).toBe('Recent');
    });

    it('formats valid ISO strings into US short date', () => {
      const formatted = formatDate('2026-10-15T12:00:00Z');
      expect(formatted).toMatch(/Oct 15, 2026/);
    });

    it('gracefully returns invalid date strings', () => {
      expect(formatDate('invalid-date')).toBe('invalid-date');
    });
  });

  describe('formatDisplayDate & formatShortDate', () => {
    it('handles empty and null values with fallback', () => {
      expect(formatDisplayDate(null)).toBe('—');
      expect(formatDisplayDate(undefined)).toBe('—');
      expect(formatDisplayDate('')).toBe('—');
      expect(formatDisplayDate('   ')).toBe('—');
      expect(formatDisplayDate(null, 'Unknown')).toBe('Unknown');
      expect(formatShortDate(null)).toBe('—');
    });

    it('formats YYYY-MM-DD directly without timezone jitter', () => {
      expect(formatDisplayDate('2026-08-16')).toBe('16 Aug 2026');
      expect(formatShortDate('2026-01-05')).toBe('5 Jan 2026');
      expect(formatDisplayDate('2025-12-31')).toBe('31 Dec 2025');
    });

    it('formats ISO timestamps into human readable British/international format', () => {
      const res = formatDisplayDate('2026-08-16T10:30:00Z');
      expect(res).toMatch(/16 Aug 2026/);
    });

    it('returns raw string if not parseable', () => {
      expect(formatDisplayDate('not-a-valid-date')).toBe('not-a-valid-date');
    });
  });

  describe('formatDateTime', () => {
    it('handles empty and null values with fallback', () => {
      expect(formatDateTime(null)).toBe('—');
      expect(formatDateTime(undefined)).toBe('—');
      expect(formatDateTime('')).toBe('—');
      expect(formatDateTime(null, 'No timestamp')).toBe('No timestamp');
    });

    it('formats valid ISO timestamp with time and AM/PM', () => {
      const res = formatDateTime('2026-08-16T14:30:00Z');
      expect(res).toMatch(/16 Aug 2026/);
      // Contains time component
      expect(res.toLowerCase()).toMatch(/am|pm/);
    });

    it('returns raw string if not parseable', () => {
      expect(formatDateTime('invalid-time')).toBe('invalid-time');
    });
  });

  describe('formatTimelineDateTime', () => {
    it('handles empty and null values gracefully', () => {
      expect(formatTimelineDateTime(null)).toEqual({ date: '—', time: '' });
      expect(formatTimelineDateTime(undefined)).toEqual({ date: '—', time: '' });
      expect(formatTimelineDateTime('')).toEqual({ date: '—', time: '' });
    });

    it('splits date and time cleanly for valid timestamps', () => {
      const { date, time } = formatTimelineDateTime('2026-08-16T14:30:00Z');
      expect(date).toMatch(/16 Aug 2026/);
      expect(time.toLowerCase()).toMatch(/am|pm/);
    });

    it('returns input as date with empty time if invalid', () => {
      expect(formatTimelineDateTime('invalid-timestamp')).toEqual({
        date: 'invalid-timestamp',
        time: '',
      });
    });
  });

  describe('toggleArrayItem', () => {
    it('adds item when not present', () => {
      expect(toggleArrayItem(['apple', 'banana'], 'cherry')).toEqual(['apple', 'banana', 'cherry']);
      expect(toggleArrayItem(undefined, 'apple')).toEqual(['apple']);
    });

    it('removes item when present', () => {
      expect(toggleArrayItem(['apple', 'banana', 'cherry'], 'banana')).toEqual(['apple', 'cherry']);
    });
  });

  describe('formatCargoWeight', () => {
    it('returns em-dash for empty, non-finite, or non-positive weights', () => {
      expect(formatCargoWeight(undefined)).toBe('—');
      expect(formatCargoWeight(null)).toBe('—');
      expect(formatCargoWeight(0)).toBe('—');
      expect(formatCargoWeight(-50)).toBe('—');
      expect(formatCargoWeight(Number.NaN)).toBe('—');
    });

    it('formats weights below 1000 kg in rounded kg', () => {
      expect(formatCargoWeight(450)).toBe('450 kg');
      expect(formatCargoWeight(999)).toBe('999 kg');
    });

    it('formats weights >= 1000 kg in MT with configurable decimal precision', () => {
      expect(formatCargoWeight(1000)).toBe('1.0 MT');
      expect(formatCargoWeight(18450)).toBe('18.4 MT');
      expect(formatCargoWeight(18450, 2)).toBe('18.45 MT');
      expect(formatCargoWeight(12500, 2)).toBe('12.50 MT');
    });
  });

  describe('formatCompactUsd', () => {
    it('returns em-dash for empty, non-finite, or non-positive values', () => {
      expect(formatCompactUsd(undefined)).toBe('—');
      expect(formatCompactUsd(null)).toBe('—');
      expect(formatCompactUsd(0)).toBe('—');
      expect(formatCompactUsd(-100)).toBe('—');
      expect(formatCompactUsd(Number.NaN)).toBe('—');
    });

    it('formats values in dollars, thousands, and millions', () => {
      expect(formatCompactUsd(123)).toBe('$123');
      expect(formatCompactUsd(45600)).toBe('$45.6K');
      expect(formatCompactUsd(215000)).toBe('$215.0K');
      expect(formatCompactUsd(1234567)).toBe('$1.23M');
    });
  });

  describe('extractDomainFromWebsite', () => {
    it('normalizes valid URLs and strips protocol, www, path, and port', () => {
      expect(extractDomainFromWebsite('https://www.anadolutextile.com.tr')).toBe('anadolutextile.com.tr');
      expect(extractDomainFromWebsite('http://WWW.Example.COM/about?ref=1#top')).toBe('example.com');
      expect(extractDomainFromWebsite('egepharma.com.tr/products')).toBe('egepharma.com.tr');
      expect(extractDomainFromWebsite('https://sub.domain.co.uk:8443/path')).toBe('sub.domain.co.uk');
    });

    it('returns empty string for empty, unsafe, or invalid URLs', () => {
      expect(extractDomainFromWebsite(undefined)).toBe('');
      expect(extractDomainFromWebsite(null)).toBe('');
      expect(extractDomainFromWebsite('')).toBe('');
      expect(extractDomainFromWebsite('   ')).toBe('');
      expect(extractDomainFromWebsite('javascript:alert(1)')).toBe('');
      expect(extractDomainFromWebsite('data:text/html,hi')).toBe('');
      expect(extractDomainFromWebsite('localhost')).toBe('');
    });
  });
});
