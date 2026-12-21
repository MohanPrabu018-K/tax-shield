import axios from 'axios';
import { api } from '@/lib/api';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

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

function authHeaders(): Record<string, string> {
  const token =
    api.getToken() || (typeof window !== 'undefined' ? localStorage.getItem('token') : null);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export interface MigrationRowError {
  row?: number;
  name?: string;
  field: string;
  code: string;
  message: string;
}

export interface MigrationPreviewRow {
  row: number;
  status: 'VALID' | 'DUPLICATE' | 'ERROR';
  is_valid: boolean;
  is_duplicate: boolean;
  duplicate_reasons: string[];
  errors: MigrationRowError[];
  client: {
    name: string;
    client_code: string;
    entity_type: string;
    pan: string;
    gstin: string;
    tan: string;
    cin_llpin: string;
    email: string;
    phone: string;
    state: string;
    services: string[];
    advance_tax_applicable: boolean;
    roc_applicable: boolean;
  };
}

export interface MigrationPreviewResponse {
  job_id: string;
  status: string;
  filename: string;
  file_type: 'csv' | 'xlsx';
  canonical_headers: string[];
  detected_headers: string[];
  field_mapping: Record<string, string>;
  total_rows: number;
  valid_rows: number;
  duplicate_rows: number;
  error_rows: number;
  errors: MigrationRowError[];
  rows: MigrationPreviewRow[];
}

export interface MigrationConfirmResponse {
  job_id: string;
  status: string;
  filename: string;
  file_type: 'csv' | 'xlsx';
  total_rows: number;
  created_count: number;
  skipped_duplicates: number;
  error_count: number;
  created_client_ids: string[];
  errors: MigrationRowError[];
}

export interface MigrationJob {
  id: string;
  filename: string;
  file_type: 'csv' | 'xlsx';
  status: 'PREVIEWED' | 'CONFIRMED' | 'FAILED';
  total_rows: number;
  valid_rows?: number;
  duplicate_rows?: number;
  error_rows?: number;
  created_count: number;
  skipped_duplicates: number;
  error_count: number;
  errors: MigrationRowError[];
  created_client_ids: string[];
  created_at: string;
  confirmed_at?: string;
}

export const migrationApi = {
  async downloadTemplate(format: 'csv' | 'xlsx'): Promise<Blob> {
    const res = await axios.get(`${API_BASE}/practice/migration/template`, {
      params: { format },
      headers: authHeaders(),
      responseType: 'blob',
    });
    return res.data;
  },

  async previewFile(
    file: File,
    fieldMapping?: Record<string, string>
  ): Promise<MigrationPreviewResponse> {
    const formData = new FormData();
    formData.append('file', file);
    if (fieldMapping && Object.keys(fieldMapping).length > 0) {
      formData.append('field_mapping', JSON.stringify(fieldMapping));
    }
    const res = await axios.post(`${API_BASE}/practice/migration/preview`, formData, {
      headers: {
        ...authHeaders(),
        'Content-Type': 'multipart/form-data',
      },
    });
    return normalize(res.data);
  },

  async previewPayload(payload: {
    job_id?: string;
    csv_text?: string;
    rows?: Record<string, unknown>[];
    filename?: string;
    field_mapping?: Record<string, string>;
  }): Promise<MigrationPreviewResponse> {
    const res = await axios.post(`${API_BASE}/practice/migration/preview`, payload, {
      headers: authHeaders(),
    });
    return normalize(res.data);
  },

  async confirm(payload: {
    job_id: string;
    duplicate_policy?: 'error' | 'skip';
    skip_duplicates?: boolean;
    field_mapping?: Record<string, string>;
  }): Promise<MigrationConfirmResponse> {
    const res = await axios.post(`${API_BASE}/practice/migration/confirm`, payload, {
      headers: authHeaders(),
    });
    return normalize(res.data);
  },

  async listJobs(): Promise<{ jobs: MigrationJob[] }> {
    const res = await axios.get(`${API_BASE}/practice/migration/jobs`, {
      headers: authHeaders(),
    });
    return normalize(res.data);
  },
};
