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

export type NoticeDomain = 'INCOME_TAX' | 'GST' | 'TDS' | 'ROC' | 'OTHER';

export type NoticeStatus =
  | 'NEW'
  | 'UNDER_REVIEW'
  | 'DRAFT_READY'
  | 'PENDING_APPROVAL'
  | 'APPROVED_TO_SUBMIT'
  | 'SUBMITTED_RECORDED'
  | 'HEARING_SCHEDULED'
  | 'CLOSED';

export interface NoticeComment {
  id: string;
  author_id: string;
  author_name: string;
  author_role: string;
  body: string;
  created_at: string;
}

export interface NoticeRecord {
  id: string;
  organization_id?: string;
  client_id: string;
  client_name?: string;
  branch_id?: string | null;
  domain: NoticeDomain;
  section?: string;
  reference_number: string;
  issuing_authority: string;
  assessment_year?: string;
  subject?: string;
  issue_date?: string | null;
  receipt_date?: string | null;
  reply_deadline?: string | null;
  next_hearing_date?: string | null;
  assigned_to?: string | null;
  reviewer_id?: string | null;
  status: NoticeStatus;
  draft_reply?: string;
  draft_version?: number;
  draft_author_id?: string | null;
  draft_author_name?: string | null;
  draft_updated_at?: string | null;
  approved_by?: string | null;
  approved_by_name?: string | null;
  approved_at?: string | null;
  approval_notes?: string | null;
  final_response_ref?: string | null;
  submitted_at?: string | null;
  submitted_by?: string | null;
  submitted_by_name?: string | null;
  submission_mode?: string | null;
  submission_disclaimer?: string | null;
  supporting_doc_ids?: string[];
  comments?: NoticeComment[];
  created_by?: string;
  created_by_name?: string;
  created_at?: string;
  updated_at?: string;
}

export interface NoticeActivity {
  id: string;
  notice_id: string;
  actor_id?: string;
  actor_name?: string;
  actor_role?: string;
  action: string;
  notes?: string;
  meta?: Record<string, unknown>;
  created_at: string;
}

export interface NoticeDashboardCounts {
  new_notices: number;
  upcoming_deadlines: number;
  overdue_replies: number;
  upcoming_hearings: number;
  pending_internal_reviews: number;
  closed_matters: number;
}

export interface NoticeDashboard {
  as_of: string;
  upcoming_window_days: number;
  total_notices: number;
  counts: NoticeDashboardCounts;
  items: {
    new_notices: NoticeRecord[];
    upcoming_deadlines: NoticeRecord[];
    overdue_replies: NoticeRecord[];
    upcoming_hearings: NoticeRecord[];
    pending_internal_reviews: NoticeRecord[];
    closed_matters: NoticeRecord[];
  };
  disclaimer: string;
}

export interface CreateNoticePayload {
  client_id: string;
  domain: NoticeDomain;
  reference_number: string;
  issuing_authority: string;
  section?: string;
  assessment_year?: string;
  subject?: string;
  issue_date?: string | null;
  receipt_date?: string | null;
  reply_deadline?: string | null;
  next_hearing_date?: string | null;
  assigned_to?: string | null;
  reviewer_id?: string | null;
  supporting_doc_ids?: string[];
  draft_reply?: string;
}

export interface UpdateNoticePayload {
  domain?: NoticeDomain;
  reference_number?: string;
  issuing_authority?: string;
  section?: string;
  assessment_year?: string;
  subject?: string;
  issue_date?: string | null;
  receipt_date?: string | null;
  reply_deadline?: string | null;
  next_hearing_date?: string | null;
  assigned_to?: string | null;
  reviewer_id?: string | null;
  status?: NoticeStatus;
  supporting_doc_ids?: string[];
  draft_reply?: string;
  final_response_ref?: string;
  notes?: string;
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

export const noticesApi = {
  async getDashboard(withinDays = 14): Promise<NoticeDashboard> {
    const res = await client.get('/practice/notices/dashboard', {
      params: { within_days: withinDays },
    });
    return normalize(res.data);
  },

  async list(params?: {
    client_id?: string;
    domain?: string;
    status?: string;
    assigned_to?: string;
    search?: string;
  }): Promise<NoticeRecord[]> {
    const res = await client.get('/practice/notices', { params });
    return normalize(res.data);
  },

  async get(id: string): Promise<NoticeRecord> {
    const res = await client.get(`/practice/notices/${id}`);
    return normalize(res.data);
  },

  async create(payload: CreateNoticePayload): Promise<NoticeRecord> {
    const res = await client.post('/practice/notices', payload);
    return normalize(res.data);
  },

  async update(id: string, payload: UpdateNoticePayload): Promise<NoticeRecord> {
    const res = await client.patch(`/practice/notices/${id}`, payload);
    return normalize(res.data);
  },

  async saveDraft(
    id: string,
    payload: {
      draft_reply: string;
      submit_for_approval?: boolean;
      status?: 'DRAFT_READY' | 'PENDING_APPROVAL';
      supporting_doc_ids?: string[];
    }
  ): Promise<NoticeRecord> {
    const res = await client.post(`/practice/notices/${id}/draft`, payload);
    return normalize(res.data);
  },

  async approve(id: string, notes?: string): Promise<NoticeRecord> {
    const res = await client.post(`/practice/notices/${id}/approve`, { notes });
    return normalize(res.data);
  },

  async recordResponse(
    id: string,
    payload: {
      final_response_ref: string;
      submitted_at?: string;
      notes?: string;
    }
  ): Promise<NoticeRecord> {
    const res = await client.post(`/practice/notices/${id}/record-response`, payload);
    return normalize(res.data);
  },

  async addComment(id: string, body: string): Promise<NoticeComment> {
    const res = await client.post(`/practice/notices/${id}/comments`, { body });
    return normalize(res.data);
  },

  async getActivities(id: string): Promise<NoticeActivity[]> {
    const res = await client.get(`/practice/notices/${id}/activities`);
    return normalize(res.data);
  },

  async getClients(): Promise<Array<{ id: string; name: string; pan?: string; gstin?: string }>> {
    const res = await client.get('/practice/clients');
    return normalize(res.data);
  },

  async getDocuments(): Promise<Array<{ id: string; original_filename?: string; filename?: string; document_type?: string }>> {
    const res = await client.get('/documents');
    return normalize(res.data);
  },
};
