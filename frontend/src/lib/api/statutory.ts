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

const http: AxiosInstance = axios.create({
  baseURL: API_URL,
  headers: { 'Content-Type': 'application/json' },
});

http.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (typeof window !== 'undefined') {
    const token = localStorage.getItem('token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

http.interceptors.response.use(
  (res) => res,
  (error) => {
    if (error.response?.status === 401 && typeof window !== 'undefined') {
      localStorage.removeItem('token');
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

export type StatutoryExportType =
  | 'ITR_JSON'
  | 'TDS_FVU'
  | 'GSTR1_JSON'
  | 'GSTR3B_JSON'
  | 'GSTR9_SUMMARY'
  | 'GSTR9C_RECON'
  | 'FORM_3CD_WORKPAPER';

export interface StatutoryValidationError {
  field: string;
  code: string;
  message: string;
}

export interface StatutoryExportRecord {
  id: string;
  organization_id?: string;
  client_id?: string;
  client_name?: string;
  export_type: StatutoryExportType;
  financial_year: string;
  tax_period: string;
  schema_version: string;
  file_format: 'json' | 'txt';
  validation_passed: boolean;
  validation_status: 'VALIDATED_DRAFT_ONLY' | 'VALIDATION_FAILED';
  validation_errors: StatutoryValidationError[];
  source_refs: Record<string, unknown>;
  payload?: Record<string, unknown>;
  disclaimer: string;
  created_at: string;
}

export interface GenerateStatutoryRequest {
  export_type: StatutoryExportType;
  client_id?: string;
  financial_year?: string;
  tax_period?: string;
  data?: Record<string, unknown>;
}

export interface SendCommsPayload {
  client_id?: string;
  channel: 'email' | 'whatsapp';
  recipient: string;
  template_key?: string;
  subject?: string;
  body: string;
  related_entity?: { type: string; id: string };
}

export const statutoryApi = {
  async generate(payload: GenerateStatutoryRequest): Promise<StatutoryExportRecord> {
    const res = await http.post('/practice/statutory/generate', payload);
    return normalize(res.data);
  },

  async listHistory(params?: {
    client_id?: string;
    financial_year?: string;
    tax_period?: string;
    export_type?: StatutoryExportType;
    skip?: number;
    limit?: number;
  }): Promise<{ items: StatutoryExportRecord[]; count: number }> {
    const res = await http.get('/practice/statutory/history', { params });
    return normalize(res.data);
  },

  async getExport(exportId: string): Promise<StatutoryExportRecord> {
    const res = await http.get(`/practice/statutory/${exportId}`);
    return normalize(res.data);
  },

  async downloadFile(exportId: string, fallbackName: string): Promise<void> {
    const res = await http.get(`/practice/statutory/${exportId}/download`, {
      responseType: 'blob',
    });
    const disposition = (res.headers['content-disposition'] as string | undefined) || '';
    const match = disposition.match(/filename="?([^"]+)"?/);
    const filename = match ? match[1] : fallbackName;
    const url = window.URL.createObjectURL(res.data);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  async sendReminder(payload: SendCommsPayload): Promise<Record<string, unknown>> {
    const res = await http.post('/practice/comms/send', payload);
    return normalize(res.data);
  },

  async getAnomalies(): Promise<{ flags: Array<{ type: string; ref: string; detail: string }>; count: number }> {
    const res = await http.get('/intel/anomalies');
    return normalize(res.data);
  },

  async getTdsRecords(): Promise<Array<Record<string, unknown>>> {
    const res = await http.get('/tds-records');
    return normalize(res.data);
  },

  async getTdsSummary(): Promise<{ payable: number; paid: number; count: number }> {
    const res = await http.get('/tds/summary');
    return normalize(res.data);
  },

  async getTdsSections(): Promise<{
    sections: Array<{ code: string; label: string; rate: number; threshold: number; payees: string[] }>;
  }> {
    const res = await http.get('/tds/sections');
    return normalize(res.data);
  },

  async getTaxReconciliation(): Promise<{
    internal_total: number;
    ais_total: number;
    income_difference: number;
    tds_internal: number;
    tds_26as: number;
    tds_difference: number;
    tds_status: string;
    items: Array<Record<string, unknown>>;
    matched: number;
    mismatched: number;
    missing: number;
    score: number;
    status: string;
  }> {
    const res = await http.get('/reconciliation');
    return normalize(res.data);
  },

  async getTaxDetail(regime: 'old' | 'new' = 'new'): Promise<Record<string, unknown>> {
    const res = await http.get('/tax-detail', { params: { regime } });
    return normalize(res.data);
  },
};
