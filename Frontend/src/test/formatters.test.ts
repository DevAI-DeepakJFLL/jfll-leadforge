import { describe, expect, it } from 'vitest';
import {
  formatAudienceCount,
  formatDate,
  formatDateTime,
  formatDisplayDate,
  formatShortDate,
  formatTimelineDateTime,
  toggleArrayItem,
} from '@/utils/formatters';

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
});
