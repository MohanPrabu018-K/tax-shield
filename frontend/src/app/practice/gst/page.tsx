'use client';

import { useCallback, useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import {
  statutoryApi,
  StatutoryExportRecord,
  StatutoryExportType,
} from '@/lib/api/statutory';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { PageLoading } from '@/components/ui/State';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileCode2,
  ShieldAlert,
  History,
} from 'lucide-react';
import toast from 'react-hot-toast';

const GST_EXPORT_OPTIONS: Array<{ value: StatutoryExportType; label: string }> = [
  { value: 'GSTR1_JSON', label: 'GSTR-1 JSON (Outward Supplies)' },
  { value: 'GSTR3B_JSON', label: 'GSTR-3B JSON (Summary & ITC)' },
  { value: 'GSTR9_SUMMARY', label: 'GSTR-9 Annual Summary' },
  { value: 'GSTR9C_RECON', label: 'GSTR-9C Reconciliation (Books vs Return)' },
];

function apiErrorMessage(error: any, fallback: string) {
  const detail = error?.response?.data?.detail ?? error?.response?.data?.error;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail.message === 'string') {
    const validationErrors = Array.isArray(detail.errors) ? detail.errors.join('; ') : '';
    return validationErrors ? `${detail.message}: ${validationErrors}` : detail.message;
  }
  return fallback;
}

