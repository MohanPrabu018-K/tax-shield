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

export interface TallyLedgerPreview {
  name: string;
  tally_parent: string;
  account_type: string;
  opening_balance: number;
  balance_type: 'debit' | 'credit';
  suggested_coa_code: string;
  suggested_coa_name: string;
}

export interface TallyVoucherError {
  code: string;
  message: string;
  voucher_number?: string;
  ledger_name?: string;
  field?: string;
}

export interface TallyVoucherPreview {
  voucher_type: string;
  original_voucher_type: string;
  voucher_number: string;
  date: string;
  narration: string;
  total_debit: number;
  total_credit: number;
  is_balanced: boolean;
  is_duplicate: boolean;
  voucher_hash: string;
  has_errors: boolean;
  errors: TallyVoucherError[];
  lines: Array<{
    account_code: string;
    account_name: string;
    ledger_name: string;
    debit: number;
    credit: number;
  }>;
}

export interface CoaOption {
  code: string;
  name: string;
  type: string;
}

export interface TallyFormatInfo {
  positioning: string;
  live_sync_claimed: boolean;
  tested_formats: string[];
  supported_voucher_types: string[];
  limitations: string[];
}

export interface TallyPreviewResponse {
  job_id: string;
  status: string;
  client_id: string;
  ledgers_found: number;
  vouchers_found: number;
  valid_vouchers_count: number;
  duplicate_count: number;
  unbalanced_count: number;
  missing_ledgers: string[];
  errors: TallyVoucherError[];
  warnings: string[];
  ledgers: TallyLedgerPreview[];
  vouchers: TallyVoucherPreview[];
  suggested_mappings: Record<string, string>;
  coa_options: CoaOption[];
  trial_balance: Record<string, unknown>;
  reconciliation_summary: Record<string, unknown>;
  format_info: TallyFormatInfo;
}

export interface TallyConfirmResponse {
  job_id: string;
  status: string;
  client_id: string;
  imported_journals_count: number;
  upserted_accounts_count: number;
  skipped_duplicates: number;
  unbalanced_skipped: number;
  missing_ledgers: string[];
  warnings: string[];
  errors: TallyVoucherError[];
  reconciliation_summary: Record<string, unknown>;
  trial_balance: {
    rows: Array<{
      code: string;
      name: string;
      type: string;
      debit: number;
      credit: number;
    }>;
    total_debit: number;
    total_credit: number;
    balanced: boolean;
  };
}

export interface TallyExportResponse {
  job_id: string;
  status: string;
  client_id: string;
  filename: string;
  xml_content: string;
  vouchers_count: number;
  ledgers_count: number;
  trial_balance: Record<string, unknown>;
  format_info: TallyFormatInfo;
}

export interface TallyJob {
  id: string;
  client_id: string;
  direction: 'import' | 'export';
  status: 'PREVIEWED' | 'CONFIRMED' | 'FAILED' | 'ROLLED_BACK';
  ledgers_count: number;
  vouchers_count: number;
  valid_vouchers_count?: number;
  duplicate_count?: number;
  unbalanced_count?: number;
  warnings: string[];
  errors: TallyVoucherError[];
  reconciliation_summary: Record<string, unknown>;
  created_at: string;
  confirmed_at?: string;
  rolled_back_at?: string;
}

export interface TallyReconcileResponse {
  client_id: string;
  client_name: string;
  confirmed_import_jobs_count: number;
  latest_import_job: TallyJob | null;
  reconciliation: {
    tally_vouchers_count: number;
    tally_total_debit: number;
    tally_total_credit: number;
    books_journals_count: number | null;
    books_total_debit: number;
    books_total_credit: number;
    books_balanced: boolean;
    difference_debit: number;
    difference_credit: number;
    reconciled: boolean;
  };
  trial_balance: {
    rows: Array<{
      code: string;
      name: string;
      type: string;
      debit: number;
      credit: number;
    }>;
    total_debit: number;
    total_credit: number;
    balanced: boolean;
  };
  format_info: TallyFormatInfo;
}

export const tallyApi = {
  async preview(payload: {
    client_id: string;
    xml_content: string;
    ledger_mappings?: Record<string, string>;
    voucher_type_mappings?: Record<string, string>;
    strict_ledgers?: boolean;
  }): Promise<TallyPreviewResponse> {
    const res = await axios.post(`${API_BASE}/practice/tally/preview`, payload, {
      headers: authHeaders(),
    });
    return normalize(res.data);
  },

  async confirm(payload: {
    client_id: string;
    job_id?: string;
    xml_content?: string;
    ledger_mappings?: Record<string, string>;
    voucher_type_mappings?: Record<string, string>;
    strict_ledgers?: boolean;
    skip_invalid_vouchers?: boolean;
  }): Promise<TallyConfirmResponse> {
    const res = await axios.post(`${API_BASE}/practice/tally/confirm`, payload, {
      headers: authHeaders(),
    });
    return normalize(res.data);
  },

  async exportXml(payload: {
    client_id: string;
    reverse_ledger_mappings?: Record<string, string>;
    company_name?: string;
    include_masters?: boolean;
  }): Promise<TallyExportResponse> {
    const res = await axios.post(`${API_BASE}/practice/tally/export`, payload, {
      headers: authHeaders(),
    });
    return normalize(res.data);
  },

  async listJobs(client_id?: string): Promise<{ jobs: TallyJob[]; format_info: TallyFormatInfo }> {
    const res = await axios.get(`${API_BASE}/practice/tally/jobs`, {
      params: client_id ? { client_id } : undefined,
      headers: authHeaders(),
    });
    return normalize(res.data);
  },

  async rollbackJob(jobId: string): Promise<{
    job_id: string;
    status: string;
    client_id: string;
    removed_journals_count: number;
    removed_accounts_count: number;
  }> {
    const res = await axios.post(
      `${API_BASE}/practice/tally/jobs/${jobId}/rollback`,
      {},
      { headers: authHeaders() }
    );
    return normalize(res.data);
  },

  async reconcile(client_id: string, job_id?: string): Promise<TallyReconcileResponse> {
    const res = await axios.get(`${API_BASE}/practice/tally/reconcile`, {
      params: job_id ? { client_id, job_id } : { client_id },
      headers: authHeaders(),
    });
    return normalize(res.data);
  },
};
