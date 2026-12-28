import { API_BASE_URL } from '@/config/api';
import { getStoredSession, getAuthHeaders } from '@/services/authService';
import { logger } from '@/utils/logger';
import {
  ApproachEntityType,
  ApproachLogCreatePayload,
  ApproachLogEntry,
  BulkStatusesResponse,
  ConvertToActivePayload,
  EntityApproachHistory,
  FUNNEL_RANKS,
  MANDATORY_NOTE_STATUSES,
  SalesAction,
  SalesStatus,
  UserStatusSummary,
} from '@/types/approachLog';

const APPROACH_STORAGE_KEY_PREFIX = 'jfll_approach_logs_v1';
const OUTBOX_STORAGE_KEY_PREFIX = 'jfll_approach_outbox_v1';
const BULK_APPROACH_STORAGE_KEY_PREFIX = 'jfll_bulk_approach_';
export const MAX_OUTBOX_QUEUE = 200;
export const APPROACH_STATUS_CHANGED_EVENT = 'jfll-approach-status-updated';

function getActiveUserScopeKey(): string {
  return getStoredSession()?.email?.trim().toLowerCase() || 'anon';
}

function getApproachStorageKey(): string {
  return `${APPROACH_STORAGE_KEY_PREFIX}_${getActiveUserScopeKey()}`;
}

function getOutboxStorageKey(): string {
  return `${OUTBOX_STORAGE_KEY_PREFIX}_${getActiveUserScopeKey()}`;
}

export interface ApproachOutboxItem {
  id: string;
  type: 'log' | 'convert';
  entityType: ApproachEntityType;
  entityId: string;
  payload: ApproachLogCreatePayload | ConvertToActivePayload;
  queuedAt: string;
}

