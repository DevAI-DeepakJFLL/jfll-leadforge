/**
 * Shared HTTP error parsing, offline detection, and user-scoped storage helpers.
 */

export function isOfflineNetworkError(err: unknown): boolean {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    return true;
  }
  if (err instanceof Error) {
    if ((err as { isHttpError?: boolean; status?: number }).isHttpError || (err as { status?: number }).status !== undefined) {
      return false;
    }
    const msg = err.message.toLowerCase();
    if (
      err.name === 'TypeError' ||
      msg === 'offline' ||
      msg.includes('offline') ||
      msg.includes('failed to fetch') ||
      msg.includes('networkerror') ||
      msg.includes('load failed') ||
      msg.includes('econnrefused')
    ) {
      return true;
    }
  }
  return false;
}

export async function extractResponseErrorDetail(response: Response, fallbackMessage: string): Promise<string> {
  try {
    const data = await response.json();
    if (data) {
      if (typeof data.detail === 'string') return data.detail;
      if (Array.isArray(data.detail)) {
        return data.detail
          .map((e: unknown) =>
            typeof e === 'object' && e && 'msg' in e ? String((e as { msg: unknown }).msg) : JSON.stringify(e)
          )
          .join(', ');
      }
      if (typeof data.message === 'string') return data.message;
      if (typeof data.error === 'string') return data.error;
    }
  } catch {
    try {
      const text = await response.text();
      if (text && text.trim().length > 0 && text.length < 300) {
        return text.trim();
      }
    } catch {
      // Ignore text extraction failure
    }
  }
  return response.statusText || fallbackMessage;
}

export function createHttpError(status: number, message: string): Error {
  const error = new Error(message) as Error & { status: number; isHttpError: boolean };
  error.status = status;
  error.isHttpError = true;
  return error;
}

/**
 * Returns a localStorage key isolated to the active user email so cached data
 * never leaks across user logins on the same browser.
 */
export function getUserScopedStorageKey(baseKey: string, userEmail?: string | null): string {
  const cleanEmail = (userEmail || '').trim().toLowerCase();
  return cleanEmail ? `${baseKey}:${cleanEmail}` : baseKey;
}
