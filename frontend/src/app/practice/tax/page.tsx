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

export default function IncomeTaxPracticeDeskPage() {
  const [clients, setClients] = useState<any[]>([]);
  const [taxTasks, setTaxTasks] = useState<any[]>([]);
  const [recon, setRecon] = useState<{
    score: number;
    status: string;
    matched: number;
    mismatched: number;
    missing: number;
    tds_status: string;
  } | null>(null);
  const [taxDetail, setTaxDetail] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);

  // Statutory Export state (ITR_JSON or FORM_3CD_WORKPAPER)
  const [selectedClientId, setSelectedClientId] = useState('');
  const [exportType, setExportType] = useState<'ITR_JSON' | 'FORM_3CD_WORKPAPER'>('ITR_JSON');
  const [financialYear, setFinancialYear] = useState('');
  const [panOverride, setPanOverride] = useState('');
  const [itrForm, setItrForm] = useState<'' | 'ITR-1' | 'ITR-3' | 'ITR-4'>('');
  const [regime, setRegime] = useState<'' | 'new' | 'old'>('');
  const [salaryIncome, setSalaryIncome] = useState('');
  const [businessIncome, setBusinessIncome] = useState('');
  const [deductions, setDeductions] = useState('');
  const [tdsPaid, setTdsPaid] = useState('');

  // Form 3CD specific fields
  const [turnover, setTurnover] = useState('');
  const [netProfit, setNetProfit] = useState('');
  const [closingInventoryValue, setClosingInventoryValue] = useState('');
  const [sec43bDisallowed, setSec43bDisallowed] = useState('');
  const [c44Total, setC44Total] = useState('');
  const [c44Registered, setC44Registered] = useState('');
  const [c44Unregistered, setC44Unregistered] = useState('');

  const [generating, setGenerating] = useState(false);
  const [latestExport, setLatestExport] = useState<StatutoryExportRecord | null>(null);
  const [history, setHistory] = useState<StatutoryExportRecord[]>([]);
  const [remindingId, setRemindingId] = useState<string | null>(null);

  const loadTaxDesk = useCallback(async () => {
    setLoading(true);
    try {
      const [clientsRes, tasksRes, reconRes, detailRes, histRes] = await Promise.allSettled([
        api.getPracticeClients(),
        api.getProfessionalTasks({ service_category: 'tax' }),
        statutoryApi.getTaxReconciliation(),
        statutoryApi.getTaxDetail('new'),
        statutoryApi.listHistory({ limit: 20 }),
      ]);

      if (clientsRes.status === 'fulfilled') {
        const list = Array.isArray(clientsRes.value) ? clientsRes.value : [];
        setClients(list);
        if (!selectedClientId && list[0]) {
          const cid = list[0].id || list[0]._id || '';
          setSelectedClientId(cid);
          if (list[0].pan) setPanOverride(list[0].pan);
        }
      }
      if (tasksRes.status === 'fulfilled') {
        setTaxTasks(Array.isArray(tasksRes.value) ? tasksRes.value : []);
      }
      if (reconRes.status === 'fulfilled' && reconRes.value) {
        setRecon(reconRes.value);
      }
      if (detailRes.status === 'fulfilled' && detailRes.value) {
        setTaxDetail(detailRes.value);
      }
      if (histRes.status === 'fulfilled') {
        const taxOnly = (histRes.value?.items || []).filter((h) =>
          ['ITR_JSON', 'FORM_3CD_WORKPAPER'].includes(h.export_type)
        );
        setHistory(taxOnly);
      }
    } finally {
      setLoading(false);
    }
  }, [selectedClientId]);

  useEffect(() => {
    loadTaxDesk();
  }, [loadTaxDesk]);

  const handleClientChange = (cid: string) => {
    setSelectedClientId(cid);
    const found = clients.find((c) => (c.id || c._id) === cid);
    setPanOverride(found?.pan || '');
  };

  const handleGenerate = async () => {
    if (!selectedClientId || !/^\d{4}-\d{2}$/.test(financialYear) || !panOverride.trim()) {
      toast.error('Select a client and enter a valid financial year and PAN.');
      return;
    }
    const requiredInputs = exportType === 'ITR_JSON'
      ? [itrForm, regime, salaryIncome, businessIncome, deductions, tdsPaid]
      : [turnover, netProfit, closingInventoryValue, sec43bDisallowed, c44Total, c44Registered, c44Unregistered];
    const numericInputs = exportType === 'ITR_JSON'
      ? [salaryIncome, businessIncome, deductions, tdsPaid]
      : [turnover, netProfit, closingInventoryValue, sec43bDisallowed, c44Total, c44Registered, c44Unregistered];
    if (requiredInputs.some((value) => !value.trim())) {
      toast.error('Complete all required computation inputs before preparing the draft.');
      return;
    }
    if (numericInputs.some((value) => !Number.isFinite(Number(value)) || Number(value) < 0)) {
      toast.error('Enter valid, non-negative amounts for the selected draft.');
      return;
    }

    setGenerating(true);
    try {
      const dataPayload: Record<string, unknown> =
        exportType === 'ITR_JSON'
          ? {
              financial_year: financialYear,
              tax_period: financialYear,
              pan: panOverride.trim() || undefined,
              itr_form: itrForm,
              regime,
              salary: Number(salaryIncome || 0),
              business_income: Number(businessIncome || 0),
              deductions: Number(deductions || 0),
              tds_paid: Number(tdsPaid || 0),
            }
          : {
              financial_year: financialYear,
              tax_period: financialYear,
              pan: panOverride.trim() || undefined,
              turnover: Number(turnover || 0),
              net_profit: Number(netProfit || 0),
              closing_inventory_value: Number(closingInventoryValue || 0),
              sec_43b_disallowed: Number(sec43bDisallowed || 0),
              clause_44: {
                total_expenditure: Number(c44Total || 0),
                gst_registered_entities: Number(c44Registered || 0),
                composition_entities: 0,
                other_registered_exempt: 0,
                unregistered_entities: Number(c44Unregistered || 0),
              },
            };

      const res = await statutoryApi.generate({
        export_type: exportType,
        client_id: selectedClientId || undefined,
        financial_year: financialYear,
        tax_period: financialYear,
        data: dataPayload,
      });
      setLatestExport(res);
      setHistory((prev) => [res, ...prev.filter((x) => x.id !== res.id)]);
      if (res.validation_passed) {
        toast.success(`${exportType} draft generated & validated`);
      } else {
        toast.error(`${exportType} validation failed (${res.validation_errors.length} error(s))`);
      }
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.response?.data?.error || 'Statutory generation failed';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setGenerating(false);
    }
  };

  const handleDownload = async (rec: StatutoryExportRecord) => {
    try {
      await statutoryApi.downloadFile(rec.id, `${rec.export_type}_${rec.financial_year}.json`);
      toast.success('Download started');
    } catch (err: any) {
      const msg = err?.response?.data?.detail?.message || 'Cannot download export with validation errors';
      toast.error(msg);
    }
  };

  const handleSendTaxReminder = async (clientRow: any) => {
    const cid = clientRow.id || clientRow._id;
    setRemindingId(cid);
    try {
      await statutoryApi.sendReminder({
        client_id: cid,
        channel: clientRow.email ? 'email' : 'whatsapp',
        recipient: clientRow.email || clientRow.phone || 'client@example.com',
        template_key: 'itr_ais_document_request',
        subject: `Income Tax Return (${financialYear}) Document & AIS Confirmation`,
        body: `Dear ${clientRow.name}, please share Form 16, bank interest certificates, and AIS/26AS confirmation for FY ${financialYear} (PAN: ${clientRow.pan || 'On record'}).`,
        related_entity: { type: 'itr_client', id: cid },
      });
      toast.success(`Reminder logged for ${clientRow.name}`);
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.response?.data?.error || 'Reminder failed';
      toast.error(typeof msg === 'string' ? msg : 'Reminder dispatch failed');
    } finally {
      setRemindingId(null);
    }
  };

  const newRegimeCount = clients.filter((c) => (c.preferred_tax_regime || 'new') === 'new').length;
  const newRegimePct = clients.length > 0 ? Math.round((newRegimeCount / clients.length) * 100) : 0;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">Income Tax &amp; Tax Audit Practice Desk</h1>
            <p className="text-xs text-slate-500">
              Live direct tax portfolio, AIS/26AS reconciliation, deterministic ITR-1/3/4 JSON and Form 3CD (Clauses 1–44) working papers
            </p>
          </div>
          <Button size="sm" variant="secondary" onClick={loadTaxDesk} disabled={loading}>
            Refresh Desk
          </Button>
        </div>

        {/* Live ITR Summary Metrics */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <Card className="border-l-4 border-l-purple-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">
                ITR Portfolio{financialYear ? ` (FY ${financialYear})` : ''}
              </p>
              <p className="text-2xl font-bold text-slate-900 mt-1">{clients.length} Taxpayers</p>
              <p className="text-[11px] text-slate-500 mt-1">
                {taxTasks.length} direct tax workflow task(s) tracked
              </p>
            </CardContent>
          </Card>
          <Card className="border-l-4 border-l-emerald-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Default Regime (115BAC)</p>
              <p className="text-2xl font-bold text-emerald-700 mt-1">
                {clients.length > 0 ? `${newRegimePct}% Clients` : 'No Clients'}
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                {taxDetail ? `Workspace liability est: ₹${Number(taxDetail.total_liability || 0).toLocaleString('en-IN')}` : 'Deterministic rules engine'}
              </p>
            </CardContent>
          </Card>
          <Card className="border-l-4 border-l-blue-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">AIS / 26AS Scrutiny</p>
              <p className="text-2xl font-bold text-blue-700 mt-1">
                {recon ? `${recon.score}% Matched` : 'Loading...'}
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                {recon
                  ? `${recon.matched} matched, ${recon.mismatched} mismatched, ${recon.missing} missing`
                  : 'Reconciling AIS & Form 26AS'}
              </p>
            </CardContent>
          </Card>
        </div>

        {/* Statutory ITR JSON & Form 3CD Working Paper Preparation */}
        <Card className="border border-slate-200 shadow-sm bg-white">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center justify-between">
            <div className="flex items-center gap-2">
              <FileCode2 className="h-4 w-4 text-slate-700" />
              <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
                Statutory Income Tax &amp; Tax Audit Preparation (ITR JSON &amp; Form 3CD)
              </CardTitle>
            </div>
            <Badge variant="medium">PREPARATION DRAFT ONLY</Badge>
          </CardHeader>
          <CardContent className="p-5 space-y-4">
            <div className="p-3 rounded border border-amber-200 bg-amber-50 text-xs text-amber-900 flex items-start gap-2">
              <ShieldAlert className="h-4 w-4 mt-0.5 shrink-0 text-amber-700" />
              <span>
                <strong>Boundary Notice:</strong> Calculations use deterministic statutory slabs from TaxShield&apos;s rule registry. Files are preparation drafts only — practitioners must validate with the official Income Tax portal/offline utility before filing.
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Client</label>
                <select
                  value={selectedClientId}
                  onChange={(e) => handleClientChange(e.target.value)}
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white"
                >
                  <option value="">Firm / Self Workspace</option>
                  {clients.map((c) => (
                    <option key={c.id || c._id} value={c.id || c._id}>
                      {c.name} {c.pan ? `(${c.pan})` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Export Type</label>
                <select
                  value={exportType}
                  onChange={(e) => setExportType(e.target.value as 'ITR_JSON' | 'FORM_3CD_WORKPAPER')}
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white"
                >
                  <option value="ITR_JSON">ITR JSON (ITR-1 / ITR-3 / ITR-4)</option>
                  <option value="FORM_3CD_WORKPAPER">Form 3CD Workpapers (Clauses 1–44)</option>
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
                <label className="block font-semibold text-slate-700 mb-1">PAN</label>
                <input
                  type="text"
                  value={panOverride}
                  onChange={(e) => setPanOverride(e.target.value.toUpperCase())}
                  placeholder="ABCDE1234F"
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                />
              </div>
            </div>

            {exportType === 'ITR_JSON' ? (
              <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">ITR Form</label>
                  <select value={itrForm} onChange={(e) => setItrForm(e.target.value as '' | 'ITR-1' | 'ITR-3' | 'ITR-4')} className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white">
                    <option value="">Select an ITR form</option>
                    <option value="ITR-1">ITR-1</option>
                    <option value="ITR-3">ITR-3</option>
                    <option value="ITR-4">ITR-4</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Tax Regime</label>
                  <select value={regime} onChange={(e) => setRegime(e.target.value as '' | 'new' | 'old')} className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white">
                    <option value="">Select a regime</option>
                    <option value="new">New (115BAC)</option>
                    <option value="old">Old Regime</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Salary (₹)</label>
                  <input type="number" value={salaryIncome} onChange={(e) => setSalaryIncome(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Business/Prof (₹)</label>
                  <input type="number" value={businessIncome} onChange={(e) => setBusinessIncome(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Deductions VI-A (₹)</label>
                  <input type="number" value={deductions} onChange={(e) => setDeductions(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">TDS Paid (₹)</label>
                  <input type="number" value={tdsPaid} onChange={(e) => setTdsPaid(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Turnover (₹)</label>
                  <input type="number" value={turnover} onChange={(e) => setTurnover(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Net Profit (₹)</label>
                  <input type="number" value={netProfit} onChange={(e) => setNetProfit(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Clause 35 Inventory (₹)</label>
                  <input type="number" value={closingInventoryValue} onChange={(e) => setClosingInventoryValue(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Clause 26 Sec 43B (₹)</label>
                  <input type="number" value={sec43bDisallowed} onChange={(e) => setSec43bDisallowed(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Clause 44 Total Exp (₹)</label>
                  <input type="number" value={c44Total} onChange={(e) => setC44Total(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">C44 Reg / Unreg (₹)</label>
                  <div className="flex gap-1">
                    <input type="number" value={c44Registered} onChange={(e) => setC44Registered(e.target.value)} className="w-1/2 border border-slate-300 rounded px-1.5 py-1.5 font-mono" title="GST Registered" />
                    <input type="number" value={c44Unregistered} onChange={(e) => setC44Unregistered(e.target.value)} className="w-1/2 border border-slate-300 rounded px-1.5 py-1.5 font-mono" title="Unregistered" />
                  </div>
                </div>
              </div>
            )}

            <div className="flex items-center gap-3">
              <Button size="sm" onClick={handleGenerate} disabled={generating}>
                {generating ? 'Validating & Generating...' : `Prepare & Validate ${exportType}`}
              </Button>
              {latestExport?.validation_passed && (
                <Button size="sm" variant="secondary" onClick={() => handleDownload(latestExport)}>
                  <Download className="h-3.5 w-3.5 mr-1.5" />
                  Download JSON
                </Button>
              )}
            </div>

            {latestExport && (
              <div className={`p-3 rounded border text-xs space-y-2 ${latestExport.validation_passed ? 'bg-emerald-50 border-emerald-200' : 'bg-rose-50 border-rose-200'}`}>
                <div className="flex items-center justify-between">
                  <span className="font-bold">
                    {latestExport.export_type} — {latestExport.validation_status}
                  </span>
                  <Badge variant={latestExport.validation_passed ? 'success' : 'danger'}>
                    {latestExport.validation_passed ? 'PRE-EXPORT CHECKS PASSED' : `${latestExport.validation_errors.length} ERROR(S)`}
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
                {latestExport.export_type === 'ITR_JSON' && !!latestExport.payload?.TaxComputation && (
                  <p className="text-[11px] text-slate-700 font-mono">
                    Tax Liability: ₹{Number((latestExport.payload.TaxComputation as any).TotalTaxLiability || 0).toLocaleString('en-IN')} (Rule v{String((latestExport.payload.TaxComputation as any).RuleVersion || 1)})
                  </p>
                )}
                <p className="text-[11px] text-slate-600 font-mono">
                  Source Refs: {JSON.stringify(latestExport.source_refs)}
                </p>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Portfolio Table */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5">
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              All Clients Income Tax Returns (ITR-1 through ITR-6)
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8"><PageLoading /></div>
            ) : clients.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No clients found. Add clients in Client Master.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                    <tr>
                      <th className="py-3 px-4">Taxpayer</th>
                      <th className="py-3 px-4">PAN</th>
                      <th className="py-3 px-4">Recommended Form</th>
                      <th className="py-3 px-4">Regime</th>
                      <th className="py-3 px-4">AIS Match</th>
                      <th className="py-3 px-4">Workflow Status</th>
                      <th className="py-3 px-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {clients.map((c) => {
                      const cid = c.id || c._id;
                      const form =
                        c.entity_type === 'pvt_ltd' || c.entity_type === 'pub_ltd'
                          ? 'ITR-6'
                          : c.entity_type === 'partnership' || c.entity_type === 'llp'
                          ? 'ITR-5'
                          : c.entity_type === 'proprietorship'
                          ? 'ITR-3'
                          : 'ITR-1';
                      const clientTask = taxTasks.find((t) => t.client_id === cid);
                      const clientRegime = (c.preferred_tax_regime || 'new') === 'old' ? 'Old Regime' : 'New (115BAC)';
                      return (
                        <tr key={cid} className="hover:bg-slate-50 transition-colors">
                          <td className="py-3 px-4 font-bold text-slate-900">{c.name}</td>
                          <td className="py-3 px-4 font-mono font-bold text-slate-700">
                            {c.pan || <span className="text-rose-600">PAN MISSING</span>}
                          </td>
                          <td className="py-3 px-4">
                            <span className="font-mono font-bold px-1.5 py-0.5 rounded bg-slate-100 text-slate-800 text-[10px]">
                              {form}
                            </span>
                          </td>
                          <td className="py-3 px-4">
                            <span className="font-semibold text-emerald-700">{clientRegime}</span>
                          </td>
                          <td className="py-3 px-4">
                            {recon && recon.status === 'matched' ? (
                              <span className="flex items-center gap-1 text-emerald-700 font-medium">
                                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                                Matched ({recon.score}%)
                              </span>
                            ) : (
                              <span className="flex items-center gap-1 text-amber-700 font-medium">
                                <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                                {recon ? `${recon.status} (${recon.score}%)` : 'Pending'}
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
                              onClick={() => handleSendTaxReminder(c)}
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
                                if (c.pan) setPanOverride(c.pan);
                                if (form === 'ITR-3' || form === 'ITR-1') setItrForm(form);
                                toast.success(`Selected ${c.name} for ITR / 3CD prep`);
                              }}
                            >
                              Prepare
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

        {/* Direct Tax Generation History */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center gap-2">
            <History className="h-4 w-4 text-slate-600" />
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              Direct Tax &amp; Form 3CD Export History ({history.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {history.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">No ITR / Form 3CD exports generated yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                    <tr>
                      <th className="py-2.5 px-4">Export Type</th>
                      <th className="py-2.5 px-4">Client</th>
                      <th className="py-2.5 px-4">FY / Period</th>
                      <th className="py-2.5 px-4">Validation</th>
                      <th className="py-2.5 px-4 text-right">Download</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {history.map((h) => (
                      <tr key={h.id}>
                        <td className="py-2.5 px-4 font-mono font-bold">{h.export_type}</td>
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
                            onClick={() => handleDownload(h)}
                          >
                            <Download className="h-3.5 w-3.5 mr-1" />
                            JSON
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