export function getPendingOutbox(): ApproachOutboxItem[] {
  try {
    const raw = localStorage.getItem(getOutboxStorageKey());
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function savePendingOutbox(items: ApproachOutboxItem[]): void {
  try {
    localStorage.setItem(getOutboxStorageKey(), JSON.stringify(items));
  } catch (err) {
    logger.warn('APPROACH_SERVICE', 'Failed to save pending outbox', { error: String(err) });
  }
}

function enqueueOutboxItem(item: Omit<ApproachOutboxItem, 'id' | 'queuedAt'>): void {
  let items = getPendingOutbox();
  const newItem: ApproachOutboxItem = {
    ...item,
    id: `outbox_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
    queuedAt: new Date().toISOString(),
  };
  items.push(newItem);
  if (items.length > MAX_OUTBOX_QUEUE) {
    items = items.slice(-MAX_OUTBOX_QUEUE);
  }
  savePendingOutbox(items);
}

let _isSyncingOutbox = false;

export async function syncPendingApproachOutbox(): Promise<number> {
  if (_isSyncingOutbox) return 0;
  _isSyncingOutbox = true;

  try {
    const items = getPendingOutbox();
    if (items.length === 0) return 0;

    const processedIds = new Set<string>();
    let syncedCount = 0;

    for (const item of items) {
      try {
        let res: Response;
        if (item.type === 'log') {
          res = await fetch(`${API_BASE_URL}/api/v1/approach-logs/${item.entityType}/${encodeURIComponent(item.entityId)}`, {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify(item.payload),
          });
        } else {
          res = await fetch(
            `${API_BASE_URL}/api/v1/approach-logs/${item.entityType}/${encodeURIComponent(item.entityId)}/convert-to-active`,
            {
              method: 'POST',
              headers: getAuthHeaders(),
              body: JSON.stringify(item.payload),
            }
          );
        }

        if (res.ok) {
          syncedCount++;
          processedIds.add(item.id);
          continue;
        }

        // If the server permanently rejected the request with a client error (4xx except 429 rate limit or 408 timeout),
        // discard the item so it doesn't loop infinitely in the outbox queue.
        if (res.status >= 400 && res.status < 500 && res.status !== 429 && res.status !== 408) {
          const errData = await res.json().catch(() => ({}));
          logger.warn('APPROACH_SERVICE', `Discarding permanently rejected offline outbox item ${item.id}`, {
            status: res.status,
            detail: errData.detail || res.statusText,
            item,
          });
          processedIds.add(item.id);
          continue;
        }
      } catch {
        // Network offline or connectivity error: retain item for next sync
      }
    }

    if (processedIds.size > 0) {
      const latestOutbox = getPendingOutbox();
      savePendingOutbox(latestOutbox.filter((item) => !processedIds.has(item.id)));
    }
    if (syncedCount > 0) {
      logger.info('APPROACH_SERVICE', `Successfully synced ${syncedCount} offline approach logs to server.`);
    }
    return syncedCount;
  } finally {
    _isSyncingOutbox = false;
  }
}

if (typeof window !== 'undefined') {
  window.addEventListener('online', () => {
    syncPendingApproachOutbox().catch(() => {});
  });
}

const cachedBulkStatuses: Record<ApproachEntityType, Record<string, SalesStatus>> = {
  datamyne: {},
  jfll_customer: {},
  hot_leads: {},
};

const cachedBulkNotes: Record<ApproachEntityType, Record<string, string>> = {
  datamyne: {},
  jfll_customer: {},
  hot_leads: {},
};

const cachedBulkCompanyStatuses: Record<ApproachEntityType, Record<string, SalesStatus>> = {
  datamyne: {},
  jfll_customer: {},
  hot_leads: {},
};

const cachedBulkCompanyNotes: Record<ApproachEntityType, Record<string, string>> = {
  datamyne: {},
  jfll_customer: {},
  hot_leads: {},
};

const cachedBulkUserStatuses: Record<ApproachEntityType, Record<string, UserStatusSummary[]>> = {
  datamyne: {},
  jfll_customer: {},
  hot_leads: {},
};

const cachedBulkCompanyUserStatuses: Record<ApproachEntityType, Record<string, UserStatusSummary[]>> = {
  datamyne: {},
  jfll_customer: {},
  hot_leads: {},
};

export interface PersistedBulkApproachData {
  statuses: Record<string, SalesStatus>;
  notes: Record<string, string>;
  company_statuses: Record<string, SalesStatus>;
  company_notes: Record<string, string>;
  user_statuses?: Record<string, UserStatusSummary[]>;
  company_user_statuses?: Record<string, UserStatusSummary[]>;
}

export function getBulkApproachStorageKey(entityType: ApproachEntityType): string {
  return `${BULK_APPROACH_STORAGE_KEY_PREFIX}${getActiveUserScopeKey()}_${entityType}`;
}

export function loadPersistedBulkData(
  entityType: ApproachEntityType
): PersistedBulkApproachData | null {
  const key = getBulkApproachStorageKey(entityType);

  // 1. Try sessionStorage
  try {
    if (typeof sessionStorage !== 'undefined' && sessionStorage) {
      const raw = sessionStorage.getItem(key);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          return {
            statuses: parsed.statuses || {},
            notes: parsed.notes || {},
            company_statuses: parsed.company_statuses || {},
            company_notes: parsed.company_notes || {},
          };
        }
      }
    }
  } catch {
    // sessionStorage not available or threw
  }

  // 2. Fallback to localStorage
  try {
    if (typeof localStorage !== 'undefined' && localStorage) {
      const raw = localStorage.getItem(key);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          return {
            statuses: parsed.statuses || {},
            notes: parsed.notes || {},
            company_statuses: parsed.company_statuses || {},
            company_notes: parsed.company_notes || {},
          };
        }
      }
    }
  } catch {
    // localStorage not available or threw
  }

  return null;
}

export function savePersistedBulkData(
  entityType: ApproachEntityType,
  data: Partial<PersistedBulkApproachData>
): void {
  const key = getBulkApproachStorageKey(entityType);
  const payload: PersistedBulkApproachData = {
    statuses: data.statuses || {},
    notes: data.notes || {},
    company_statuses: data.company_statuses || {},
    company_notes: data.company_notes || {},
  };
  const serialized = JSON.stringify(payload);
  let savedInSession = false;

  try {
    if (typeof sessionStorage !== 'undefined' && sessionStorage) {
      sessionStorage.setItem(key, serialized);
      savedInSession = true;
    }
  } catch (err) {
    logger.warn('APPROACH_SERVICE', `Failed to save bulk data to sessionStorage for ${entityType}`, {
      error: String(err),
    });
  }

  if (!savedInSession) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.setItem(key, serialized);
      }
    } catch (err) {
      logger.warn('APPROACH_SERVICE', `Failed to save bulk data to localStorage for ${entityType}`, {
        error: String(err),
      });
    }
  }
}

export function hydrateBulkCaches(): void {
  ensureActiveCacheUserScope();
  const entityTypes: ApproachEntityType[] = ['datamyne', 'jfll_customer', 'hot_leads'];
  for (const entityType of entityTypes) {
    const data = loadPersistedBulkData(entityType);
    if (data) {
      if (data.statuses) {
        cachedBulkStatuses[entityType] = { ...data.statuses, ...cachedBulkStatuses[entityType] };
      }
      if (data.notes) {
        cachedBulkNotes[entityType] = { ...data.notes, ...cachedBulkNotes[entityType] };
      }
      if (data.company_statuses) {
        cachedBulkCompanyStatuses[entityType] = {
          ...data.company_statuses,
          ...cachedBulkCompanyStatuses[entityType],
        };
      }
      if (data.company_notes) {
        cachedBulkCompanyNotes[entityType] = {
          ...data.company_notes,
          ...cachedBulkCompanyNotes[entityType],
        };
      }
    }
  }
}

const _hydratedEntityTypes = new Set<ApproachEntityType>();
let _cachedLocalStore: Record<string, LocalStorageRecord> | null = null;
const MAX_LOCAL_STORE_ENTRIES = 200;
let _activeCacheUserKey: string = getActiveUserScopeKey();

function ensureActiveCacheUserScope(): string {
  const currentKey = getActiveUserScopeKey();
  if (currentKey !== _activeCacheUserKey) {
    clearCachedBulkStatuses();
    _cachedLocalStore = null;
    _activeCacheUserKey = currentKey;
  }
  return currentKey;
}

export function clearCachedBulkStatuses(): void {
  _hydratedEntityTypes.clear();
  cachedBulkStatuses.datamyne = {};
  cachedBulkStatuses.jfll_customer = {};
  cachedBulkStatuses.hot_leads = {};
  cachedBulkNotes.datamyne = {};
  cachedBulkNotes.jfll_customer = {};
  cachedBulkNotes.hot_leads = {};
  cachedBulkCompanyStatuses.datamyne = {};
  cachedBulkCompanyStatuses.jfll_customer = {};
  cachedBulkCompanyStatuses.hot_leads = {};
  cachedBulkCompanyNotes.datamyne = {};
  cachedBulkCompanyNotes.jfll_customer = {};
  cachedBulkCompanyNotes.hot_leads = {};
  cachedBulkUserStatuses.datamyne = {};
  cachedBulkUserStatuses.jfll_customer = {};
  cachedBulkUserStatuses.hot_leads = {};
  cachedBulkCompanyUserStatuses.datamyne = {};
  cachedBulkCompanyUserStatuses.jfll_customer = {};
  cachedBulkCompanyUserStatuses.hot_leads = {};
}

function removeKeysByPrefix(storage: Storage | undefined, prefixes: string[]): void {
  if (!storage) return;
  try {
    const keysToRemove: string[] = [];
    for (let i = 0; i < storage.length; i++) {
      const k = storage.key(i);
      if (k && prefixes.some((prefix) => k.startsWith(prefix))) {
        keysToRemove.push(k);
      }
    }
    for (const k of keysToRemove) {
      storage.removeItem(k);
    }
  } catch {}
}

export function clearApproachLogCaches(purgeStorage: boolean = false): void {
  clearCachedBulkStatuses();
  _cachedLocalStore = null;
  _activeCacheUserKey = getActiveUserScopeKey();
  if (purgeStorage) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.removeItem(getApproachStorageKey());
        localStorage.removeItem(getOutboxStorageKey());
        (['datamyne', 'jfll_customer', 'hot_leads'] as ApproachEntityType[]).forEach((t) => {
          localStorage.removeItem(getBulkApproachStorageKey(t));
        });
        removeKeysByPrefix(localStorage, [
          APPROACH_STORAGE_KEY_PREFIX,
          OUTBOX_STORAGE_KEY_PREFIX,
          BULK_APPROACH_STORAGE_KEY_PREFIX,
        ]);
      }
      if (typeof sessionStorage !== 'undefined' && sessionStorage) {
        (['datamyne', 'jfll_customer', 'hot_leads'] as ApproachEntityType[]).forEach((t) => {
          sessionStorage.removeItem(getBulkApproachStorageKey(t));
        });
        removeKeysByPrefix(sessionStorage, [BULK_APPROACH_STORAGE_KEY_PREFIX]);
      }
    } catch {}
  }
}

// Hydrate bulk caches on module initialization
hydrateBulkCaches();

function ensureBulkCacheHydrated(entityType: ApproachEntityType): void {
  ensureActiveCacheUserScope();
  if (_hydratedEntityTypes.has(entityType)) return;
  _hydratedEntityTypes.add(entityType);

  const data = loadPersistedBulkData(entityType);
  if (data) {
    if (data.statuses) {
      cachedBulkStatuses[entityType] = { ...data.statuses, ...cachedBulkStatuses[entityType] };
    }
    if (data.notes) {
      cachedBulkNotes[entityType] = { ...data.notes, ...cachedBulkNotes[entityType] };
    }
    if (data.company_statuses) {
      cachedBulkCompanyStatuses[entityType] = {
        ...data.company_statuses,
        ...cachedBulkCompanyStatuses[entityType],
      };
    }
    if (data.company_notes) {
      cachedBulkCompanyNotes[entityType] = {
        ...data.company_notes,
        ...cachedBulkCompanyNotes[entityType],
      };
    }
    if (data.user_statuses) {
      cachedBulkUserStatuses[entityType] = {
        ...data.user_statuses,
        ...cachedBulkUserStatuses[entityType],
      };
    }
    if (data.company_user_statuses) {
      cachedBulkCompanyUserStatuses[entityType] = {
        ...data.company_user_statuses,
        ...cachedBulkCompanyUserStatuses[entityType],
      };
    }
  }
}

export function getCachedUserApproachStatuses(
  entityType: ApproachEntityType,
  entityId: string,
  companyName?: string | null
): UserStatusSummary[] {
  ensureBulkCacheHydrated(entityType);
  const byId = cachedBulkUserStatuses[entityType]?.[entityId];
  if (byId && byId.length > 0) return byId;
  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    const byComp = cachedBulkCompanyUserStatuses[entityType]?.[norm];
    if (byComp && byComp.length > 0) return byComp;
  }
  return [];
}

export function getCachedApproachStatus(
  entityType: ApproachEntityType,
  entityId: string,
  companyName?: string | null
): SalesStatus {
  ensureBulkCacheHydrated(entityType);

  if (cachedBulkStatuses[entityType]?.[entityId]) {
    return cachedBulkStatuses[entityType][entityId];
  }
  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    if (cachedBulkCompanyStatuses[entityType]?.[norm]) {
      return cachedBulkCompanyStatuses[entityType][norm];
    }
  }

  const store = getLocalStore();
  const key = `${entityType}:${entityId}`;
  if (store[key]?.current_status) {
    return store[key].current_status;
  }
  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    for (const rec of Object.values(store)) {
      if (rec.entity_type === entityType && rec.logs) {
        for (const log of rec.logs) {
          if ((log as any).company_name?.trim().toLowerCase() === norm) {
            return rec.current_status;
          }
        }
      }
    }
  }
  return 'Not Contacted';
}

/**
 * Retrieves the latest logged sales approach note for an entity from local cache.
 * Returns '—' if no notes exist.
 */
export function getCachedApproachLatestNote(
  entityType: ApproachEntityType,
  entityId: string,
  companyName?: string | null
): string {
  ensureBulkCacheHydrated(entityType);

  if (cachedBulkNotes[entityType]?.[entityId]) {
    return cachedBulkNotes[entityType][entityId];
  }
  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    if (cachedBulkCompanyNotes[entityType]?.[norm]) {
      return cachedBulkCompanyNotes[entityType][norm];
    }
  }

  const store = getLocalStore();
  const key = `${entityType}:${entityId}`;
  const record = store[key];
  if (record?.logs && record.logs.length > 0) {
    for (const log of record.logs) {
      if (log.note && log.note.trim()) {
        return log.note.trim();
      }
    }
  }
  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    for (const rec of Object.values(store)) {
      if (rec.entity_type === entityType && rec.logs) {
        for (const log of rec.logs) {
          if (
            (log as any).company_name?.trim().toLowerCase() === norm &&
            log.note &&
            log.note.trim()
          ) {
            return log.note.trim();
          }
        }
      }
    }
  }
  return '—';
}

/**
 * Fetches the latest approach notes for multiple entities in parallel.
 * Utilizes the local store where available and fetches missing records from the API.
 */
export async function getLatestApproachNotesForEntities(
  entityType: ApproachEntityType,
  entityIds: string[]
): Promise<Record<string, string>> {
  const results: Record<string, string> = {};
  const toFetch: string[] = [];

  const uniqueIds = Array.from(new Set(entityIds));
  for (const id of uniqueIds) {
    const cached = getCachedApproachLatestNote(entityType, id);
    if (cached !== '—') {
      results[id] = cached;
    } else {
      toFetch.push(id);
    }
  }

  if (toFetch.length > 0) {
    // Process uncached lead history queries in bounded batches to respect browser connection pool limits
    const BATCH_SIZE = 8;
    for (let i = 0; i < toFetch.length; i += BATCH_SIZE) {
      const batch = toFetch.slice(i, i + BATCH_SIZE);
      await Promise.allSettled(
        batch.map(async (id) => {
          try {
            const history = await fetchEntityApproachHistory(entityType, id);
            if (history.logs && history.logs.length > 0) {
              for (const log of history.logs) {
                if (log.note && log.note.trim()) {
                  results[id] = log.note.trim();
                  return;
                }
              }
            }
            results[id] = '—';
          } catch {
            results[id] = '—';
          }
        })
      );
    }
  }

  return results;
}

interface LocalStorageRecord {
  entity_type: ApproachEntityType;
  entity_id: string;
  current_status: SalesStatus;
  is_active_converted: boolean;
  converted_at?: string | null;
  conversion_start_date?: string | null;
  logs: ApproachLogEntry[];
}

export function isNetworkError(err: unknown): boolean {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    return true;
  }
  if (!(err instanceof Error)) return false;
  if ((err as any).isHttpError || (err as any).status !== undefined) return false;
  const msg = err.message.toLowerCase();
  return (
    msg === 'offline' ||
    msg.includes('offline') ||
    msg.includes('fetch') ||
    msg.includes('network') ||
    msg.includes('econnrefused') ||
    err.name === 'TypeError'
  );
}

function getLocalStore(): Record<string, LocalStorageRecord> {
  ensureActiveCacheUserScope();
  if (_cachedLocalStore) {
    return _cachedLocalStore;
  }
  try {
    const raw = localStorage.getItem(getApproachStorageKey());
    _cachedLocalStore = raw ? JSON.parse(raw) : {};
    return _cachedLocalStore!;
  } catch (err) {
    logger.warn('APPROACH_SERVICE', 'Failed to read local approach store', { error: String(err) });
    return {};
  }
}

function saveLocalStore(store: Record<string, LocalStorageRecord>): void {
  ensureActiveCacheUserScope();
  const keys = Object.keys(store);
  let targetStore = store;
  if (keys.length > MAX_LOCAL_STORE_ENTRIES) {
    const keepKeys = keys.slice(-MAX_LOCAL_STORE_ENTRIES);
    targetStore = {};
    for (const k of keepKeys) {
      targetStore[k] = store[k];
    }
  }
  _cachedLocalStore = targetStore;
  const storageKey = getApproachStorageKey();
  try {
    localStorage.setItem(storageKey, JSON.stringify(targetStore));
  } catch (err) {
    logger.warn('APPROACH_SERVICE', 'Failed to write local approach store, pruning older entries', { error: String(err) });
    try {
      const prunedKeys = Object.keys(targetStore).slice(-Math.floor(MAX_LOCAL_STORE_ENTRIES / 2));
      const pruned: Record<string, LocalStorageRecord> = {};
      for (const k of prunedKeys) {
        pruned[k] = targetStore[k];
      }
      _cachedLocalStore = pruned;
      localStorage.setItem(storageKey, JSON.stringify(pruned));
    } catch {}
  }
}

function notifyApproachStatusUpdated(
  entityType: ApproachEntityType,
  entityId: string,
  newStatus: SalesStatus,
  isActiveConverted: boolean = false,
  companyName?: string | null,
  note?: string | null
): void {
  ensureActiveCacheUserScope();
  if (!cachedBulkStatuses[entityType]) {
    cachedBulkStatuses[entityType] = {};
  }
  cachedBulkStatuses[entityType][entityId] = newStatus;

  if (note && note.trim()) {
    if (!cachedBulkNotes[entityType]) {
      cachedBulkNotes[entityType] = {};
    }
    cachedBulkNotes[entityType][entityId] = note.trim();
  }

  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    if (!cachedBulkCompanyStatuses[entityType]) {
      cachedBulkCompanyStatuses[entityType] = {};
    }
    cachedBulkCompanyStatuses[entityType][norm] = newStatus;
    if (note && note.trim()) {
      if (!cachedBulkCompanyNotes[entityType]) {
        cachedBulkCompanyNotes[entityType] = {};
      }
      cachedBulkCompanyNotes[entityType][norm] = note.trim();
    }
  }

  // Persist the updated maps into storage so other views or reloads retain the company statuses and notes
  savePersistedBulkData(entityType, {
    statuses: cachedBulkStatuses[entityType],
    notes: cachedBulkNotes[entityType],
    company_statuses: cachedBulkCompanyStatuses[entityType],
    company_notes: cachedBulkCompanyNotes[entityType],
  });

  if (typeof window !== 'undefined') {
    const event = new CustomEvent(APPROACH_STATUS_CHANGED_EVENT, {
      detail: { entityType, entityId, newStatus, isActiveConverted, companyName, note },
    });
    window.dispatchEvent(event);

    // Also dispatch Lead Tracker updated event so Lead Status view auto-refreshes
    window.dispatchEvent(
      new CustomEvent('jfll-tracker-lead-updated', {
        detail: { entityType, entityId, companyName, newStatus },
      })
    );
  }
}

export async function fetchEntityApproachHistory(
  entityType: ApproachEntityType,
  entityId: string,
  companyName?: string | null
): Promise<EntityApproachHistory> {
  try {
    let url = `${API_BASE_URL}/api/v1/approach-logs/${entityType}/${encodeURIComponent(entityId)}`;
    if (companyName && companyName.trim()) {
      url += `?company_name=${encodeURIComponent(companyName.trim())}`;
    }
    const res = await fetch(url, {
      method: 'GET',
      headers: getAuthHeaders(),
    });

    if (res.ok) {
      const data: EntityApproachHistory = await res.json();
      // Cache locally
      const store = getLocalStore();
      store[`${entityType}:${entityId}`] = data;
      saveLocalStore(store);
      return data;
    }
  } catch (err) {
    logger.warn('APPROACH_SERVICE', 'API unreachable, checking local cache for approach history', { error: String(err) });
  }

  // Local fallback
  const store = getLocalStore();
  const cached = store[`${entityType}:${entityId}`];
  if (cached) {
    return cached;
  }
  if (companyName && companyName.trim()) {
    const norm = companyName.trim().toLowerCase();
    for (const rec of Object.values(store)) {
      if (rec.entity_type === entityType && rec.logs) {
        for (const log of rec.logs) {
          if ((log as any).company_name?.trim().toLowerCase() === norm) {
            return rec;
          }
        }
      }
    }
  }

  return {
    entity_type: entityType,
    entity_id: entityId,
    current_status: 'Not Contacted',
    is_active_converted: false,
    logs: [],
  };
}

export async function logApproachActivity(
  entityType: ApproachEntityType,
  entityId: string,
  payload: ApproachLogCreatePayload
): Promise<EntityApproachHistory> {
  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/approach-logs/${entityType}/${encodeURIComponent(entityId)}`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    });

    if (res.ok) {
      const data: EntityApproachHistory = await res.json();
      const store = getLocalStore();
      store[`${entityType}:${entityId}`] = data;
      saveLocalStore(store);

      notifyApproachStatusUpdated(
        entityType,
        entityId,
        data.current_status,
        data.is_active_converted,
        payload.company_name,
        payload.note
      );
      return data;
    }

    const errJson = await res.json().catch(() => ({}));
    const detail =
      (typeof errJson?.detail === 'string' ? errJson.detail : null) ||
      (Array.isArray(errJson?.detail) ? errJson.detail.map((e: unknown) => (typeof e === 'object' && e && 'msg' in e ? String((e as { msg: unknown }).msg) : JSON.stringify(e))).join(', ') : null) ||
      errJson?.message ||
      res.statusText ||
      'Failed to log approach activity.';
    const httpErr = new Error(detail);
    (httpErr as any).status = res.status;
    (httpErr as any).isHttpError = true;
    throw httpErr;
  } catch (err: unknown) {
    if (err instanceof Error) {
      if ((err as any).isHttpError || !isNetworkError(err)) {
        throw err;
      }
    } else {
      throw err;
    }

    // Local fallback for offline/isolated mock environments
    logger.warn('APPROACH_SERVICE', 'Operating in offline mode for approach log', { error: String(err) });
    const store = getLocalStore();
    const key = `${entityType}:${entityId}`;
    const entity = store[key] || {
      entity_type: entityType,
      entity_id: entityId,
      current_status: 'Not Contacted',
      is_active_converted: false,
      logs: [],
    };

    const currentStatus = entity.current_status;
    const targetStatus = payload.status;
    const currentRank = FUNNEL_RANKS[currentStatus] ?? 0;
    const targetRank = FUNNEL_RANKS[targetStatus] ?? 0;

    if (targetRank < currentRank && (!payload.note || !payload.note.trim())) {
      throw new Error(`Moving status backward from '${currentStatus}' to '${targetStatus}' requires an explanatory note.`);
    }

    if (MANDATORY_NOTE_STATUSES.has(targetStatus) && (!payload.note || !payload.note.trim())) {
      throw new Error(`Setting status to '${targetStatus}' requires an explanatory note.`);
    }

    const session = getStoredSession();
    const salespersonName = session?.name || 'Sales Coordinator';
    const salespersonEmail = session?.email || 'sales.coordinator@jfll.com';

    const newLog: ApproachLogEntry = {
      id: `log_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
      action: payload.action,
      previous_status: currentStatus,
      status: targetStatus,
      note: payload.note?.trim() || null,
      report_sent_to: payload.report_sent_to?.trim() || null,
      report_sent_branch: payload.report_sent_branch?.trim() || null,
      company_name: payload.company_name,
      salesperson_name: salespersonName,
      salesperson_email: salespersonEmail,
      created_at: new Date().toISOString(),
    };

    entity.current_status = targetStatus;
    entity.logs.unshift(newLog);
    store[key] = entity;
    saveLocalStore(store);

    enqueueOutboxItem({
      type: 'log',
      entityType,
      entityId,
      payload,
    });

    notifyApproachStatusUpdated(
      entityType,
      entityId,
      targetStatus,
      entity.is_active_converted,
      payload.company_name,
      payload.note
    );
    return { ...entity, is_offline_pending: true };
  }
}

export async function convertClientToActive(
  entityType: ApproachEntityType,
  entityId: string,
  payload: ConvertToActivePayload
): Promise<EntityApproachHistory> {
  try {
    const res = await fetch(
      `${API_BASE_URL}/api/v1/approach-logs/${entityType}/${encodeURIComponent(entityId)}/convert-to-active`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      }
    );

    if (res.ok) {
      const data: EntityApproachHistory = await res.json();
      const store = getLocalStore();
      store[`${entityType}:${entityId}`] = data;
      saveLocalStore(store);

      const resolvedCompany = (payload as { company_name?: string }).company_name;
      notifyApproachStatusUpdated(entityType, entityId, 'Converted to Active', true, resolvedCompany, payload.note);
      return data;
    }

    const errJson = await res.json().catch(() => ({}));
    const detail =
      (typeof errJson?.detail === 'string' ? errJson.detail : null) ||
      (Array.isArray(errJson?.detail) ? errJson.detail.map((e: unknown) => (typeof e === 'object' && e && 'msg' in e ? String((e as { msg: unknown }).msg) : JSON.stringify(e))).join(', ') : null) ||
      errJson?.message ||
      res.statusText ||
      'Failed to convert client to active.';
    const httpErr = new Error(detail);
    (httpErr as any).status = res.status;
    (httpErr as any).isHttpError = true;
    throw httpErr;
  } catch (err: unknown) {
    if (err instanceof Error) {
      if ((err as any).isHttpError || !isNetworkError(err)) {
        throw err;
      }
    } else {
      throw err;
    }

    // Local fallback
    logger.warn('APPROACH_SERVICE', 'Operating in offline mode for active conversion', { error: String(err) });
    const store = getLocalStore();
    const key = `${entityType}:${entityId}`;
    const entity = store[key] || {
      entity_type: entityType,
      entity_id: entityId,
      current_status: 'Not Contacted',
      is_active_converted: false,
      logs: [],
    };

    const session = getStoredSession();
    const salespersonName = session?.name || 'Sales Coordinator';
    const salespersonEmail = session?.email || 'sales.coordinator@jfll.com';

    let activationNote = `Converted to Active. Effective start date: ${payload.start_date}.`;
    if (payload.note?.trim()) {
      activationNote += ` Handover Notes: ${payload.note.trim()}`;
    }

    const newLog: ApproachLogEntry = {
      id: `log_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
      action: 'Other' as SalesAction,
      previous_status: entity.current_status,
      status: 'Converted to Active',
      note: activationNote,
      salesperson_name: salespersonName,
      salesperson_email: salespersonEmail,
      created_at: new Date().toISOString(),
    };

    entity.current_status = 'Converted to Active';
    entity.is_active_converted = true;
    entity.conversion_start_date = payload.start_date;
    entity.converted_at = new Date().toISOString();
    entity.logs.unshift(newLog);
    store[key] = entity;
    saveLocalStore(store);

    enqueueOutboxItem({
      type: 'convert',
      entityType,
      entityId,
      payload,
    });

    const resolvedCompany = (payload as { company_name?: string }).company_name;
    notifyApproachStatusUpdated(entityType, entityId, 'Converted to Active', true, resolvedCompany, payload.note);
    return { ...entity, is_offline_pending: true };
  }
}

