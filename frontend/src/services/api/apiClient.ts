/**
 * Insurixx API Client
 * Centralized fetch handler with health probing, structured errors, and offline fallback.
 */

const API_BASE_URL = ''; // Relative URL leverages Vite proxy in dev, direct in prod
const SESSION_KEY = 'insurix_session';

function clientSessionId(): string {
  try {
    const existing = sessionStorage.getItem(SESSION_KEY);
    if (existing && /^[A-Za-z0-9_-]{16,64}$/.test(existing)) {
      return existing;
    }
    const created = (crypto.randomUUID?.() || `${Date.now()}${Math.random()}`).replace(/-/g, '').slice(0, 32);
    sessionStorage.setItem(SESSION_KEY, created);
    return created;
  } catch {
    return '';
  }
}

export interface ApiError {
  status: number;
  message: string;
  detail?: any;
}

let isBackendLive: boolean | null = null;

export async function probeBackendHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE_URL}/health`, {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
      credentials: 'include',
      signal: AbortSignal.timeout(2000),
    });
    isBackendLive = res.ok;
    return isBackendLive;
  } catch (e) {
    isBackendLive = false;
    return false;
  }
}

export function getCachedBackendStatus(): boolean | null {
  return isBackendLive;
}

export async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }
  const sessionId = clientSessionId();
  if (sessionId && !headers.has('x-session-id')) {
    headers.set('x-session-id', sessionId);
  }

  // Auto-inject JSON Content-Type if body is object and not FormData
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
    credentials: options.credentials ?? 'include',
  });

  if (!res.ok) {
    let errorDetail: any;
    try {
      errorDetail = await res.json();
    } catch {
      errorDetail = await res.text();
    }
    const err: ApiError = {
      status: res.status,
      message: errorDetail?.error?.message || errorDetail?.detail || errorDetail?.message || `HTTP ${res.status}: Request failed`,
      detail: errorDetail,
    };
    throw err;
  }

  if (res.status === 204) {
    return null as unknown as T;
  }

  return res.json() as Promise<T>;
}
