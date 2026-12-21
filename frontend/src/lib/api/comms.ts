import axios, { AxiosInstance, InternalAxiosRequestConfig } from 'axios';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

function normalize<T>(value: T): T {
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

export type CommsChannel = 'email' | 'whatsapp';

export type CommsLogStatus =
  | 'QUEUED'
  | 'SENT_MOCK'
  | 'DELIVERED_MOCK'
  | 'FAILED'
  | 'OPTED_OUT'
  | 'RETRYING';

export interface CommsTemplate {
  key: string;
  category: string;
  name: string;
  description: string;
  supported_channels: CommsChannel[];
  required_vars: string[];
  default_vars: Record<string, string>;
  email_subject: string;
  email_body: string;
  whatsapp_body: string;
}

export interface TemplatesResponse {
  mode: string;
  banner: string;
  channels: CommsChannel[];
  templates: CommsTemplate[];
}

export interface CommunicationLog {
  id: string;
  organization_id?: string;
  client_id: string;
  client_name?: string;
  user_id?: string;
  channel: CommsChannel;
  provider: string;
  template_key?: string | null;
  recipient: string;
  subject?: string;
  body_preview?: string;
  body?: string;
  status: CommsLogStatus;
  attempts: number;
  consent_verified: boolean;
  provider_message_id?: string | null;
  error_message?: string | null;
  related_entity?: Record<string, unknown>;
  mock?: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface CommunicationPreferences {
  id?: string;
  organization_id?: string;
  client_id: string;
  email_opt_in: boolean;
  whatsapp_opt_in: boolean;
  opted_out_channels: string[];
  updated_by?: string | null;
  updated_at?: string | null;
}

export interface SendCommunicationPayload {
  client_id: string;
  channel: CommsChannel;
  recipient?: string;
  template_key?: string;
  subject?: string;
  body?: string;
  context?: Record<string, unknown>;
  related_entity?: Record<string, unknown>;
}

export interface DispatchNoticeRemindersResponse {
  within_days: number;
  channel: CommsChannel;
  total_reminders: number;
  dispatched_count: number;
  sent_count: number;
  opted_out_count: number;
  failed_count: number;
  skipped_count: number;
  logs: CommunicationLog[];
  skipped: Array<{
    notice_id?: string;
    client_id?: string;
    client_name?: string;
    reason?: string;
  }>;
  mock_banner: string;
}

const client: AxiosInstance = axios.create({
  baseURL: API_URL,
  headers: { 'Content-Type': 'application/json' },
});

client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (typeof window !== 'undefined') {
    const token = localStorage.getItem('token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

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

export const commsApi = {
  async getTemplates(): Promise<TemplatesResponse> {
    const res = await client.get('/practice/comms/templates');
    return normalize(res.data);
  },

  async send(payload: SendCommunicationPayload): Promise<CommunicationLog> {
    const res = await client.post('/practice/comms/send', payload);
    return normalize(res.data);
  },

  async dispatchNoticeReminders(payload: {
    within_days?: number;
    channel?: CommsChannel;
    client_id?: string;
  }): Promise<DispatchNoticeRemindersResponse> {
    const res = await client.post('/practice/comms/dispatch-notice-reminders', payload);
    return normalize(res.data);
  },

  async retryLog(logId: string, overrideRecipient?: string): Promise<CommunicationLog> {
    const res = await client.post(`/practice/comms/logs/${logId}/retry`, {
      override_recipient: overrideRecipient?.trim() || undefined,
    });
    return normalize(res.data);
  },

  async getLogs(params?: {
    client_id?: string;
    channel?: string;
    status?: string;
    skip?: number;
    limit?: number;
  }): Promise<CommunicationLog[]> {
    const res = await client.get('/practice/comms/logs', { params });
    return normalize(res.data);
  },

  async getPreferences(clientId: string): Promise<CommunicationPreferences> {
    const res = await client.get(`/practice/comms/preferences/${clientId}`);
    return normalize(res.data);
  },

  async updatePreferences(
    clientId: string,
    payload: {
      email_opt_in?: boolean;
      whatsapp_opt_in?: boolean;
      opted_out_channels?: string[];
    }
  ): Promise<CommunicationPreferences> {
    const res = await client.put(`/practice/comms/preferences/${clientId}`, payload);
    return normalize(res.data);
  },

  async getClients(): Promise<
    Array<{ id: string; name: string; email?: string; phone?: string; contact?: string; pan?: string }>
  > {
    const res = await client.get('/practice/clients');
    return normalize(res.data);
  },
};
