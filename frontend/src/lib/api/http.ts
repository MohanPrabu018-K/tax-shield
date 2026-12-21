import axios, { AxiosInstance, InternalAxiosRequestConfig } from 'axios';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

/** Deep-normalize API payloads: stringify dates/ids stay as-is; `_id` → `id`. */
export function normalize<T>(value: T): T {
  if (Array.isArray(value)) return value.map(normalize) as unknown as T;
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(obj)) out[k] = normalize(v);
    if (typeof out._id === 'string' && typeof out.id !== 'string') out.id = out._id;
    return out as T;
  }
  return value;
}

export function extractApiError(err: any, fallback: string): string {
  const data = err?.response?.data;
  if (typeof data?.detail === 'string') return data.detail;
  if (typeof data?.error === 'string') return data.error;
  if (data?.detail?.message) return data.detail.message;
  if (data?.error?.message) return data.error.message;
  if (Array.isArray(data?.detail?.errors)) return data.detail.errors.join('; ');
  return fallback;
}

/**
 * Shared Professional-desk HTTP client factory.
 * `redirectOn401: false` preserves the compliance client's original
 * behaviour (errors surface to the page instead of forcing /login).
 */
export function createApiClient(options?: { redirectOn401?: boolean }): AxiosInstance {
  const client = axios.create({
    baseURL: API_URL,
    headers: { 'Content-Type': 'application/json' },
  });

  client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
    if (typeof window !== 'undefined') {
      const token = localStorage.getItem('token');
      if (token) config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  });

  if (options?.redirectOn401 !== false) {
    client.interceptors.response.use(
      (res) => res,
      (error) => {
        if (error.response?.status === 401 && typeof window !== 'undefined') {
          localStorage.removeItem('token');
          window.location.href = '/login';
        }
        return Promise.reject(error);
      }
    );
  }
  return client;
}

/** Default shared client (401 → /login), used by notices/pro/statutory/comms. */
export const apiHttp = createApiClient();
