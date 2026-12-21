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
import { Landmark, Plus } from 'lucide-react';
import toast from 'react-hot-toast';

const inr = (n: any) => `₹${Number(n || 0).toLocaleString('en-IN')}`;

export default function AdvanceTaxPage() {
  const [schedules, setSchedules] = useState<any[]>([]);
  const [clients, setClients] = useState<ClientOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [form, setForm] = useState({ client_id: '', financial_year: '2025-26', regime: 'standard', estimated_tax: '' });
  const [challans, setChallans] = useState<Record<string, any>>({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [s, cl] = await Promise.all([proApi.listAdvanceSchedules(), proApi.getClients().catch(() => [])]);
      setSchedules(s.items); setClients(cl as ClientOption[]);
    } catch (err) { setError(extractApiError(err, 'Failed to load advance tax (Professional plan + tax desk required).')); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const create = async () => {
    setBusy(true);
    try {
      await proApi.createAdvanceSchedule({
        client_id: form.client_id, financial_year: form.financial_year,
        regime: form.regime, estimated_tax: Number(form.estimated_tax),
      });
      toast.success('Schedule created with Sec 234C instalment structure'); load();
    } catch (err) { toast.error(extractApiError(err, 'Could not create schedule')); }
    finally { setBusy(false); }
  };

  const addChallan = async (scheduleId: string) => {
    const c = challans[scheduleId] || {};
    if (!c.bsr_code || !c.challan_serial || !c.amount || !c.date) { toast.error('BSR code, challan serial, date and amount are required'); return; }
    try {
      await proApi.addChallan(scheduleId, { bsr_code: c.bsr_code, challan_serial: c.challan_serial, date: c.date, amount: Number(c.amount) });
      toast.success('Challan recorded (manual record — no bank verification)'); load();
    } catch (err) { toast.error(extractApiError(err, 'Could not record challan')); }
  };

  if (loading) return <DashboardLayout><PageLoading /></DashboardLayout>;
  if (error) return <DashboardLayout><ErrorState message={error} onRetry={load} /></DashboardLayout>;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2"><Landmark className="h-6 w-6" /> Advance Tax Management</h1>
          <p className="text-sm text-gray-500 mt-1">Sec 234C instalment tracking (15/45/75/100% by Jun/Sep/Dec/Mar; presumptive: 100% by 15 Mar) with manual Challan-280 records and cumulative reconciliation. Interest is flagged for computation at filing — never auto-computed here.</p>
        </div>

        <Card>
          <CardHeader><CardTitle>New schedule</CardTitle></CardHeader>
          <CardContent>
            <div className="grid md:grid-cols-4 gap-3">
              <Select label="Client" value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })} placeholder="Select client" options={clients.map((c) => ({ value: c.id, label: c.name }))} />
              <Input label="Financial year" value={form.financial_year} onChange={(e) => setForm({ ...form, financial_year: e.target.value })} />
              <Select label="Regime" value={form.regime} onChange={(e) => setForm({ ...form, regime: e.target.value })}
                options={[{ value: 'standard', label: 'Standard (4 instalments)' }, { value: 'presumptive', label: 'Presumptive u/s 44AD etc. (single)' }]} />
              <Input label="Estimated total tax (₹)" type="number" value={form.estimated_tax} onChange={(e) => setForm({ ...form, estimated_tax: e.target.value })} />
            </div>
            <Button className="mt-4" loading={busy} onClick={create}>Create schedule</Button>
          </CardContent>
        </Card>

        {schedules.length === 0 ? (
          <EmptyState title="No advance-tax schedules" body="Create a schedule to track instalments and challan payments for a client/FY." />
        ) : schedules.map((s) => (
          <Card key={s.id}>
            <CardHeader>
              <div className="flex flex-wrap justify-between gap-2">
                <CardTitle className="text-base">{s.financial_year} · {s.regime} · Estimated {inr(s.estimated_tax)}</CardTitle>
                <Badge variant={s.reconciliation?.balance_payable > 0 ? 'warning' : 'success'}>
                  Balance payable {inr(s.reconciliation?.balance_payable)}
                </Badge>
              </div>
              <p className="text-xs text-gray-500">Paid per challans: {inr(s.reconciliation?.total_challan_paid)} · Interest: {s.reconciliation?.interest_234b_234c} · {s.reconciliation?.challan_verification}</p>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead><tr className="text-left text-xs text-gray-500 border-b">
                    <th className="py-2 pr-3">Instalment</th><th className="pr-3">Due date</th><th className="pr-3">Cumulative due</th><th className="pr-3">Paid by due date</th><th className="pr-3">Shortfall</th><th>Status</th>
                  </tr></thead>
                  <tbody>
                    {(s.reconciliation?.instalments || []).map((i: any, idx: number) => (
                      <tr key={idx} className="border-b last:border-0">
                        <td className="py-2 pr-3">{i.label} ({i.cumulative_percent}%)</td><td className="pr-3">{i.due_date}</td>
                        <td className="pr-3">{inr(i.cumulative_due)}</td><td className="pr-3">{inr(i.paid_by_due_date)}</td>
                        <td className="pr-3">{inr(i.shortfall)}</td>
                        <td><Badge variant={i.status === 'PAID' ? 'success' : 'danger'}>{i.status}</Badge></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="grid md:grid-cols-5 gap-2 items-end bg-gray-50 rounded-lg p-3">
                <Input label="BSR code (7 digits)" value={challans[s.id]?.bsr_code || ''} onChange={(e) => setChallans({ ...challans, [s.id]: { ...challans[s.id], bsr_code: e.target.value } })} />
                <Input label="Challan serial" value={challans[s.id]?.challan_serial || ''} onChange={(e) => setChallans({ ...challans, [s.id]: { ...challans[s.id], challan_serial: e.target.value } })} />
                <Input label="Date" type="date" value={challans[s.id]?.date || ''} onChange={(e) => setChallans({ ...challans, [s.id]: { ...challans[s.id], date: e.target.value } })} />
                <Input label="Amount (₹)" type="number" value={challans[s.id]?.amount || ''} onChange={(e) => setChallans({ ...challans, [s.id]: { ...challans[s.id], amount: e.target.value } })} />
                <Button onClick={() => addChallan(s.id)}><Plus className="h-4 w-4 mr-1" /> Record challan</Button>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </DashboardLayout>
  );
}
