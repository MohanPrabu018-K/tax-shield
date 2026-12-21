'use client';

import { useCallback, useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { proApi, extractApiError, ClientOption } from '@/lib/api/pro';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { EmptyState, ErrorState, PageLoading } from '@/components/ui/State';
import { ScanText, CheckCircle2, XCircle } from 'lucide-react';
import toast from 'react-hot-toast';

export default function DocIntelPage() {
  const [items, setItems] = useState<any[]>([]);
  const [clients, setClients] = useState<ClientOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filename, setFilename] = useState('Form16.pdf');
  const [text, setText] = useState('');
  const [clientId, setClientId] = useState('');
  const [edits, setEdits] = useState<Record<string, Record<string, string>>>({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [d, cl] = await Promise.all([proApi.listExtractions(), proApi.getClients().catch(() => [])]);
      setItems(d.items); setClients(cl as ClientOption[]);
    } catch (err) { setError(extractApiError(err, 'Failed to load document intelligence (Professional plan required).')); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const extractText = async () => {
    if (!text.trim()) { toast.error('Paste extracted document text first'); return; }
    setBusy(true);
    try {
      await proApi.extractFromText({ filename, text, client_id: clientId || undefined });
      toast.success('Draft extraction created — review every field before confirming'); load();
    } catch (err) { toast.error(extractApiError(err, 'Extraction failed')); }
    finally { setBusy(false); }
  };

  const extractFile = async (file?: File) => {
    if (!file) return;
    setBusy(true);
    try {
      await proApi.extractUpload(file);
      toast.success('PDF text-layer extraction created as DRAFT'); load();
    } catch (err) { toast.error(extractApiError(err, 'No readable text layer (scanned PDFs need OCR — not faked here)')); }
    finally { setBusy(false); }
  };

  const confirm = async (doc: any) => {
    const confirmed: Record<string, any> = {};
    const fields = doc.extraction?.fields || {};
    for (const [key, f] of Object.entries<any>(fields)) {
      const edited = edits[doc.id]?.[key];
      confirmed[key] = { ...f, value: edited !== undefined ? (isNaN(Number(edited)) ? edited : Number(edited)) : f.value };
    }
    try {
      await proApi.confirmExtraction(doc.id, confirmed);
      toast.success('Human-confirmed. Corrections preserved in history.'); load();
    } catch (err) { toast.error(extractApiError(err, 'Confirmation failed')); }
  };

  const reject = async (doc: any) => {
    if (!confirm('Reject this extraction?')) return;
    try { await proApi.rejectExtraction(doc.id, 'Rejected after review'); load(); }
    catch (err) { toast.error(extractApiError(err, 'Reject failed')); }
  };

  if (loading) return <DashboardLayout><PageLoading /></DashboardLayout>;
  if (error) return <DashboardLayout><ErrorState message={error} onRetry={load} /></DashboardLayout>;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2"><ScanText className="h-6 w-6" /> Document Intelligence</h1>
          <p className="text-sm text-gray-500 mt-1">Deterministic extraction assistance for Form 16, bank statements, invoices and tax documents. Extracted values are <strong>DRAFT</strong> and never authoritative until a professional confirms them here.</p>
        </div>

        <Card>
          <CardHeader><CardTitle>New extraction</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div className="grid md:grid-cols-3 gap-3">
              <Input label="Filename" value={filename} onChange={(e) => setFilename(e.target.value)} placeholder="Form16_2025-26.pdf" />
              <Select label="Client (optional)" value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="Not linked" options={clients.map((c) => ({ value: c.id, label: c.name }))} />
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">PDF with text layer</label>
                <input type="file" accept=".pdf,.txt" className="text-sm" onChange={(e) => extractFile(e.target.files?.[0])} />
              </div>
            </div>
            <label className="block text-sm font-medium text-gray-700">…or paste extracted text (from your document store / OCR tool)</label>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5}
              className="w-full border rounded-lg p-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
              placeholder={'FORM 16\nTotal Income 1450000\nTDS deducted 42000\nPAN: AABCA1234F'} />
            <Button loading={busy} onClick={extractText}>Extract draft fields</Button>
          </CardContent>
        </Card>

        {items.length === 0 ? (
          <EmptyState title="No extractions yet" body="Upload a text-layer PDF or paste extracted text to create a draft extraction." />
        ) : items.map((doc) => (
          <Card key={doc.id}>
            <CardHeader>
              <div className="flex flex-wrap justify-between gap-2">
                <CardTitle className="text-base">{doc.filename} <span className="text-gray-400 text-sm">· {doc.document_type}</span></CardTitle>
                <Badge variant={doc.status === 'HUMAN_CONFIRMED' ? 'success' : doc.status === 'REJECTED' ? 'danger' : 'warning'}>{doc.status}</Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              {Object.entries<any>(doc.extraction?.fields || {}).length === 0 ? (
                <p className="text-sm text-gray-500">No fields detected in the text layer.</p>
              ) : (
                <div className="grid md:grid-cols-2 gap-2">
                  {Object.entries<any>(doc.extraction?.fields || {}).map(([key, f]) => (
                    <div key={key} className="bg-gray-50 rounded-lg p-3">
                      <p className="text-xs font-medium text-gray-500">{key} <Badge variant="info">{f.confidence}</Badge></p>
                      {doc.status === 'DRAFT_EXTRACTION' ? (
                        <Input value={edits[doc.id]?.[key] ?? String(f.value)} onChange={(e) => setEdits({ ...edits, [doc.id]: { ...edits[doc.id], [key]: e.target.value } })} aria-label={`Confirm ${key}`} />
                      ) : (
                        <p className="text-sm font-medium">{String(f.value)}</p>
                      )}
                      <p className="text-[11px] text-gray-400 mt-1">Evidence: {f.evidence}</p>
                    </div>
                  ))}
                </div>
              )}
              {doc.status === 'DRAFT_EXTRACTION' && (
                <div className="flex gap-2">
                  <Button onClick={() => confirm(doc)}><CheckCircle2 className="h-4 w-4 mr-1" /> Confirm as human-reviewed</Button>
                  <Button variant="danger" onClick={() => reject(doc)}><XCircle className="h-4 w-4 mr-1" /> Reject</Button>
                </div>
              )}
              {(doc.corrections || []).length > 0 && (
                <p className="text-xs text-gray-500">Corrections: {doc.corrections.map((c: any) => `${c.field}: ${c.extracted_value} → ${c.confirmed_value}`).join('; ')}</p>
              )}
            </CardContent>
          </Card>
        ))}
      </div>
    </DashboardLayout>
  );
}