export default function GSTPracticeDeskPage() {
  const [portfolio, setPortfolio] = useState<any[]>([]);
  const [clients, setClients] = useState<any[]>([]);
  const [gstTasks, setGstTasks] = useState<any[]>([]);
  const [anomalies, setAnomalies] = useState<Array<{ type: string; ref: string; detail: string }>>([]);
  const [loading, setLoading] = useState(true);

  // Statutory Preparation & Export state
  const [selectedClientId, setSelectedClientId] = useState<string>('');
  const [exportType, setExportType] = useState<StatutoryExportType>('GSTR1_JSON');
  const [financialYear, setFinancialYear] = useState('');
  const [taxPeriod, setTaxPeriod] = useState('');
  const [gstSources, setGstSources] = useState<any[]>([]);
  const [gstRuns, setGstRuns] = useState<any[]>([]);
  const [selectedBooksSource, setSelectedBooksSource] = useState('');
  const [selectedPortalSource, setSelectedPortalSource] = useState('');
  const [activeGstRun, setActiveGstRun] = useState<any | null>(null);
  const [gstSourceLoading, setGstSourceLoading] = useState(false);
  const [gstReconciliationRunning, setGstReconciliationRunning] = useState(false);
  const [gstSourceError, setGstSourceError] = useState<string | null>(null);
  const [gstTolerance, setGstTolerance] = useState('1');
  const [invoicesJson, setInvoicesJson] = useState('');
  const [gstinOverride, setGstinOverride] = useState('');
  const [booksTurnover, setBooksTurnover] = useState('');
  const [gstr9Turnover, setGstr9Turnover] = useState('');
  const [outwardTaxable, setOutwardTaxable] = useState('');
  const [outwardCgst, setOutwardCgst] = useState('');
  const [outwardSgst, setOutwardSgst] = useState('');
  const [itcCgst, setItcCgst] = useState('');
  const [itcSgst, setItcSgst] = useState('');

  const [generating, setGenerating] = useState(false);
  const [latestExport, setLatestExport] = useState<StatutoryExportRecord | null>(null);
  const [history, setHistory] = useState<StatutoryExportRecord[]>([]);

  const loadDeskData = useCallback(async () => {
    setLoading(true);
    try {
      const [portRes, clientRes, taskRes, anomRes, histRes] = await Promise.allSettled([
        api.getGSTPracticePortfolio(),
        api.getPracticeClients(),
        api.getProfessionalTasks({ service_category: 'gst' }),
        statutoryApi.getAnomalies(),
        statutoryApi.listHistory({ limit: 20 }),
      ]);

      if (portRes.status === 'fulfilled') {
        setPortfolio(portRes.value?.portfolio || []);
      } else {
        toast.error('Failed to load GST portfolio');
      }

      if (clientRes.status === 'fulfilled') {
        const list = Array.isArray(clientRes.value) ? clientRes.value : [];
        const gstClients = list.filter((c: any) => c.gstin);
        setClients(gstClients);
        if (!gstClients.some((client: any) => (client.id || client._id) === selectedClientId)) {
          const first = gstClients[0];
          setSelectedClientId(first ? first.id || first._id || '' : '');
          setGstinOverride(first?.gstin || '');
        }
      }

      if (taskRes.status === 'fulfilled') {
        setGstTasks(Array.isArray(taskRes.value) ? taskRes.value : []);
      }

      if (anomRes.status === 'fulfilled') {
        setAnomalies(anomRes.value?.flags || []);
      }

      if (histRes.status === 'fulfilled') {
        const gstOnly = (histRes.value?.items || []).filter((h) =>
          ['GSTR1_JSON', 'GSTR3B_JSON', 'GSTR9_SUMMARY', 'GSTR9C_RECON'].includes(h.export_type)
        );
        setHistory(gstOnly);
      }
    } finally {
      setLoading(false);
    }
  }, [selectedClientId]);

  useEffect(() => {
    loadDeskData();
  }, [loadDeskData]);

  useEffect(() => {
    if (!selectedClientId) {
      setGstSources([]);
      setGstRuns([]);
      setActiveGstRun(null);
      return;
    }
    let active = true;
    setGstSourceLoading(true);
    setGstSourceError(null);
    Promise.all([
      api.listGSTSources(selectedClientId),
      api.listGSTReconciliationRuns(selectedClientId),
    ]).then(([sources, runs]) => {
      if (!active) return;
      setGstSources(sources || []);
      setGstRuns(runs || []);
      setSelectedBooksSource((current) =>
        (sources || []).some((source: any) => (source.id || source._id) === current)
          ? current
          : (sources || []).find((source: any) => source.source_type === 'books')?.id || ''
      );
      setSelectedPortalSource((current) =>
        (sources || []).some((source: any) => (source.id || source._id) === current)
          ? current
          : (sources || []).find((source: any) => source.source_type === 'portal_2b')?.id || ''
      );
      setActiveGstRun((runs || [])[0] || null);
    }).catch(() => {
      if (active) setGstSourceError('Unable to load GST source records and reconciliation history.');
    }).finally(() => {
      if (active) setGstSourceLoading(false);
    });
    return () => {
      active = false;
    };
  }, [selectedClientId]);

  const handleClientChange = (cid: string) => {
    // Re-selecting the already-active client must not clear loaded sources:
    // the fetch effect keys on selectedClientId and would not re-run.
    if (cid === selectedClientId) return;
    setSelectedClientId(cid);
    setSelectedBooksSource('');
    setSelectedPortalSource('');
    setGstSources([]);
    setGstRuns([]);
    setActiveGstRun(null);
    const found = clients.find((c) => (c.id || c._id) === cid);
    if (found?.gstin) {
      setGstinOverride(found.gstin);
    }
  };

  const handleGstSourceImport = async (sourceType: 'books' | 'portal_2b', file?: File) => {
    if (!file) return;
    if (!selectedClientId) {
      toast.error('Select a GST-registered client before importing records.');
      return;
    }
    setGstSourceLoading(true);
    setGstSourceError(null);
    try {
      const source = await api.importGSTSource(selectedClientId, sourceType, file);
      const [sources, runs] = await Promise.all([
        api.listGSTSources(selectedClientId),
        api.listGSTReconciliationRuns(selectedClientId),
      ]);
      setGstSources(sources || []);
      setGstRuns(runs || []);
      if (sourceType === 'books') setSelectedBooksSource(source.id);
      else setSelectedPortalSource(source.id);
      toast.success(`Imported ${source.record_count} ${sourceType === 'books' ? 'books' : 'portal'} records`);
    } catch (err: any) {
      const message = apiErrorMessage(err, 'GST source import failed validation');
      setGstSourceError(message);
      toast.error(message);
    } finally {
      setGstSourceLoading(false);
    }
  };

  const handleRunGstReconciliation = async () => {
    const tolerance = Number(gstTolerance);
    if (!selectedClientId || !selectedBooksSource || !selectedPortalSource) {
      toast.error('Select a client and one books and portal source set.');
      return;
    }
    if (!Number.isFinite(tolerance) || tolerance < 0) {
      toast.error('Enter a valid non-negative tax tolerance.');
      return;
    }
    setGstReconciliationRunning(true);
    setGstSourceError(null);
    try {
      const run = await api.run8WayGSTRecon({
        client_id: selectedClientId,
        books_source_id: selectedBooksSource,
        portal_source_id: selectedPortalSource,
        tolerance,
      });
      setActiveGstRun(run);
      setGstRuns((current) => [run, ...current.filter((item) => item.id !== run.id)]);
      toast.success('GST reconciliation completed and saved');
    } catch (err: any) {
      const message = apiErrorMessage(err, 'GST reconciliation failed');
      setGstSourceError(message);
      toast.error(message);
    } finally {
      setGstReconciliationRunning(false);
    }
  };

  const handleGenerateStatutory = async () => {
    if (!selectedClientId) {
      toast.error('Select a GST-registered client before preparing an export.');
      return;
    }
    if (!/^\d{4}-\d{2}$/.test(financialYear) || !gstinOverride.trim()) {
      toast.error('Enter the financial year and confirm the client GSTIN.');
      return;
    }
    if (
      (exportType === 'GSTR1_JSON' || exportType === 'GSTR3B_JSON') &&
      !/^(0[1-9]|1[0-2])\d{4}$/.test(taxPeriod.trim())
    ) {
      toast.error('Enter the tax period in MMYYYY format.');
      return;
    }
    const numericInputs = exportType === 'GSTR3B_JSON'
      ? [outwardTaxable, outwardCgst, outwardSgst, itcCgst, itcSgst]
      : exportType === 'GSTR9_SUMMARY'
        ? [booksTurnover, outwardCgst, outwardSgst, itcCgst, itcSgst]
        : exportType === 'GSTR9C_RECON'
          ? [booksTurnover, gstr9Turnover, outwardCgst, outwardSgst, itcCgst, itcSgst]
          : [];
    if (numericInputs.some((value) => !value.trim() || !Number.isFinite(Number(value)) || Number(value) < 0)) {
      toast.error('Enter valid, non-negative source amounts for this export.');
      return;
    }

    let invoices: unknown[] | undefined;
    if (exportType === 'GSTR1_JSON') {
      try {
        const parsed = JSON.parse(invoicesJson);
        if (!Array.isArray(parsed) || parsed.length === 0) {
          toast.error('Add at least one source invoice as a JSON array before preparing GSTR-1.');
          return;
        }
        invoices = parsed;
      } catch {
        toast.error('Enter valid invoice JSON before preparing GSTR-1.');
        return;
      }
    }

    setGenerating(true);
    try {
      const dataPayload: Record<string, unknown> = {
        financial_year: financialYear,
        gstin: gstinOverride.trim() || undefined,
      };
      if (exportType === 'GSTR1_JSON') {
        dataPayload.fp = taxPeriod;
        dataPayload.tax_period = taxPeriod;
        dataPayload.invoices = invoices;
      } else if (exportType === 'GSTR3B_JSON') {
        dataPayload.ret_period = taxPeriod;
        dataPayload.tax_period = taxPeriod;
        dataPayload.outward_taxable_value = Number(outwardTaxable || 0);
        dataPayload.outward_cgst = Number(outwardCgst || 0);
        dataPayload.outward_sgst = Number(outwardSgst || 0);
        dataPayload.itc_cgst = Number(itcCgst || 0);
        dataPayload.itc_sgst = Number(itcSgst || 0);
      } else if (exportType === 'GSTR9_SUMMARY') {
        dataPayload.tax_period = financialYear;
        dataPayload.b2b_taxable = Number(booksTurnover || 0);
        dataPayload.outward_tax_total = Number(outwardCgst || 0) + Number(outwardSgst || 0);
        dataPayload.itc_availed_3b = Number(itcCgst || 0) + Number(itcSgst || 0);
        dataPayload.itc_as_per_2b = Number(itcCgst || 0) + Number(itcSgst || 0);
      } else if (exportType === 'GSTR9C_RECON') {
        dataPayload.tax_period = financialYear;
        dataPayload.turnover_per_books = Number(booksTurnover || 0);
        dataPayload.turnover_per_gstr9 = Number(gstr9Turnover || 0);
        dataPayload.tax_payable_per_books = Number(outwardCgst || 0) + Number(outwardSgst || 0);
        dataPayload.tax_paid_per_gstr9 = Number(outwardCgst || 0) + Number(outwardSgst || 0);
        dataPayload.itc_per_books = Number(itcCgst || 0) + Number(itcSgst || 0);
        dataPayload.itc_claimed_per_gstr9 = Number(itcCgst || 0) + Number(itcSgst || 0);
      }

      const res = await statutoryApi.generate({
        export_type: exportType,
        client_id: selectedClientId || undefined,
        financial_year: financialYear,
        tax_period: exportType === 'GSTR1_JSON' || exportType === 'GSTR3B_JSON' ? taxPeriod : financialYear,
        data: dataPayload,
      });
      setLatestExport(res);
      setHistory((prev) => [res, ...prev.filter((x) => x.id !== res.id)]);
      if (res.validation_passed) {
        toast.success(`${exportType} draft generated & validated`);
      } else {
        toast.error(`${exportType} has ${res.validation_errors.length} pre-export validation error(s)`);
      }
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.response?.data?.error || 'Statutory export failed';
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

  const completedGstTasks = gstTasks.filter((t) => ['COMPLETED', 'APPROVED'].includes(t.status)).length;
  const gstCompletionPct = gstTasks.length > 0 ? Math.round((completedGstTasks / gstTasks.length) * 100) : 0;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">GST Practice Desk</h1>
            <p className="text-xs text-slate-500">
              Live GST portfolio, contextual anomaly alerts, and GSTR-1/3B/9/9C preparation
            </p>
          </div>
          <Button size="sm" variant="secondary" onClick={loadDeskData} disabled={loading}>
            Refresh Desk
          </Button>
        </div>

        {/* Live KPI Row */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <Card className="border-l-4 border-l-emerald-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Active GSTIN Clients</p>
              <p className="text-2xl font-bold text-slate-900 mt-1">{portfolio.length}</p>
              <p className="text-[11px] text-slate-500 mt-1">From live Client Master</p>
            </CardContent>
          </Card>
          <Card className="border-l-4 border-l-blue-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">GST Workflow Completion</p>
              <p className="text-2xl font-bold text-blue-700 mt-1">
                {gstTasks.length > 0 ? `${gstCompletionPct}%` : 'No GST Tasks'}
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                {completedGstTasks} of {gstTasks.length} GST tasks approved/completed
              </p>
            </CardContent>
          </Card>
          <Card className="border-l-4 border-l-amber-500">
            <CardContent className="p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Contextual Ledger Anomalies</p>
              <p className="text-2xl font-bold text-amber-700 mt-1">{anomalies.length}</p>
              <p className="text-[11px] text-slate-500 mt-1">Flagged by deterministic anomaly detector</p>
            </CardContent>
          </Card>
        </div>

        {/* Contextual Anomaly Warnings */}
        {anomalies.length > 0 && (
          <Card className="border border-amber-300 bg-amber-50/60">
            <CardHeader className="px-5 py-3 border-b border-amber-200 flex flex-row items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-700" />
              <CardTitle className="text-xs font-bold text-amber-900 uppercase tracking-wide">
                Contextual Reconciliation Anomaly Warnings ({anomalies.length})
              </CardTitle>
            </CardHeader>
            <CardContent className="p-4 space-y-2 text-xs text-amber-950">
              {anomalies.slice(0, 5).map((flag, i) => (
                <div key={i} className="flex items-center justify-between bg-white/80 px-3 py-2 rounded border border-amber-200">
                  <span>
                    <strong className="uppercase text-[10px] mr-2 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800">
                      {flag.type}
                    </strong>
                    {flag.detail}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">{flag.ref}</span>
                </div>
              ))}
            </CardContent>
          </Card>
        )}

        <Card className="border border-slate-200 shadow-sm">
          <CardHeader className="border-b border-slate-200 bg-slate-50 px-5 py-3.5">
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">GST Source Reconciliation</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5 p-5">
            <p className="rounded border border-blue-200 bg-blue-50 p-3 text-xs text-blue-900">
              Import client-provided purchase register and GSTR-2B files. TaxShield compares these user-provided records; it does not connect to or fetch data from GSTN.
            </p>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <label className="text-xs font-semibold text-slate-700">
                GST-registered client
                <select
                  value={selectedClientId}
                  onChange={(event) => handleClientChange(event.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2"
                >
                  <option value="">Select client</option>
                  {clients.map((client: any) => (
                    <option key={client.id || client._id} value={client.id || client._id}>{client.name}</option>
                  ))}
                </select>
              </label>
              <label className="text-xs font-semibold text-slate-700">
                Import purchase register (CSV or JSON)
                <input
                  type="file"
                  accept=".csv,.json,text/csv,application/json"
                  disabled={!selectedClientId || gstSourceLoading}
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    void handleGstSourceImport('books', file);
                    event.target.value = '';
                  }}
                  className="mt-1 block w-full text-xs"
                />
              </label>
              <label className="text-xs font-semibold text-slate-700">
                Import GSTR-2B extract (CSV or JSON)
                <input
                  type="file"
                  accept=".csv,.json,text/csv,application/json"
                  disabled={!selectedClientId || gstSourceLoading}
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    void handleGstSourceImport('portal_2b', file);
                    event.target.value = '';
                  }}
                  className="mt-1 block w-full text-xs"
                />
              </label>
            </div>
            {gstSourceError && <p role="alert" className="text-sm text-red-700">{gstSourceError}</p>}
            {gstSourceLoading ? (
              <p className="text-sm text-slate-500">Loading GST sources…</p>
            ) : !clients.length ? (
              <p className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                Add a GST-registered client to import and reconcile records.
              </p>
            ) : (
              <>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
                  <label className="text-xs font-semibold text-slate-700">
                    Books source
                    <select value={selectedBooksSource} onChange={(event) => setSelectedBooksSource(event.target.value)} className="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2">
                      <option value="">Select imported books</option>
                      {gstSources.filter((source) => source.source_type === 'books').map((source) => (
                        <option key={source.id} value={source.id}>{source.source_name} ({source.record_count} rows)</option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs font-semibold text-slate-700">
                    Portal source
                    <select value={selectedPortalSource} onChange={(event) => setSelectedPortalSource(event.target.value)} className="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2">
                      <option value="">Select imported portal data</option>
                      {gstSources.filter((source) => source.source_type === 'portal_2b').map((source) => (
                        <option key={source.id} value={source.id}>{source.source_name} ({source.record_count} rows)</option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs font-semibold text-slate-700">
                    Tax tolerance (₹)
                    <input type="number" min="0" step="0.01" value={gstTolerance} onChange={(event) => setGstTolerance(event.target.value)} className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
                  </label>
                  <div className="flex items-end">
                    <Button onClick={handleRunGstReconciliation} loading={gstReconciliationRunning} disabled={!selectedBooksSource || !selectedPortalSource} className="w-full">
                      Reconcile sources
                    </Button>
                  </div>
                </div>

                {activeGstRun && (
                  <div className="space-y-4 rounded border border-slate-200 p-4">
                    <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
                      <div>
                        <h3 className="font-semibold text-slate-900">Reconciliation results</h3>
                        <p className="text-xs text-slate-500">
                          {activeGstRun.books_source_name} vs {activeGstRun.portal_source_name} · {new Date(activeGstRun.created_at).toLocaleString()}
                        </p>
                      </div>
                      <Badge variant={activeGstRun.results?.exception_count ? 'medium' : 'success'}>
                        {activeGstRun.results?.exception_count || 0} exceptions
                      </Badge>
                    </div>
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-7">
                      {[
                        ['Matched', activeGstRun.results?.matched_count],
                        ['Missing in books', activeGstRun.results?.missing_in_books?.length],
                        ['Missing in portal', activeGstRun.results?.missing_in_portal_data?.length],
                        ['Tax mismatch', activeGstRun.results?.value_mismatches?.length],
                        ['GSTIN mismatch', activeGstRun.results?.gstin_mismatches?.length],
                        ['Duplicates', activeGstRun.results?.duplicates?.length],
                        ['ITC review', activeGstRun.results?.itc_review_required?.length],
                      ].map(([label, count]) => (
                        <div key={label} className="rounded bg-slate-50 p-3">
                          <p className="text-[11px] text-slate-500">{label}</p>
                          <p className="text-lg font-semibold text-slate-900">{count ?? 0}</p>
                        </div>
                      ))}
                    </div>
                    {activeGstRun.results?.exception_count === 0 ? (
                      <p className="text-sm text-emerald-700">All imported records matched within the selected tax tolerance.</p>
                    ) : (
                      <div className="space-y-2">
                        {[
                          ['Missing in books', activeGstRun.results?.missing_in_books || []],
                          ['Missing in portal', activeGstRun.results?.missing_in_portal_data || []],
                          ['Tax mismatches', activeGstRun.results?.value_mismatches || []],
                          ['GSTIN mismatches', activeGstRun.results?.gstin_mismatches || []],
                          ['Duplicate invoices', activeGstRun.results?.duplicates || []],
                        ].filter(([, entries]) => (entries as any[]).length > 0).map(([label, entries]) => (
                          <details key={label} className="rounded border border-slate-200 p-3">
                            <summary className="cursor-pointer text-sm font-medium text-slate-800">{label as string} ({(entries as any[]).length})</summary>
                            <ul className="mt-2 space-y-1 text-xs text-slate-600">
                              {(entries as any[]).slice(0, 20).map((entry, index) => (
                                <li key={index}>
                                  {entry.invoice_number || entry.item?.invoice_number || entry.books?.invoice_number || entry.portal?.invoice_number || 'Invoice'}
                                  {entry.reason ? ` — ${entry.reason}` : ''}
                                  {Number.isFinite(entry.diff) ? ` — tax difference ₹${entry.diff.toFixed(2)}` : ''}
                                </li>
                              ))}
                            </ul>
                          </details>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {gstRuns.length > 0 && (
                  <div>
                    <h3 className="mb-2 text-sm font-semibold text-slate-800">Previous reconciliation runs</h3>
                    <div className="space-y-2">
                      {gstRuns.map((run) => (
                        <button key={run.id} type="button" onClick={() => setActiveGstRun(run)} className="flex w-full flex-col justify-between gap-1 rounded border border-slate-200 px-3 py-2 text-left text-xs hover:bg-slate-50 sm:flex-row">
                          <span>{run.books_source_name} vs {run.portal_source_name}</span>
                          <span className="text-slate-500">{new Date(run.created_at).toLocaleString()} · {run.results?.matched_count || 0} matched · {run.results?.exception_count || 0} exceptions</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>

        {/* Statutory GST Preparation & Export Panel */}
        <Card className="border border-slate-200 shadow-sm bg-white">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center justify-between">
            <div className="flex items-center gap-2">
              <FileCode2 className="h-4 w-4 text-slate-700" />
              <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
                Statutory GST File Preparation (GSTR-1 / 3B / 9 / 9C)
              </CardTitle>
            </div>
            <Badge variant="medium">PREPARATION DRAFT ONLY</Badge>
          </CardHeader>
          <CardContent className="p-5 space-y-4">
            <div className="p-3 rounded border border-amber-200 bg-amber-50 text-xs text-amber-900 flex items-start gap-2">
              <ShieldAlert className="h-4 w-4 mt-0.5 shrink-0 text-amber-700" />
              <span>
                <strong>Boundary Notice:</strong> Generated files are deterministic preparation drafts only. Practitioners must validate against the official GSTN offline utility/schema before portal upload. TaxShield does not perform direct GSTN submission.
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
                  <option value="">Select a GST-registered client</option>
                  {clients.map((c) => (
                    <option key={c.id || c._id} value={c.id || c._id}>
                      {c.name} {c.gstin ? `(${c.gstin})` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Export Type</label>
                <select
                  value={exportType}
                  onChange={(e) => setExportType(e.target.value as StatutoryExportType)}
                  className="w-full border border-slate-300 rounded px-2.5 py-1.5 bg-white"
                >
                  {GST_EXPORT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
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
                <label className="block font-semibold text-slate-700 mb-1">
                  {exportType === 'GSTR1_JSON' || exportType === 'GSTR3B_JSON' ? 'Tax Period (MMYYYY)' : 'GSTIN'}
                </label>
                {exportType === 'GSTR1_JSON' || exportType === 'GSTR3B_JSON' ? (
                  <input
                    type="text"
                    value={taxPeriod}
                    onChange={(e) => setTaxPeriod(e.target.value)}
                    placeholder="MMYYYY"
                    className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                  />
                ) : (
                  <input
                    type="text"
                    value={gstinOverride}
                    onChange={(e) => setGstinOverride(e.target.value.toUpperCase())}
                    placeholder="27AABCU9603R1ZM"
                    className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                  />
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-5 gap-3 text-xs">
              {(exportType === 'GSTR1_JSON' || exportType === 'GSTR3B_JSON') && (
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">GSTIN</label>
                  <input
                    type="text"
                    value={gstinOverride}
                    onChange={(e) => setGstinOverride(e.target.value.toUpperCase())}
                    placeholder="27AABCU9603R1ZM"
                    className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                  />
                </div>
              )}
              {exportType === 'GSTR1_JSON' && (
                <div className="sm:col-span-2 lg:col-span-5">
                  <label className="block font-semibold text-slate-700 mb-1">Source invoices (JSON array)</label>
                  <textarea
                    value={invoicesJson}
                    onChange={(e) => setInvoicesJson(e.target.value)}
                    rows={4}
                    className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono text-xs"
                    placeholder='Paste source invoice records, e.g. [{"invoice_number":"INV-001","invoice_date":"2026-04-01","taxable_value":1000,"igst":180}]'
                  />
                </div>
              )}
              {exportType === 'GSTR3B_JSON' && (
                <>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">3.1(a) Taxable (₹)</label>
                    <input type="number" value={outwardTaxable} onChange={(e) => setOutwardTaxable(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Outward CGST (₹)</label>
                    <input type="number" value={outwardCgst} onChange={(e) => setOutwardCgst(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Outward SGST (₹)</label>
                    <input type="number" value={outwardSgst} onChange={(e) => setOutwardSgst(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">ITC CGST+SGST (₹)</label>
                    <input
                      type="number"
                      value={itcCgst === '' && itcSgst === '' ? '' : String(Number(itcCgst || 0) + Number(itcSgst || 0))}
                      onChange={(e) => {
                        const half = (Number(e.target.value || 0) / 2).toFixed(2);
                        setItcCgst(half);
                        setItcSgst(half);
                      }}
                      className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono"
                    />
                  </div>
                </>
              )}
              {(exportType === 'GSTR9_SUMMARY' || exportType === 'GSTR9C_RECON') && (
                <>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Books Turnover (₹)</label>
                    <input type="number" value={booksTurnover} onChange={(e) => setBooksTurnover(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                  </div>
                  {exportType === 'GSTR9C_RECON' && (
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">GSTR-9 Turnover (₹)</label>
                      <input type="number" value={gstr9Turnover} onChange={(e) => setGstr9Turnover(e.target.value)} className="w-full border border-slate-300 rounded px-2.5 py-1.5 font-mono" />
                    </div>
                  )}
                </>
              )}
            </div>

            <div className="flex items-center gap-3">
              <Button size="sm" onClick={handleGenerateStatutory} disabled={generating}>
                {generating ? 'Validating & Generating...' : `Prepare & Validate ${exportType}`}
              </Button>
              {latestExport?.validation_passed && (
                <Button size="sm" variant="secondary" onClick={() => handleDownload(latestExport)}>
                  <Download className="h-3.5 w-3.5 mr-1.5" />
                  Download {latestExport.file_format.toUpperCase()}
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
                <p className="text-[11px] text-slate-600">
                  FY: <span className="font-mono">{latestExport.financial_year}</span> | Period: <span className="font-mono">{latestExport.tax_period}</span> | Schema: <span className="font-mono">{latestExport.schema_version}</span>
                </p>
                {latestExport.validation_errors.length > 0 && (
                  <ul className="list-disc pl-5 text-rose-800 space-y-0.5">
                    {latestExport.validation_errors.map((err, i) => (
                      <li key={i}>
                        <span className="font-mono font-semibold">{err.field}</span>: {err.message}
                      </li>
                    ))}
                  </ul>
                )}
                {Object.keys(latestExport.source_refs || {}).length > 0 && (
                  <p className="text-[11px] text-slate-600 font-mono">
                    Source Refs: {JSON.stringify(latestExport.source_refs)}
                  </p>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        {/* GST Client Portfolio */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5">
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              All Clients GST Compliance Portfolio
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8"><PageLoading /></div>
            ) : portfolio.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No GST registered clients found. Register clients with GSTIN in Client Master.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                    <tr>
                      <th className="py-3 px-4">Client</th>
                      <th className="py-3 px-4">GSTIN</th>
                      <th className="py-3 px-4">Frequency</th>
                      <th className="py-3 px-4">GSTR-1</th>
                      <th className="py-3 px-4">GSTR-3B</th>
                      <th className="py-3 px-4">2B Recon</th>
                      <th className="py-3 px-4 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {portfolio.map((p) => (
                      <tr key={p.client_id} className="hover:bg-slate-50 transition-colors">
                        <td className="py-3 px-4 font-bold text-slate-900">{p.client_name}</td>
                        <td className="py-3 px-4 font-mono text-slate-700">{p.gstin}</td>
                        <td className="py-3 px-4 capitalize">{p.frequency}</td>
                        <td className="py-3 px-4">
                          <Badge variant={p.gstr1_status === 'FILED' ? 'success' : 'medium'}>
                            {p.gstr1_status}
                          </Badge>
                        </td>
                        <td className="py-3 px-4">
                          <Badge variant={p.gstr3b_status === 'FILED' ? 'success' : 'danger'}>
                            {p.gstr3b_status}
                          </Badge>
                        </td>
                        <td className="py-3 px-4">
                          <span className="flex items-center gap-1 text-emerald-700 font-semibold">
                            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                            {p.recon_status}
                          </span>
                        </td>
                        <td className="py-3 px-4 text-right">
                          <Button
                            size="sm"
                            variant="secondary"
                            className="text-xs"
                            onClick={() => {
                              setSelectedClientId(p.client_id);
                              setGstinOverride(p.gstin || '');
                              toast.success(`Selected ${p.client_name} for statutory export`);
                            }}
                          >
                            Select for Export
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

        {/* Statutory Generation History */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center gap-2">
            <History className="h-4 w-4 text-slate-600" />
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              GST Statutory Export History ({history.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {history.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">
                No GST statutory exports generated yet.
              </div>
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