export async function fetchBulkStatuses(
  entityType: ApproachEntityType
): Promise<Record<string, SalesStatus>> {
  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/approach-logs/bulk-statuses?entity_type=${entityType}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    });

    if (res.ok) {
      ensureActiveCacheUserScope();
      const data: BulkStatusesResponse = await res.json();
      const statusMap = data.statuses || {};
      cachedBulkStatuses[entityType] = { ...statusMap };
      if (data.notes) {
        cachedBulkNotes[entityType] = { ...data.notes };
      }
      if (data.company_statuses) {
        cachedBulkCompanyStatuses[entityType] = { ...data.company_statuses };
      }
      if (data.company_notes) {
        cachedBulkCompanyNotes[entityType] = { ...data.company_notes };
      }
      if (data.user_statuses) {
        cachedBulkUserStatuses[entityType] = { ...data.user_statuses };
      } else {
        cachedBulkUserStatuses[entityType] = {};
      }
      if (data.company_user_statuses) {
        cachedBulkCompanyUserStatuses[entityType] = { ...data.company_user_statuses };
      } else {
        cachedBulkCompanyUserStatuses[entityType] = {};
      }

      // Persist the updated maps into storage so other views or reloads retain the company statuses and notes
      savePersistedBulkData(entityType, {
        statuses: cachedBulkStatuses[entityType],
        notes: cachedBulkNotes[entityType],
        company_statuses: cachedBulkCompanyStatuses[entityType],
        company_notes: cachedBulkCompanyNotes[entityType],
        user_statuses: cachedBulkUserStatuses[entityType],
        company_user_statuses: cachedBulkCompanyUserStatuses[entityType],
      });

      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent(APPROACH_STATUS_CHANGED_EVENT, { detail: { entityType, bulk: true } })
        );
      }
      return statusMap;
    }
  } catch (err) {
    logger.warn('APPROACH_SERVICE', 'API bulk statuses unreachable, falling back to local store', { error: String(err) });
  }

  // Local fallback
  ensureActiveCacheUserScope();
  const storedData = loadPersistedBulkData(entityType);
  const prefix = `${entityType}:`;
  const result: Record<string, SalesStatus> = {
    ...(storedData?.statuses || {}),
    ...(cachedBulkStatuses[entityType] || {}),
  };
  const store = getLocalStore();
  for (const [key, value] of Object.entries(store)) {
    if (key.startsWith(prefix)) {
      const rawId = value.entity_id || key.substring(prefix.length);
      result[rawId] = value.current_status;
    }
  }
  return result;
}
