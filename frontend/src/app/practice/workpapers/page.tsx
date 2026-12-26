'use client';

import { useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Badge } from '@/components/ui/Badge';
import { Modal } from '@/components/ui/Modal';
import { ErrorState, PageLoading } from '@/components/ui/State';
import { Plus, Download, Paperclip } from 'lucide-react';
import toast from 'react-hot-toast';

function apiErrorMessage(error: any, fallback: string) {
  const detail = error?.response?.data?.detail ?? error?.response?.data?.error;
  if (typeof detail === 'string') return detail;
  return typeof detail?.message === 'string' ? detail.message : fallback;
}

export default function AuditWorkpapersPage() {
  const [workpapers, setWorkpapers] = useState<any[]>([]);
  const [clients, setClients] = useState<any[]>([]);
  const [completeness, setCompleteness] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [completenessError, setCompletenessError] = useState(false);
  const [showAddModal, setShowAddModal] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploadingId, setUploadingId] = useState<string | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [reviewTarget, setReviewTarget] = useState<any | null>(null);
  const [reviewDecision, setReviewDecision] = useState<'APPROVED' | 'REVISION_REQUESTED'>('APPROVED');
  const [reviewNotes, setReviewNotes] = useState('');

  // Form State
  const [title, setTitle] = useState('');
  const [section, setSection] = useState('Balance Sheet - Assets');
  const [leadSchedule, setLeadSchedule] = useState('Cash & Bank Balances');
  const [financialYear, setFinancialYear] = useState('');
  const [procedures, setProcedures] = useState('');
  const [observations, setObservations] = useState('');
  const [conclusion, setConclusion] = useState('');
  const [clientId, setClientId] = useState('');

  const loadData = async () => {
    setLoading(true);
    setError(null);
    const [wps, comp, clientResult] = await Promise.allSettled([
      api.getWorkpapers(),
      api.getAuditCompleteness(),
      api.getPracticeClients(),
    ]);
    if (wps.status === 'fulfilled') {
      setWorkpapers(wps.value || []);
    } else {
      setError('Failed to load audit workpapers. Retry to check the workspace again.');
    }
    setCompletenessError(comp.status === 'rejected');
    setCompleteness(comp.status === 'fulfilled' ? comp.value : null);
    if (clientResult.status === 'fulfilled') setClients(clientResult.value || []);
    setLoading(false);
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleCreateWorkpaper = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await api.createWorkpaper({
        title,
        financial_year: financialYear,
        section,
        lead_schedule: leadSchedule,
        procedures_performed: procedures,
        observations,
        conclusion,
        client_id: clientId || undefined,
        client_name: clients.find((client) => (client.id || client._id) === clientId)?.name || '',
      });
      toast.success('Workpaper created and indexed in audit file');
      setShowAddModal(false);
      setTitle('');
      setFinancialYear('');
      setProcedures('');
      setObservations('');
      setConclusion('');
      setClientId('');
      await loadData();
    } catch {
      toast.error('Failed to create workpaper');
    } finally {
      setSaving(false);
    }
  };

  const handleEvidenceUpload = async (workpaper: any, file?: File) => {
    if (!file) return;
    const workpaperId = workpaper.id || workpaper._id;
    setUploadingId(workpaperId);
    try {
      await api.attachWorkpaperEvidence(workpaperId, file);
      toast.success('Evidence attached to workpaper');
      await loadData();
    } catch (err: any) {
      toast.error(apiErrorMessage(err, 'Failed to attach evidence'));
    } finally {
      setUploadingId(null);
    }
  };

  const handleEvidenceDownload = async (workpaper: any, evidence: any) => {
    try {
      const blob = await api.downloadWorkpaperEvidence(workpaper.id || workpaper._id, evidence.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = evidence.filename || 'workpaper-evidence';
      anchor.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error('Failed to download workpaper evidence');
    }
  };

  const handleSubmitForReview = async (workpaper: any) => {
    try {
      await api.submitWorkpaper(workpaper.id || workpaper._id);
      toast.success('Workpaper submitted for independent review');
      await loadData();
    } catch (err: any) {
      toast.error(apiErrorMessage(err, 'Failed to submit workpaper'));
    }
  };

  const openReview = (workpaper: any, decision: 'APPROVED' | 'REVISION_REQUESTED') => {
    setReviewTarget(workpaper);
    setReviewDecision(decision);
    setReviewNotes('');
  };

  const handleReview = async (event: React.FormEvent) => {
    event.preventDefault();
    if (reviewDecision === 'REVISION_REQUESTED' && !reviewNotes.trim()) {
      toast.error('Add a review comment before requesting revisions');
      return;
    }
    setReviewing(true);
    try {
      await api.reviewWorkpaper(reviewTarget.id || reviewTarget._id, reviewDecision, reviewNotes);
      toast.success(reviewDecision === 'APPROVED' ? 'Workpaper approved' : 'Revision requested');
      setReviewTarget(null);
      await loadData();
    } catch (err: any) {
      toast.error(apiErrorMessage(err, 'Failed to record workpaper review'));
    } finally {
      setReviewing(false);
    }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-2xl font-bold text-slate-900">Audit & Workpaper Desk</h1>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-blue-100 text-blue-800 border border-blue-200">
                ICAI SA 230 AUDIT DOCUMENTATION
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Attach supporting evidence, submit completed schedules for independent review, and retain reviewer decisions.
            </p>
          </div>
          <Button size="sm" onClick={() => setShowAddModal(true)} className="bg-emerald-600 hover:bg-emerald-500 text-white">
            <Plus className="h-4 w-4 mr-1.5" />
            New Workpaper
          </Button>
        </div>

        {/* Audit File Completeness Meter */}
        <Card className="border border-slate-200 shadow-sm bg-gradient-to-r from-slate-900 to-slate-800 text-white">
          <CardContent className="p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="space-y-1">
              <span className="text-[10px] uppercase font-bold tracking-wider text-emerald-400">
                Standard on Auditing SA 230 Compliance
              </span>
              <h2 className="text-lg font-bold">Audit Engagement Completeness</h2>
              <p className="text-xs text-slate-300">
                Lead schedules, substantive procedures, review notes and management representations
              </p>
            </div>
            <div className="flex items-center gap-4">
              <div className="text-right">
                <span className="text-3xl font-extrabold text-emerald-400">
                  {completeness ? `${completeness.completeness_pct}%` : '—'}
                </span>
                <p className="text-[10px] text-slate-400">
                  {completenessError
                    ? 'Completeness data unavailable'
                    : completeness?.is_ready_for_udin
                      ? 'Ready for UDIN Generation'
                      : completeness
                        ? 'In Progress'
                        : 'No completeness data'}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Workpapers List */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5">
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              Engagement Lead Schedules & Working Papers ({workpapers.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8"><PageLoading /></div>
            ) : error ? (
              <ErrorState message={error} onRetry={loadData} />
            ) : workpapers.length === 0 ? (
              <div className="p-12 text-center text-xs text-slate-500">
                No workpapers created yet. Click &quot;New Workpaper&quot; to initialize audit schedules.
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {workpapers.map((w) => (
                  <div key={w.id || w._id} className="p-4 hover:bg-slate-50/70 transition-colors flex flex-col md:flex-row md:items-center justify-between gap-3">
                    <div className="space-y-1 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                          {w.workpaper_code}
                        </span>
                        <span className="text-xs font-bold text-slate-900">{w.title}</span>
                        <Badge variant="medium">{w.sign_off_status}</Badge>
                      </div>
                      <p className="text-xs text-slate-600">
                        FY {w.financial_year || '—'} • Section: <strong className="text-slate-800">{w.section}</strong> • Lead: {w.lead_schedule}
                      </p>
                      <p className="text-[11px] text-slate-500 italic">
                        Conclusion: &quot;{w.conclusion}&quot;
                      </p>
                      {(w.evidence || []).length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {w.evidence.map((evidence: any) => (
                            <button key={evidence.id} type="button" onClick={() => void handleEvidenceDownload(w, evidence)} className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-[11px] text-blue-700 hover:bg-blue-50">
                              <Download className="h-3 w-3" />
                              {evidence.filename}
                            </button>
                          ))}
                        </div>
                      )}
                      {(w.review_history || []).length > 0 && (
                        <div className="pt-1 text-[11px] text-slate-600">
                          {w.review_history.map((entry: any, index: number) => (
                            <p key={`${entry.action}-${index}`}>
                              {entry.action.replace(/_/g, ' ')} by {entry.user_name} · {entry.notes || 'No comment'}
                            </p>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-gray-100 px-3 py-1.5 text-sm font-medium text-gray-900 hover:bg-gray-200">
                        <Paperclip className="h-4 w-4" />
                        {uploadingId === (w.id || w._id) ? 'Uploading…' : 'Attach evidence'}
                        <input
                          type="file"
                          accept=".pdf,.png,.jpg,.jpeg,.txt,.csv,application/pdf,image/png,image/jpeg,text/plain,text/csv"
                          disabled={uploadingId === (w.id || w._id)}
                          className="sr-only"
                          onChange={(event) => {
                            const file = event.target.files?.[0];
                            void handleEvidenceUpload(w, file);
                            event.target.value = '';
                          }}
                        />
                      </label>
                      {w.sign_off_status === 'PREPARED' || w.sign_off_status === 'REVISION_REQUESTED' ? (
                        <Button size="sm" variant="secondary" onClick={() => void handleSubmitForReview(w)}>Submit for review</Button>
                      ) : null}
                      {w.sign_off_status === 'SUBMITTED' && (
                        <>
                          <Button size="sm" variant="secondary" onClick={() => openReview(w, 'REVISION_REQUESTED')}>Request revisions</Button>
                          <Button size="sm" onClick={() => openReview(w, 'APPROVED')}>Approve</Button>
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* New Workpaper Modal */}
        <Modal isOpen={showAddModal} onClose={() => setShowAddModal(false)} title="Initialize Audit Working Paper (SA 230)">
          <form onSubmit={handleCreateWorkpaper} className="space-y-4 text-xs">
            <Input label="Workpaper Title" value={title} onChange={(e) => setTitle(e.target.value)} required placeholder="e.g. Bank Confirmation & BRS Scrutiny" />
            <div className="grid grid-cols-2 gap-3">
              <Input label="Audit Section" value={section} onChange={(e) => setSection(e.target.value)} required />
              <Input label="Lead Schedule" value={leadSchedule} onChange={(e) => setLeadSchedule(e.target.value)} required />
            </div>
            <Input label="Financial Year" value={financialYear} onChange={(e) => setFinancialYear(e.target.value)} required placeholder="e.g. 2026-27" />
            <label className="block text-xs font-semibold text-slate-700">
              Client
              <select value={clientId} onChange={(event) => setClientId(event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2">
                <option value="">No client selected</option>
                {clients.map((client) => (
                  <option key={client.id || client._id} value={client.id || client._id}>{client.name}</option>
                ))}
              </select>
            </label>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Substantive Procedures Performed</label>
              <textarea
                value={procedures}
                onChange={(e) => setProcedures(e.target.value)}
                rows={3}
                className="w-full text-xs border border-slate-300 rounded-md p-2"
                placeholder="Obtained direct confirmations, scrutinized general ledger entries, tested subsequent clearances..."
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Audit Observations & Discrepancies</label>
              <textarea
                value={observations}
                onChange={(e) => setObservations(e.target.value)}
                rows={2}
                className="w-full text-xs border border-slate-300 rounded-md p-2"
                placeholder="List any adjustments or unrecorded items noted..."
              />
            </div>

            <Input label="Auditor Conclusion" value={conclusion} onChange={(e) => setConclusion(e.target.value)} required />

            <div className="flex justify-end gap-2 pt-4 border-t border-slate-200">
              <Button type="button" variant="secondary" onClick={() => setShowAddModal(false)}>
                Cancel
              </Button>
              <Button type="submit" loading={saving} className="bg-emerald-600 hover:bg-emerald-500 text-white font-bold">
                Save Workpaper
              </Button>
            </div>
          </form>
        </Modal>
        <Modal
          isOpen={Boolean(reviewTarget)}
          onClose={() => setReviewTarget(null)}
          title={reviewDecision === 'APPROVED' ? 'Approve Workpaper' : 'Request Workpaper Revisions'}
        >
          <form onSubmit={handleReview} className="space-y-4">
            <p className="text-sm text-slate-600">
              {reviewTarget?.title} · {reviewTarget?.evidence?.length || 0} evidence file(s)
            </p>
            <label className="block text-xs font-semibold text-slate-700">
              Review comment {reviewDecision === 'REVISION_REQUESTED' ? '(required)' : '(optional)'}
              <textarea value={reviewNotes} onChange={(event) => setReviewNotes(event.target.value)} rows={4} className="mt-1 w-full rounded border border-slate-300 p-2 text-sm" />
            </label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setReviewTarget(null)}>Cancel</Button>
              <Button type="submit" loading={reviewing}>{reviewDecision === 'APPROVED' ? 'Approve workpaper' : 'Request revisions'}</Button>
            </div>
          </form>
        </Modal>
      </div>
    </DashboardLayout>
  );
}

