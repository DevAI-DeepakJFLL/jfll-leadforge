import { useState, useRef, useEffect, useCallback } from 'react';

export interface UseActionBarSearchOptions {
  /** Debounce delay in ms before calling onSearchChange (default: 300). */
  debounceMs?: number;
  /** Enable global ⌘K / Ctrl+K shortcut to focus the search input (default: true). */
  enableShortcut?: boolean;
}

/**
 * Shared search input state, debounce, clear handler, and optional ⌘K/Ctrl+K shortcut
 * for table ActionBar components.
 */
export function useActionBarSearch(
  searchQuery: string,
  onSearchChange?: (query: string) => void,
  options: UseActionBarSearchOptions = {}
) {
  const { debounceMs = 300, enableShortcut = true } = options;
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [localQuery, setLocalQuery] = useState(searchQuery);
  const lastEmittedRef = useRef(searchQuery);

  // Sync external prop changes (e.g. from filter chips or clear all)
  useEffect(() => {
    if (searchQuery !== lastEmittedRef.current) {
      lastEmittedRef.current = searchQuery;
      setLocalQuery(searchQuery);
    }
  }, [searchQuery]);

  // Debounce user typing
  useEffect(() => {
    if (localQuery === lastEmittedRef.current) return;
    const timer = setTimeout(() => {
      lastEmittedRef.current = localQuery;
      onSearchChange?.(localQuery);
    }, debounceMs);
    return () => clearTimeout(timer);
  }, [localQuery, onSearchChange, debounceMs]);

  const handleClear = useCallback(() => {
    setLocalQuery('');
    lastEmittedRef.current = '';
    onSearchChange?.('');
    searchInputRef.current?.focus();
  }, [onSearchChange]);

  // Global ⌘K / Ctrl+K keyboard shortcut to focus search input
  useEffect(() => {
    if (!enableShortcut || !onSearchChange) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [enableShortcut, onSearchChange]);

  return {
    searchInputRef,
    localQuery,
    setLocalQuery,
    handleClear,
  };
}
