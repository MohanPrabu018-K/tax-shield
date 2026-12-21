'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { proApi, extractApiError } from '@/lib/api/pro';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { PageLoading, EmptyState } from '@/components/ui/State';
import { ShieldCheck, Upload, FileText, MessageCircle, PenLine, AlertCircle } from 'lucide-react';
import toast from 'react-hot-toast';

export default function ClientPortalPage() {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [uploadTarget, setUploadTarget] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const res = await proApi.portalDashboard();
      setData(res);
    } catch (err) {
      setError(extractApiError(err, 'Portal account is not linked to a client workspace, or the Professional client-portal feature is not enabled on this firm plan.'));
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!message.trim()) return;
    try {
      await proApi.portalComment(message.trim());
      setMessage('');
      toast.success('Message sent to your engagement team');
      load();
    } catch (err) { toast.error(extractApiError(err, 'Could not send message')); }
  };

  const handleFile = async (file?: File) => {
    if (!file || !uploadTarget) return;
    try {
      await proApi.portalUploadFile(uploadTarget, file);
      toast.success('Document received by your CA firm');
      load();
    } catch (err) { toast.error(extractApiError(err, 'Upload failed')); }
    finally { setUploadTarget(null); }
  };

  const approveLetter = async (id: string) => {
    if (!confirm('Approve this engagement letter in-app? This records your approval in TaxShield only — it is not a legally valid e-signature.')) return;
    try {
      const r = await proApi.approveEngagementLetter(id);
      toast.success('Approval recorded', { duration: 6000 });
      if (r?.esign_disclaimer) toast(r.esign_disclaimer, { duration: 8000 });
      load();
    } catch (err) { toast.error(extractApiError(err, 'Approval failed')); }
  };

  if (loading) return <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4"><PageLoading /></div>;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 pb-12">
      <input ref={fileRef} type="file" className="hidden" onChange={(e) => handleFile(e.target.files?.[0])} />
      <header className="bg-slate-900 text-white px-6 py-4 shadow-sm border-b border-slate-800">
        <div className="max-w-5xl mx-auto flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-lg bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <span className="text-base font-bold text-white tracking-tight">TaxShield</span>
            <span className="block text-[10px] font-semibold text-emerald-400 tracking-wider uppercase">Client Portal</span>
          </div>
          {data?.client_name && <span className="ml-auto text-xs text-slate-300">Client Account: <strong className="text-white">{data.client_name}</strong></span>}
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 sm:px-6 pt-6 space-y-6">
        {error ? (
          <Card><CardContent className="py-8 text-center">
            <AlertCircle className="h-8 w-8 text-red-400 mx-auto mb-2" />
            <p className="text-sm text-gray-700">{error}</p>
            <Button size="sm" className="mt-4" onClick={load}>Retry</Button>
          </CardContent></Card>
        ) : data && (
          <>
            <div className="bg-gradient-to-r from-emerald-950 via-slate-900 to-slate-900 p-5 rounded-xl border border-slate-800 text-white flex flex-wrap justify-between gap-3">
              <div className="space-y-1">
                <span className="text-[10px] uppercase font-bold text-emerald-400 tracking-wider">Assigned Professional Engagement Team</span>
                <h1 className="text-lg font-bold">{data.client_name}</h1>
                <p className="text-xs text-slate-300">Responsible CA: <strong className="text-white">{data.assigned_ca || 'Your CA firm'}</strong></p>
              </div>
            </div>

            <Card className="border border-amber-200 shadow-sm bg-amber-50/40">
              <CardHeader className="bg-amber-100/50 border-b border-amber-200 px-5 py-3 flex items-center gap-2">
                <Upload className="h-4 w-4 text-amber-700" />
                <CardTitle className="text-xs font-bold uppercase text-amber-950 tracking-wide">Documents Requested by Your Accountant</CardTitle>
                <Badge variant="medium">{(data.pending_document_requests || []).length} pending</Badge>
              </CardHeader>
              <CardContent className="p-4 space-y-3">
                {(data.pending_document_requests || []).length === 0 ? (
                  <p className="text-xs text-gray-600">No documents are currently requested. When your CA firm requests a document, it will appear here.</p>
                ) : (data.pending_document_requests || []).map((req: any) => (
                  <div key={req.id} className="bg-white p-3 rounded-lg border border-amber-200/80 flex flex-wrap items-center justify-between gap-3 text-xs">
                    <div>
                      <p className="font-bold text-slate-900">{req.title || 'Document requested'}</p>
                      <p className="text-[11px] text-slate-500">{req.description || ''}{req.due_date ? ` · Due ${req.due_date}` : ''}</p>
                    </div>
                    <Button size="sm" className="bg-amber-600 hover:bg-amber-500 text-white text-xs" onClick={() => { setUploadTarget(req.id); fileRef.current?.click(); }}>
                      <Upload className="h-3.5 w-3.5 mr-1" /> Upload
                    </Button>
                  </div>
                ))}
              </CardContent>
            </Card>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Card className="border border-slate-200">
                <CardHeader className="p-4 pb-2 border-b border-slate-100"><CardTitle className="text-xs font-bold uppercase text-slate-600">Compliance Status (live)</CardTitle></CardHeader>
                <CardContent className="p-4 space-y-2 text-xs">
                  <p className="text-[11px] text-slate-500">{data.compliance?.note}</p>
                  {(data.compliance?.overdue || []).length > 0 && (
                    <p className="text-red-600 font-medium">{(data.compliance.overdue || []).length} overdue item(s) — please contact your CA firm.</p>
                  )}
                  {[...(data.compliance?.upcoming || []), ...(data.compliance?.overdue || [])].slice(0, 6).map((t: any) => (
                    <div key={t.id} className="flex items-center justify-between gap-2">
                      <span>{t.title || t.task_type || 'Compliance task'}</span>
                      <Badge variant={(data.compliance?.overdue || []).some((o: any) => o.id === t.id) ? 'danger' : 'info'}>{t.due_date || t.status || ''}</Badge>
                    </div>
                  ))}
                  {((data.compliance?.upcoming || []).length + (data.compliance?.overdue || []).length) === 0 && (
                    <p className="text-slate-500">No upcoming compliance tasks assigned right now.</p>
                  )}
                </CardContent>
              </Card>

              <Card className="border border-slate-200">
                <CardHeader className="p-4 pb-2 border-b border-slate-100"><CardTitle className="text-xs font-bold uppercase text-slate-600">Professional Fees</CardTitle></CardHeader>
                <CardContent className="p-4 space-y-2 text-xs">
                  {(data.open_invoices || []).length === 0 ? (
                    <p className="text-slate-500">No open professional-fee invoices.</p>
                  ) : (data.open_invoices || []).map((inv: any) => (
                    <div key={inv.id} className="flex items-center justify-between gap-2">
                      <span>{inv.invoice_number || 'Fee invoice'} · {inv.status}</span>
                      <span className="font-medium">₹{Number(inv.amount_due ?? inv.total_amount ?? 0).toLocaleString('en-IN')}</span>
                    </div>
                  ))}
                </CardContent>
              </Card>
            </div>

            {(data.pending_engagement_letters || []).map((letter: any) => (
              <Card key={letter.id} className="border border-blue-200 bg-blue-50/40">
                <CardContent className="p-4 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-bold flex items-center gap-2"><PenLine className="h-4 w-4" /> {letter.title}</p>
                    <p className="text-xs text-slate-600 mt-1">{letter.summary || ''}</p>
                    <p className="text-[11px] text-slate-500 mt-1">In-app approval only — not a legally valid e-signature.</p>
                  </div>
                  <Button size="sm" onClick={() => approveLetter(letter.id)}>Approve in portal</Button>
                </CardContent>
              </Card>
            ))}

            <Card className="border border-slate-200">
              <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5">
                <CardTitle className="text-sm font-bold uppercase tracking-wide flex items-center gap-2"><FileText className="h-4 w-4" /> Reports Delivered by Your CA Firm</CardTitle>
              </CardHeader>
              <CardContent className="p-0">
                {(data.delivered_reports || []).length === 0 ? (
                  <EmptyState title="No reports delivered yet" />
                ) : (
                  <div className="divide-y divide-slate-100 text-xs">
                    {(data.delivered_reports || []).map((r: any) => (
                      <div key={r.id} className="p-4">
                        <p className="font-bold">{r.title}</p>
                        <p className="text-[11px] text-slate-500">{r.report_type || 'Report'} · Delivered {r.delivered_at ? new Date(r.delivered_at).toLocaleDateString() : ''} · Ref: {r.reference || '—'}</p>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>

            <Card className="border border-slate-200">
              <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3">
                <CardTitle className="text-xs font-bold uppercase tracking-wider flex items-center gap-2"><MessageCircle className="h-4 w-4" /> Messages &amp; Comments</CardTitle>
              </CardHeader>
              <CardContent className="p-4 space-y-3">
                {(data.comments || []).slice(0, 5).map((c: any) => (
                  <div key={c.id} className="text-xs bg-slate-50 rounded-lg p-2.5">
                    <span className="font-medium">{c.author_name}</span> <span className="text-slate-400">· {c.author_role}</span>
                    <p className="mt-0.5">{c.body}</p>
                  </div>
                ))}
                <form onSubmit={handleSendMessage} className="space-y-3">
                  <textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={2}
                    placeholder="Ask your CA a question regarding GST, tax notices, or document queries..."
                    className="w-full text-xs border border-slate-300 rounded-md p-2.5 focus:outline-none focus:ring-1 focus:ring-emerald-500" />
                  <div className="flex justify-end"><Button type="submit" size="sm">Send message</Button></div>
                </form>
              </CardContent>
            </Card>
          </>
        )}
      </main>
    </div>
  );
}
