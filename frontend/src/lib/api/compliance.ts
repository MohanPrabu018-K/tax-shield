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

function createComplianceHttpClient(): AxiosInstance {
  const client = axios.create({
    baseURL: API_URL,
    headers: { 'Content-Type': 'application/json' },
  });

  client.interceptors.request.use(
    (config: InternalAxiosRequestConfig) => {
      if (typeof window !== 'undefined') {
        const token = localStorage.getItem('token');
        if (token) {
          config.headers.Authorization = `Bearer ${token}`;
        }
      }
      return config;
    },
    (error) => Promise.reject(error)
  );

  return client;
}

const http = createComplianceHttpClient();

export type ComplianceDomain = 'GST' | 'TDS' | 'ITR' | 'ADVANCE_TAX' | 'ROC' | 'TAX_AUDIT';
export type RuleValidationStatus = 'DRAFT' | 'TESTED' | 'APPROVED' | 'ACTIVE';

export interface ComplianceRule {
  id: string;
  rule_code: string;
  domain: ComplianceDomain;
  title: string;
  description: string;
  frequency: 'monthly' | 'quarterly' | 'annual' | 'event';
  entity_types: string[];
  registration_required: string;
  due_day?: number | null;
  due_month_offset?: number | null;
  fixed_month?: number | null;
  fixed_day?: number | null;
  fy_year_offset?: number;
  quarter_code?: string | null;
  installment_pct?: number | null;
  effective_from: string;
  effective_until: string;
  version: number;
  source_authority: string;
  source_citation: string;
  validation_status: RuleValidationStatus;
  checksum: string;
  required_documents?: string[];
  priority?: string;
  approved_by?: string | null;
  approved_at?: string | null;
}

export interface RequiredDocumentItem {
  name: string;
  attached: boolean;
  document_id?: string | null;
  uploaded_at?: string | null;
}

export interface CompletionEvidence {
  ack_reference?: string | null;
  filing_date?: string | null;
  notes?: string;
  attachments?: Array<{
    document_id?: string | null;
    filename: string;
    attached_at?: string;
    attached_by?: string;
  }>;
  submitted_by?: string | null;
  submitted_at?: string | null;
}

export interface ComplianceTaskItem {
  id: string;
  task_code: string;
  title: string;
  description?: string;
  client_id: string;
  client_name: string;
  rule_code: string;
  rule_version: number;
  compliance_type: ComplianceDomain;
  financial_year: string;
  period: string;
  tax_period: string;
  due_date: string;
  assigned_to: string;
  reviewer_id: string;
  priority: string;
  status: string;
  required_documents: RequiredDocumentItem[];
  completion_evidence: CompletionEvidence;
  reminder_history: Array<{
    channel: string;
    recipient: string;
    message: string;
    status: string;
    sent_by?: string;
    sent_at: string;
  }>;
  source_authority?: string;
  source_citation?: string;
  is_overdue?: boolean;
  is_upcoming?: boolean;
}

export interface ComplianceCalendarResponse {
  items: ComplianceTaskItem[];
  summary: {
    total: number;
    overdue: number;
    upcoming: number;
    due_within_15_days: number;
    completed: number;
    open: number;
  };
  filters: Record<string, string | null>;
}

export interface ComplianceRulesResponse {
  rules: ComplianceRule[];
  count: number;
  domains: ComplianceDomain[];
}

export interface ComplianceGeneratePayload {
  client_id?: string;
  financial_year: string;
  tax_period?: string;
}

export interface ComplianceGenerateResponse {
  message: string;
  financial_year: string;
  tax_period: string;
  clients_evaluated: number;
  created_count: number;
  skipped_existing: number;
  tasks: ComplianceTaskItem[];
}

export interface ComplianceEvidencePayload {
  ack_reference?: string;
  filing_date?: string;
  notes?: string;
  attachments?: Array<{ document_id?: string | null; filename: string }>;
  required_documents?: Array<{ name: string; attached: boolean; document_id?: string | null }>;
  mark_completed?: boolean;
  status?: string;
}

export interface CreateComplianceRulePayload {
  rule_code: string;
  domain: ComplianceDomain;
  title: string;
  description?: string;
  frequency: 'monthly' | 'quarterly' | 'annual' | 'event';
  entity_types?: string[];
  registration_required?: string;
  due_day?: number;
  due_month_offset?: number;
  fixed_month?: number;
  fixed_day?: number;
  fy_year_offset?: number;
  quarter_code?: string;
  effective_from: string;
  effective_until?: string;
  source_authority: string;
  source_citation: string;
  required_documents?: string[];
  validation_status?: 'DRAFT' | 'TESTED';
}

export const complianceApi = {
  async getRules(params?: {
    domain?: string;
    validation_status?: string;
    rule_code?: string;
  }): Promise<ComplianceRulesResponse> {
    const response = await http.get('/practice/compliance/rules', { params });
    return normalize(response.data);
  },

  async createRule(data: CreateComplianceRulePayload): Promise<{ message: string; rule: ComplianceRule }> {
    const response = await http.post('/practice/compliance/rules', data);
    return normalize(response.data);
  },

  async approveRule(
    ruleId: string,
    status: 'APPROVED' | 'ACTIVE' = 'ACTIVE'
  ): Promise<{ message: string; rule: ComplianceRule }> {
    const response = await http.post(`/practice/compliance/rules/${ruleId}/approve`, { status });
    return normalize(response.data);
  },

  async generateTasks(data: ComplianceGeneratePayload): Promise<ComplianceGenerateResponse> {
    const response = await http.post('/practice/compliance/generate', data);
    return normalize(response.data);
  },

  async getCalendar(params?: {
    client_id?: string;
    domain?: string;
    financial_year?: string;
    tax_period?: string;
    status?: string;
    due_window?: string;
  }): Promise<ComplianceCalendarResponse> {
    const response = await http.get('/practice/compliance/calendar', { params });
    return normalize(response.data);
  },

  async attachEvidence(
    taskId: string,
    data: ComplianceEvidencePayload
  ): Promise<{ message: string; task: ComplianceTaskItem }> {
    const response = await http.patch(`/practice/compliance/items/${taskId}/evidence`, data);
    return normalize(response.data);
  },

  async recordReminder(
    taskId: string,
    data: { channel?: string; recipient?: string; message?: string }
  ): Promise<{ message: string; task: ComplianceTaskItem }> {
    const response = await http.post(`/practice/compliance/items/${taskId}/remind`, data);
    return normalize(response.data);
  },

  async getPracticeClients(): Promise<Array<{ id: string; name: string; entity_type?: string; gstin?: string; tan?: string; cin_llpin?: string }>> {
    const response = await http.get('/practice/clients');
    return normalize(response.data);
  },
};
