import { apiHttp as http, normalize } from './http';

export { extractApiError } from './http';

export interface ClientOption {
  id: string;
  name: string;
  pan?: string;
  gstin?: string;
}

export const proApi = {
  // ---- 9.1 DSC & Credential Vault ----
  async listVault(): Promise<{ items: any[]; count: number }> {
    const res = await http.get('/practice/pro/vault');
    return normalize(res.data);
  },
  async vaultExpiring(withinDays = 90): Promise<{ reminders: any[]; count: number }> {
    const res = await http.get('/practice/pro/vault/expiring', { params: { within_days: withinDays } });
    return normalize(res.data);
  },
  async createVault(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/vault', payload);
    return normalize(res.data);
  },
  async revealVault(id: string): Promise<{ secret: string; label?: string }> {
    const res = await http.post(`/practice/pro/vault/${id}/reveal`, {});
    return normalize(res.data);
  },
  async revokeVault(id: string): Promise<any> {
    const res = await http.delete(`/practice/pro/vault/${id}`);
    return normalize(res.data);
  },

  // ---- 9.2 ROC / MCA ----
  async listMcaEntities(): Promise<{ items: any[]; count: number }> {
    const res = await http.get('/practice/pro/mca/entities');
    return normalize(res.data);
  },
  async createMcaEntity(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/mca/entities', payload);
    return normalize(res.data);
  },
  async listMcaFilings(clientId?: string): Promise<{ items: any[]; count: number }> {
    const res = await http.get('/practice/pro/mca/filings', { params: { client_id: clientId } });
    return normalize(res.data);
  },
  async createMcaFiling(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/mca/filings', payload);
    return normalize(res.data);
  },
  async updateMcaChecklist(id: string, itemIndex: number, done: boolean): Promise<any> {
    const res = await http.patch(`/practice/pro/mca/filings/${id}/checklist`, { item_index: itemIndex, done });
    return normalize(res.data);
  },
  async completeMcaFiling(id: string, srn: string): Promise<any> {
    const res = await http.post(`/practice/pro/mca/filings/${id}/complete`, { srn });
    return normalize(res.data);
  },

  // ---- 9.3 Advance Tax ----
  async listAdvanceSchedules(): Promise<{ items: any[]; count: number }> {
    const res = await http.get('/practice/pro/advance-tax/schedules');
    return normalize(res.data);
  },
  async createAdvanceSchedule(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/advance-tax/schedules', payload);
    return normalize(res.data);
  },
  async addChallan(scheduleId: string, payload: Record<string, unknown>): Promise<any> {
    const res = await http.post(`/practice/pro/advance-tax/schedules/${scheduleId}/challans`, payload);
    return normalize(res.data);
  },

  // ---- 9.4 Document Intelligence ----
  async listExtractions(): Promise<{ items: any[]; count: number }> {
    const res = await http.get('/practice/pro/doc-intel');
    return normalize(res.data);
  },
  async extractFromText(payload: { filename: string; text: string; client_id?: string }): Promise<any> {
    const res = await http.post('/practice/pro/doc-intel/from-text', payload);
    return normalize(res.data);
  },
  async extractUpload(file: File): Promise<any> {
    const form = new FormData();
    form.append('file', file);
    const res = await http.post('/practice/pro/doc-intel/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return normalize(res.data);
  },
  async confirmExtraction(id: string, fields: Record<string, unknown>): Promise<any> {
    const res = await http.post(`/practice/pro/doc-intel/${id}/confirm`, { fields });
    return normalize(res.data);
  },
  async rejectExtraction(id: string, reason?: string): Promise<any> {
    const res = await http.post(`/practice/pro/doc-intel/${id}/reject`, { reason });
    return normalize(res.data);
  },

  // ---- Phase 10 Client Portal 2.0 ----
  async portalDashboard(clientId?: string): Promise<any> {
    const res = await http.get('/practice/pro/portal/dashboard', { params: { client_id: clientId } });
    return normalize(res.data);
  },
  async portalUploadFile(docRequestId: string, file: File): Promise<any> {
    const form = new FormData();
    form.append('file', file);
    if (docRequestId) form.append('doc_request_id', docRequestId);
    const res = await http.post('/practice/pro/portal/uploads/file', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      params: { doc_request_id: docRequestId || undefined },
    });
    return normalize(res.data);
  },
  async portalComment(body: string): Promise<any> {
    const res = await http.post('/practice/pro/portal/comments', { body });
    return normalize(res.data);
  },
  async approveEngagementLetter(id: string): Promise<any> {
    const res = await http.post(`/practice/pro/portal/engagement-letters/${id}/approve`, {});
    return normalize(res.data);
  },
  async createDocRequest(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/portal/doc-requests', payload);
    return normalize(res.data);
  },
  async createEngagementLetter(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/portal/engagement-letters', payload);
    return normalize(res.data);
  },
  async deliverReport(payload: Record<string, unknown>): Promise<any> {
    const res = await http.post('/practice/pro/portal/reports', payload);
    return normalize(res.data);
  },

  async getClients(): Promise<ClientOption[]> {
    const res = await http.get('/practice/clients');
    const data = normalize(res.data);
    const rows = Array.isArray(data) ? data : (data as any)?.items || [];
    return rows.map((r: any) => ({ id: r.id || r._id, name: r.name, pan: r.pan, gstin: r.gstin }));
  },
};
