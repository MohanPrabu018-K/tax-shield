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
import { Building2, CheckCircle2 } from 'lucide-react';
import toast from 'react-hot-toast';

const FORMS = ['AOC-4', 'MGT-7', 'MGT-7A', 'ADT-1', 'DIR-3-KYC'];

export default function McaTrackerPage() {
  const [entities, setEntities] = useState<any[]>([]);
  const [filings, setFilings] = useState<any[]>([]);
  const [clients, setClients] = useState<ClientOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [entityForm, setEntityForm] = useState({ client_id: '', company_name: '', cin: '', directors_text: '' });
  const [filingForm, setFilingForm] = useState({ client_id: '', form_code: 'AOC-4', financial_year: '2025-26', due_date: '' });
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [e, f, cl] = await Promise.all([
        proApi.listMcaEntities().catch(() => ({ items: [] as any[], count: 0 })),
        proApi.listMcaFilings().catch(() => ({ items: [] as any[], count: 0 })),
        proApi.getClients().catch(() => []),
      ]);
      setEntities(e.items); setFilings(f.items); setClients(cl as ClientOption[]);
    } catch (err) { setError(extractApiError(err, 'Failed to load MCA tracker (Enterprise plan required).')); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const createEntity = async () => {
    const directors = entityForm.directors_text.split(';').map((s) => s.trim()).filter(Boolean).map((pair) => {
      const [name, din] = pair.split(':').map((x) => (x || '').trim());
      return { name: name || pair, din: din || '' };
    });
    setBusy(true);
    try {
      await proApi.createMcaEntity({ client_id: entityForm.client_id, company_name: entityForm.company_name, cin: entityForm.cin || undefined, directors });
      toast.success('Company profile saved'); load();
    } catch (err) { toast.error(extractApiError(err, 'Could not save company profile')); }
    finally { setBusy(false); }
  };

  const createFiling = async () => {
    setBusy(true);
    try {
      await proApi.createMcaFiling({ client_id: filingForm.client_id, form_code: filingForm.form_code, financial_year: filingForm.financial_year, due_date: filingForm.due_date || undefined });
      toast.success('Filing tracker created with checklist'); load();
    } catch (err) { toast.error(extractApiError(err, 'Could not create filing')); }
    finally { setBusy(false); }
  };

  const toggleItem = async (filing: any, index: number, done: boolean) => {
    try { await proApi.updateMcaChecklist(filing.id, index, done); load(); }
    catch (err) { toast.error(extractApiError(err, 'Checklist update failed')); }
  };

  const complete = async (filing: any) => {
    const srn = prompt(`Enter MCA SRN for ${filing.form_code} (${filing.financial_year || ''}):`);
    if (!srn?.trim()) return;
    try { await proApi.completeMcaFiling(filing.id, srn.trim()); toast.success('Filing marked FILED with SRN'); load(); }
    catch (err) { toast.error(extractApiError(err, 'Completion blocked — checklist must be fully done')); }
  };

  if (loading) return <DashboardLayout><PageLoading /></DashboardLayout>;
  if (error) return <DashboardLayout><ErrorState message={error} onRetry={load} /></DashboardLayout>;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2"><Building2 className="h-6 w-6" /> ROC / MCA Compliance Tracker</h1>
          <p className="text-sm text-gray-500 mt-1">Company profiles, director DINs and form-wise checklists (AOC-4, MGT-7/7A, ADT-1, DIR-3 KYC). Due dates are entered per client from the MCA portal — verify current windows there.</p>
        </div>

        <div className="grid lg:grid-cols-2 gap-4">
          <Card>
            <CardHeader><CardTitle>Company profile</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              <Select label="Client" value={entityForm.client_id} onChange={(e) => setEntityForm({ ...entityForm, client_id: e.target.value })} placeholder="Select client" options={clients.map((c) => ({ value: c.id, label: c.name }))} />
              <Input label="Company name" value={entityForm.company_name} onChange={(e) => setEntityForm({ ...entityForm, company_name: e.target.value })} />
              <Input label="CIN (optional)" value={entityForm.cin} onChange={(e) => setEntityForm({ ...entityForm, cin: e.target.value })} placeholder="L17110MH1973PLC019786" />
              <Input label="Directors (Name:DIN8 separated by ;)" value={entityForm.directors_text} onChange={(e) => setEntityForm({ ...entityForm, directors_text: e.target.value })} placeholder="R Kapoor:01234567; S Kapoor:07654321" />
              <Button loading={busy} onClick={createEntity}>Save profile</Button>
              {entities.length > 0 && (
                <div className="pt-2 space-y-1">
                  {entities.map((e) => (
                    <p key={e.id} className="text-xs text-gray-600"><strong>{e.company_name}</strong> · CIN {e.cin || '—'} · {(e.directors || []).length} director(s)</p>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>New filing</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              <Select label="Client" value={filingForm.client_id} onChange={(e) => setFilingForm({ ...filingForm, client_id: e.target.value })} placeholder="Select client" options={clients.map((c) => ({ value: c.id, label: c.name }))} />
              <Select label="Form" value={filingForm.form_code} onChange={(e) => setFilingForm({ ...filingForm, form_code: e.target.value })} options={FORMS.map((f) => ({ value: f, label: f }))} />
              <Input label="Financial year" value={filingForm.financial_year} onChange={(e) => setFilingForm({ ...filingForm, financial_year: e.target.value })} />
              <Input label="Due date (from MCA portal for this client)" type="date" value={filingForm.due_date} onChange={(e) => setFilingForm({ ...filingForm, due_date: e.target.value })} />
              <Button loading={busy} onClick={createFiling}>Create filing tracker</Button>
            </CardContent>
          </Card>
        </div>

        {filings.length === 0 ? (
          <EmptyState title="No MCA filings tracked" body="Create a filing above to start its document checklist." />
        ) : filings.map((f) => (
          <Card key={f.id}>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="text-base">{f.form_code} — {f.financial_year || ''}</CardTitle>
                <div className="flex items-center gap-2">
                  {f.is_overdue && <Badge variant="danger">OVERDUE</Badge>}
                  <Badge variant={f.status === 'FILED' ? 'success' : 'info'}>{f.status}</Badge>
                  {f.status !== 'FILED' && <Button size="sm" onClick={() => complete(f)}><CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Record filing (SRN)</Button>}
                </div>
              </div>
              <p className="text-xs text-gray-500">Due: {f.due_date || '—'} · {f.provenance}</p>
            </CardHeader>
            <CardContent>
              <div className="grid md:grid-cols-2 gap-1.5">
                {(f.checklist || []).map((item: any, i: number) => (
                  <label key={i} className="flex items-center gap-2 text-sm bg-gray-50 rounded-lg px-3 py-2">
                    <input type="checkbox" checked={!!item.done} disabled={f.status === 'FILED'} onChange={(e) => toggleItem(f, i, e.target.checked)} />
                    <span className={item.done ? 'line-through text-gray-400' : ''}>{item.label}</span>
                  </label>
                ))}
              </div>
              {f.srn && <p className="text-xs text-gray-500 mt-2">SRN: {f.srn} · Filed: {f.filed_date || '—'}</p>}
            </CardContent>
          </Card>
        ))}
      </div>
    </DashboardLayout>
  );
}
