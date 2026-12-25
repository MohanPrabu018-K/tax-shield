'use client';

import { useCallback, useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import { statutoryApi, StatutoryExportRecord } from '@/lib/api/statutory';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { PageLoading } from '@/components/ui/State';
import {
  CheckCircle2,
  AlertTriangle,
  Download,
  FileCode2,
  History,
  Mail,
  ShieldAlert,
} from 'lucide-react';
import toast from 'react-hot-toast';

export default function TDSPracticeDeskPage() {
  const [clients, setClients] = useState<any[]>([]);
  const [tdsTasks, setTdsTasks] = useState<any[]>([]);
  const [tdsRecords, setTdsRecords] = useState<Array<Record<string, unknown>>>([]);
  const [tdsSummary, setTdsSummary] = useState<{ payable: number; paid: number; count: number }>({
    payable: 0,
    paid: 0,
    count: 0,
  });
  const [tdsSections, setTdsSections] = useState<Array<{ code: string; label: string; rate: number }>>([]);
  const [sectionsUnavailable, setSectionsUnavailable] = useState(false);
  const [loading, setLoading] = useState(true);

  // TDS FVU preparation state
  const [selectedClientId, setSelectedClientId] = useState('');
  const [formType, setFormType] = useState<'24Q' | '26Q' | '27Q'>('26Q');
  const [financialYear, setFinancialYear] = useState('');
  const [quarter, setQuarter] = useState<'' | 'Q1' | 'Q2' | 'Q3' | 'Q4'>('');
  const [tanOverride, setTanOverride] = useState('');
  const [bsrCode, setBsrCode] = useState('');
  const [challanDate, setChallanDate] = useState('');
  const [challanSerial, setChallanSerial] = useState('');
  const [challanAmount, setChallanAmount] = useState('');
  const [deducteePan, setDeducteePan] = useState('');
  const [deducteeName, setDeducteeName] = useState('');
  const [deducteeSection, setDeducteeSection] = useState('');
  const [paymentAmount, setPaymentAmount] = useState('');
  const [tdsDeducted, setTdsDeducted] = useState('');

  const [generating, setGenerating] = useState(false);
  const [latestExport, setLatestExport] = useState<StatutoryExportRecord | null>(null);
  const [history, setHistory] = useState<StatutoryExportRecord[]>([]);
  const [remindingId, setRemindingId] = useState<string | null>(null);

  const loadTdsDesk = useCallback(async () => {
    setLoading(true);
    try {
      const [clientsRes, tasksRes, recordsRes, summaryRes, sectionsRes, histRes] =
        await Promise.allSettled([
          api.getPracticeClients(),
          api.getProfessionalTasks({ service_category: 'tds' }),
          statutoryApi.getTdsRecords(),
          statutoryApi.getTdsSummary(),
          statutoryApi.getTdsSections(),
          statutoryApi.listHistory({ export_type: 'TDS_FVU', limit: 20 }),
        ]);

      if (clientsRes.status === 'fulfilled') {
        const all = Array.isArray(clientsRes.value) ? clientsRes.value : [];
        const tdsClients = all.filter((c: any) => c.tan || c.tds_applicable);
        setClients(tdsClients);
        if (!selectedClientId && tdsClients[0]) {
          const cid = tdsClients[0].id || tdsClients[0]._id || '';
          setSelectedClientId(cid);
          if (tdsClients[0].tan) setTanOverride(tdsClients[0].tan);
        }
      }
      if (tasksRes.status === 'fulfilled') {
        setTdsTasks(Array.isArray(tasksRes.value) ? tasksRes.value : []);
      }
      if (recordsRes.status === 'fulfilled') {
        setTdsRecords(Array.isArray(recordsRes.value) ? recordsRes.value : []);
      }
      if (summaryRes.status === 'fulfilled' && summaryRes.value) {
        setTdsSummary(summaryRes.value);
      }
      if (sectionsRes.status === 'fulfilled' && sectionsRes.value?.sections) {
        setTdsSections(sectionsRes.value.sections);
        setSectionsUnavailable(sectionsRes.value.sections.length === 0);
      } else {
        setTdsSections([]);
        setSectionsUnavailable(true);
      }
      if (histRes.status === 'fulfilled') {
        setHistory(histRes.value?.items || []);
      }
    } finally {
      setLoading(false);
    }
  }, [selectedClientId]);

  useEffect(() => {
    loadTdsDesk();
  }, [loadTdsDesk]);

  const handleClientChange = (cid: string) => {
    setSelectedClientId(cid);
    const found = clients.find((c) => (c.id || c._id) === cid);
    setTanOverride(found?.tan || '');
  };

  const handleGenerateFvu = async () => {
    if (!selectedClientId) {
      toast.error('Select a TDS-registered client before preparing an export.');
      return;
    }
    if (!/^\d{4}-\d{2}$/.test(financialYear) || !quarter || !tanOverride.trim()) {
      toast.error('Enter a valid financial year, quarter, and deductor TAN.');
      return;
    }
    if (
      !bsrCode.trim() || !challanDate || !challanSerial.trim() ||
      !deducteePan.trim() || !deducteeName.trim() || !deducteeSection
    ) {
      toast.error('Complete the challan and deductee details before preparing the batch.');
      return;
    }
    if (!/^\d{7}$/.test(bsrCode.trim())) {
      toast.error('The challan BSR code must contain 7 digits.');
      return;
    }
    const amounts = [challanAmount, paymentAmount, tdsDeducted].map(Number);
    if ([challanAmount, paymentAmount, tdsDeducted].some((value) => !value.trim()) ||
      amounts.some((value) => !Number.isFinite(value) || value < 0)) {
      toast.error('Enter valid, non-negative challan and payment amounts.');
      return;
    }
    if (sectionsUnavailable || !tdsSections.some((section) => section.code === deducteeSection)) {
      toast.error('The TDS section registry is unavailable. Refresh the desk and try again.');
      return;
    }

    setGenerating(true);
    try {
      const res = await statutoryApi.generate({
        export_type: 'TDS_FVU',
        client_id: selectedClientId || undefined,
        financial_year: financialYear,
        tax_period: `${financialYear}-${quarter}`,
        data: {
          form_type: formType,
          financial_year: financialYear,
          quarter,
          tan: tanOverride.trim() || undefined,
          challans: [
            {
              challan_serial: challanSerial.trim(),
              bsr_code: bsrCode.trim(),
              challan_date: challanDate.trim(),
              section: deducteeSection,
              tds_amount: Number(challanAmount || 0),
              total_deposited: Number(challanAmount || 0),
            },
          ],
          deductees: [
            {
              pan: deducteePan.trim().toUpperCase(),
              name: deducteeName.trim(),
              section: deducteeSection,
              payment_date: challanDate.trim(),
              amount_paid: Number(paymentAmount || 0),
              tds_deducted: Number(tdsDeducted || 0),
              challan_serial: challanSerial.trim(),
            },
          ],
        },
      });
      setLatestExport(res);
      setHistory((prev) => [res, ...prev.filter((x) => x.id !== res.id)]);
      if (res.validation_passed) {
        toast.success(`TDS ${formType} FVU draft generated & validated`);
      } else {
        toast.error(`Validation failed with ${res.validation_errors.length} error(s)`);
      }
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.response?.data?.error || 'TDS FVU generation failed';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setGenerating(false);
    }
  };

  const handleDownloadFvu = async (rec: StatutoryExportRecord) => {
    try {
      await statutoryApi.downloadFile(rec.id, `TDS_FVU_${rec.financial_year}_${rec.tax_period}.txt`);
      toast.success('FVU batch file download started');
    } catch (err: any) {
      const msg = err?.response?.data?.detail?.message || 'Cannot download export with validation errors';
      toast.error(msg);
    }
  };

  const handleSendTdsReminder = async (clientRow: any) => {
    const cid = clientRow.id || clientRow._id;
    setRemindingId(cid);
    try {
      await statutoryApi.sendReminder({
        client_id: cid,
        channel: clientRow.email ? 'email' : 'whatsapp',
        recipient: clientRow.email || clientRow.phone || 'client@example.com',
        template_key: 'tds_challan_reminder',
        subject: `TDS Return (${financialYear} ${quarter}) Challan & Deductee Verification`,
        body: `Dear ${clientRow.name}, please share TDS challan BSR/serial details and deductee PAN confirmations for ${financialYear} ${quarter} (TAN: ${clientRow.tan || 'On record'}).`,
        related_entity: { type: 'tds_client', id: cid },
      });
      toast.success(`Reminder logged for ${clientRow.name}`);
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.response?.data?.error || 'Failed to send TDS reminder';
      toast.error(typeof msg === 'string' ? msg : 'Reminder dispatch failed');
    } finally {
      setRemindingId(null);
    }
  };

  const totalTdsTracked = tdsSummary.payable + tdsSummary.paid;
  const paidPct = totalTdsTracked > 0 ? Math.round((tdsSummary.paid / totalTdsTracked) * 100) : null;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">TDS Practice Desk</h1>
            <p className="text-xs text-slate-500">
              Live withholding tax records, challan-to-deductee tracking, and Form 24Q/26Q/27Q FVU batch preparation
            </p>
          </div>
          <Button size="sm" variant="secondary" onClick={loadTdsDesk} disabled={loading}>
            Refresh Desk
          </Button>
        </div>

        {/* Live Overview Banner */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <Card className="border-l-4 border-l-blue-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">TDS Deductor Clients</p>
              <p className="text-2xl font-bold text-slate-900 mt-1">{clients.length}</p>
              <p className="text-[11px] text-slate-500 mt-1">Active TAN / TDS-applicable clients</p>
            </CardContent>
          </Card>
          <Card className="border-l-4 border-l-emerald-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">TDS Payable vs Paid</p>
              <p className="text-2xl font-bold text-emerald-700 mt-1">
                ₹{tdsSummary.payable.toLocaleString('en-IN')} due
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                ₹{tdsSummary.paid.toLocaleString('en-IN')} paid across {tdsSummary.count} deduction record(s)
              </p>
            </CardContent>
          </Card>
          <Card className="border-l-4 border-l-amber-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Deposit Coverage</p>
              <p className="text-2xl font-bold text-amber-700 mt-1">
                {paidPct === null ? 'No Records' : `${paidPct}% Paid`}
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                {tdsTasks.length} TDS workflow task(s) in practice queue
              </p>
            </CardContent>
          </Card>
        </div>

        {/* Statutory TDS FVU Preparation & Export Panel */}
        <Card className="border border-slate-200 shadow-sm bg-white">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center justify-between">
            <div className="flex items-center gap-2">
              <FileCode2 className="h-4 w-4 text-slate-700" />
              <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
                TDS FVU-Ready Batch Preparation (Form 24Q / 26Q / 27Q)
              </CardTitle>
            </div>
            <Badge variant="medium">PREPARATION DRAFT ONLY</Badge>
          </CardHeader>
          <CardContent className="p-5 space-y-4">
            <div className="p-3 rounded border border-amber-200 bg-amber-50 text-xs text-amber-900 flex items-start gap-2">
              <ShieldAlert className="h-4 w-4 mt-0.5 shrink-0 text-amber-700" />
              <span>
                <strong>Boundary Notice:</strong> Generates delimited FH/BH/CD/DD preparation batches for NSDL/TRACES FVU validation. TaxShield does not perform direct TRACES/TIN submission.
              </span>
            </div>
            {sectionsUnavailable && (
              <p className="text-xs text-rose-700" role="alert">
                TDS sections could not be loaded. Refresh the desk before preparing a batch.
              </p>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Deductor Client</label>
                <select
                  value={selectedClientId}
                  onChange={(e) => handleClientChange(e.target.value)}
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white"
                >
                  <option value="">Select a TDS-registered client</option>
                  {clients.map((c) => (
                    <option key={c.id || c._id} value={c.id || c._id}>
                      {c.name} {c.tan ? `(${c.tan})` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Form</label>
                <select
                  value={formType}
                  onChange={(e) => setFormType(e.target.value as '24Q' | '26Q' | '27Q')}
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white"
                >
                  <option value="24Q">Form 24Q (Salary)</option>
                  <option value="26Q">Form 26Q (Domestic Non-Salary)</option>
                  <option value="27Q">Form 27Q (Non-Resident)</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Financial Year</label>
                <input
                  type="text"
                  value={financialYear}
                  onChange={(e) => setFinancialYear(e.target.value)}
                  placeholder="e.g. 2026-27"
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Quarter</label>
                <select
                  value={quarter}
                  onChange={(e) => setQuarter(e.target.value as '' | 'Q1' | 'Q2' | 'Q3' | 'Q4')}
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white"
                >
                  <option value="">Select a quarter</option>
                  <option value="Q1">Q1 (Apr–Jun)</option>
                  <option value="Q2">Q2 (Jul–Sep)</option>
                  <option value="Q3">Q3 (Oct–Dec)</option>
                  <option value="Q4">Q4 (Jan–Mar)</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Deductor TAN</label>
                <input
                  type="text"
                  value={tanOverride}
                  onChange={(e) => setTanOverride(e.target.value.toUpperCase())}
                  placeholder="MUMB12345A"
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Challan BSR Code (7 digits)</label>
                <input type="text" value={bsrCode} onChange={(e) => setBsrCode(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Challan Date (YYYY-MM-DD)</label>
                <input type="date" value={challanDate} onChange={(e) => setChallanDate(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Challan Serial</label>
                <input type="text" value={challanSerial} onChange={(e) => setChallanSerial(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Challan Deposited (₹)</label>
                <input type="number" value={challanAmount} onChange={(e) => setChallanAmount(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Deductee PAN</label>
                <input type="text" value={deducteePan} onChange={(e) => setDeducteePan(e.target.value.toUpperCase())} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Deductee Name</label>
                <input type="text" value={deducteeName} onChange={(e) => setDeducteeName(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Section</label>
                <select value={deducteeSection} onChange={(e) => setDeducteeSection(e.target.value)} disabled={tdsSections.length === 0} className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white font-mono">
                  <option value="">Select a section</option>
                  {tdsSections.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.code} — {s.label} ({s.rate}%)
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Payment Amount (₹)</label>
                <input type="number" value={paymentAmount} onChange={(e) => setPaymentAmount(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">TDS Deducted (₹)</label>
                <input type="number" value={tdsDeducted} onChange={(e) => setTdsDeducted(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
              </div>
            </div>

            <div className="flex items-center gap-3">
              <Button size="sm" onClick={handleGenerateFvu} disabled={generating}>
                {generating ? 'Validating & Building FVU...' : `Prepare & Validate ${formType} FVU`}
              </Button>
              {latestExport?.validation_passed && (
                <Button size="sm" variant="secondary" onClick={() => handleDownloadFvu(latestExport)}>
                  <Download className="h-3.5 w-3.5 mr-1.5" />
                  Download .TXT FVU Batch
                </Button>
              )}
            </div>

            {latestExport && (
              <div className={`p-3 rounded border text-xs space-y-2 ${latestExport.validation_passed ? 'bg-emerald-50 border-emerald-200' : 'bg-rose-50 border-rose-200'}`}>
                <div className="flex items-center justify-between">
                  <span className="font-bold">
                    {latestExport.export_type} ({latestExport.tax_period}) — {latestExport.validation_status}
                  </span>
                  <Badge variant={latestExport.validation_passed ? 'success' : 'danger'}>
                    {latestExport.validation_passed ? 'VALIDATED DRAFT' : `${latestExport.validation_errors.length} ERROR(S)`}
                  </Badge>
                </div>
                {latestExport.validation_errors.length > 0 && (
                  <ul className="list-disc pl-5 text-rose-800 space-y-0.5">
                    {latestExport.validation_errors.map((err, i) => (
                      <li key={i}>
                        <span className="font-mono font-semibold">{err.field}</span>: {err.message}
                      </li>
                    ))}
                  </ul>
                )}
                <p className="text-[11px] text-slate-600 font-mono">
                  Source Refs: {JSON.stringify(latestExport.source_refs)}
                </p>
              </div>
            )}
          </CardContent>
        </Card>

        {/* TDS Client Table */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5">
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              TDS Quarterly Return Portfolio (Form 24Q / 26Q / 27Q)
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8"><PageLoading /></div>
            ) : clients.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No TDS deductors configured. Add clients with TAN numbers in Client Master.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                    <tr>
                      <th className="py-3 px-4">Client</th>
                      <th className="py-3 px-4">TAN</th>
                      <th className="py-3 px-4">Applicable Sections</th>
                      <th className="py-3 px-4">Challan / Record Status</th>
                      <th className="py-3 px-4">Workflow Status</th>
                      <th className="py-3 px-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {clients.map((c) => {
                      const cid = c.id || c._id;
                      const clientTask = tdsTasks.find((t) => t.client_id === cid);
                      const hasPendingTds = tdsRecords.some((r) => r.status !== 'paid');
                      return (
                        <tr key={cid} className="hover:bg-slate-50 transition-colors">
                          <td className="py-3 px-4 font-bold text-slate-900">{c.name}</td>
                          <td className="py-3 px-4 font-mono font-bold text-slate-700">
                            {c.tan || <span className="text-rose-600">TAN MISSING</span>}
                          </td>
                          <td className="py-3 px-4 text-slate-600">
                            {tdsSections.slice(0, 3).map((s) => s.code).join(', ') || '192, 194C, 194J'}
                          </td>
                          <td className="py-3 px-4">
                            {tdsRecords.length === 0 ? (
                              <span className="text-slate-500">No TDS entries recorded</span>
                            ) : hasPendingTds ? (
                              <span className="flex items-center gap-1 text-amber-700 font-medium">
                                <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                                Challan Deposit Pending
                              </span>
                            ) : (
                              <span className="flex items-center gap-1 text-emerald-700 font-medium">
                                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                                Challans Paid ({tdsSummary.count})
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4">
                            <Badge variant={clientTask?.status === 'APPROVED' || clientTask?.status === 'COMPLETED' ? 'success' : 'medium'}>
                              {clientTask?.status || 'NOT_STARTED'}
                            </Badge>
                          </td>
                          <td className="py-3 px-4 text-right space-x-2">
                            <Button
                              size="sm"
                              variant="secondary"
                              className="text-xs"
                              disabled={remindingId === cid}
                              onClick={() => handleSendTdsReminder(c)}
                            >
                              <Mail className="h-3.5 w-3.5 mr-1" />
                              {remindingId === cid ? 'Sending...' : 'Remind'}
                            </Button>
                            <Button
                              size="sm"
                              variant="secondary"
                              className="text-xs"
                              onClick={() => {
                                setSelectedClientId(cid);
                                if (c.tan) setTanOverride(c.tan);
                                toast.success(`Selected ${c.name} for FVU prep`);
                              }}
                            >
                              Select
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        {/* TDS FVU Generation History */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center gap-2">
            <History className="h-4 w-4 text-slate-600" />
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              TDS FVU Export History ({history.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {history.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">No TDS FVU batches generated yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                    <tr>
                      <th className="py-2.5 px-4">Form</th>
                      <th className="py-2.5 px-4">Client</th>
                      <th className="py-2.5 px-4">FY / Period</th>
                      <th className="py-2.5 px-4">Validation</th>
                      <th className="py-2.5 px-4 text-right">Download</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {history.map((h) => (
                      <tr key={h.id}>
                        <td className="py-2.5 px-4 font-mono font-bold">
                          {String(h.source_refs?.form_type || h.export_type)}
                        </td>
                        <td className="py-2.5 px-4">{h.client_name || 'Workspace'}</td>
                        <td className="py-2.5 px-4 font-mono">{h.financial_year} / {h.tax_period}</td>
                        <td className="py-2.5 px-4">
                          <Badge variant={h.validation_passed ? 'success' : 'danger'}>
                            {h.validation_status}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-4 text-right">
                          <Button
                            size="sm"
                            variant="secondary"
                            className="text-xs"
                            disabled={!h.validation_passed}
                            onClick={() => handleDownloadFvu(h)}
                          >
                            <Download className="h-3.5 w-3.5 mr-1" />
                            .TXT
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </DashboardLayout>
  );
}
