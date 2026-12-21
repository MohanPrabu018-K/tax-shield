'use client';

import { useCallback, useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { statutoryApi, StatutoryExportRecord, StatutoryExportType } from '@/lib/api/statutory';
import { proApi, extractApiError, ClientOption } from '@/lib/api/pro';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { EmptyState, ErrorState, PageLoading } from '@/components/ui/State';
import { FileJson, Download } from 'lucide-react';
import toast from 'react-hot-toast';

const TYPES: StatutoryExportType[] = [
  'ITR_JSON', 'TDS_FVU', 'GSTR1_JSON', 'GSTR3B_JSON', 'GSTR9_SUMMARY', 'GSTR9C_RECON', 'FORM_3CD_WORKPAPER',
];

const SAMPLE_DATA: Record<string, string> = {
  ITR_JSON: JSON.stringify({ salary: 1200000, other_sources: 50000, deductions: 150000, tds_paid: 80000, regime: 'new', itr_form: 'ITR-1', pan: 'AABCA1234F' }, null, 2),
  GSTR1_JSON: JSON.stringify({ gstin: '27AABCA1234F1Z5', fp: '092025', b2b: [], b2cl: [], b2cs: [] }, null, 2),
  GSTR3B_JSON: JSON.stringify({ gstin: '27AABCA1234F1Z5', ret_period: '092025', supp_details: [] }, null, 2),
  TDS_FVU: JSON.stringify({ tan: 'MUMT12345A', quarter: 'Q2', form_type: '26Q', deductee_rows: [] }, null, 2),
  GSTR9_SUMMARY: JSON.stringify({ gstin: '27AABCA1234F1Z5', fy: '2024-25' }, null, 2),
  GSTR9C_RECON: JSON.stringify({ gstin: '27AABCA1234F1Z5', fy: '2024-25', turnover_book: 0, turnover_gstr9: 0 }, null, 2),
  FORM_3CD_WORKPAPER: JSON.stringify({ pan: 'AABCA1234F', turnover: 0, clauses: [] }, null, 2),
};

export default function StatutoryExportsPage() {
  const [history, setHistory] = useState<StatutoryExportRecord[]>([]);
  const [clients, setClients] = useState<ClientOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [exportType, setExportType] = useState<StatutoryExportType>('ITR_JSON');
  const [clientId, setClientId] = useState('');
  const [financialYear, setFinancialYear] = useState('2025-26');
  const [taxPeriod, setTaxPeriod] = useState('');
  const [dataText, setDataText] = useState(SAMPLE_DATA.ITR_JSON);
  const [busy, setBusy] = useState(false);
  const [lastResult, setLastResult] = useState<StatutoryExportRecord | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [h, cl] = await Promise.all([
        statutoryApi.listHistory({ limit: 50 }),
        proApi.getClients().catch(() => []),
      ]);
      setHistory(h.items || []); setClients(cl as ClientOption[]);
    } catch (err) { setError(extractApiError(err, 'Failed to load statutory exports (Professional plan required).')); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const changeType = (t: StatutoryExportType) => {
    setExportType(t);
    setDataText(SAMPLE_DATA[t] || '{}');
    setLastResult(null);
  };

  const generate = async () => {
    let data: Record<string, unknown>;
    try { data = JSON.parse(dataText || '{}'); }
    catch { toast.error('Source data must be valid JSON'); return; }
    setBusy(true);
    try {
      const rec = await statutoryApi.generate({
        export_type: exportType, client_id: clientId || undefined,
        financial_year: financialYear, tax_period: taxPeriod || undefined, data,
      });
      setLastResult(rec);
      if (rec.validation_passed) toast.success('Validated draft generated — still NOT portal-ready; verify against the official utility before filing');
      else toast.error(`Validation failed with ${(rec.validation_errors || []).length} error(s) — see details below`);
      load();
    } catch (err) { toast.error(extractApiError(err, 'Generation failed')); }
    finally { setBusy(false); }
  };

  if (loading) return <DashboardLayout><PageLoading /></DashboardLayout>;
  if (error) return <DashboardLayout><ErrorState message={error} onRetry={load} /></DashboardLayout>;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2"><FileJson className="h-6 w-6" /> Tax Return &amp; Statutory File Preparation</h1>
          <p className="text-sm text-gray-500 mt-1">Schema-validated preparation drafts (ITR JSON, TDS FVU-ready, GSTR-1/3B, GSTR-9/9C, Form 3CD workpapers) with pre-export validation, source references and generation history. TaxShield does <strong>not</strong> file directly with any government portal.</p>
        </div>

        <Card>
          <CardHeader><CardTitle>Generate preparation draft</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div className="grid md:grid-cols-4 gap-3">
              <Select label="Export type" value={exportType} onChange={(e) => changeType(e.target.value as StatutoryExportType)} options={TYPES.map((t) => ({ value: t, label: t }))} />
              <Select label="Client (optional)" value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="Use payload identifiers" options={clients.map((c) => ({ value: c.id, label: c.name }))} />
              <Input label="Financial year" value={financialYear} onChange={(e) => setFinancialYear(e.target.value)} />
              <Input label="Tax period (optional)" value={taxPeriod} onChange={(e) => setTaxPeriod(e.target.value)} placeholder="e.g. 092025" />
            </div>
            <label className="block text-sm font-medium text-gray-700">Source data (JSON — client books/tax data are hydrated from TaxShield where linked)</label>
            <textarea value={dataText} onChange={(e) => setDataText(e.target.value)} rows={8}
              className="w-full border rounded-lg p-2.5 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-primary-500" />
            <Button loading={busy} onClick={generate}>Validate &amp; generate draft</Button>

            {lastResult && (
              <div className={`rounded-lg border p-3 text-sm ${lastResult.validation_passed ? 'bg-emerald-50 border-emerald-200' : 'bg-red-50 border-red-200'}`}>
                <p className="font-medium">
                  {lastResult.export_type} · {lastResult.validation_status} · Schema {lastResult.schema_version}
                </p>
                <p className="text-xs text-gray-600 mt-1">{lastResult.disclaimer}</p>
                {(lastResult.validation_errors || []).length > 0 && (
                  <ul className="mt-2 text-xs space-y-1">
                    {lastResult.validation_errors.map((e, i) => (
                      <li key={i}><strong>{e.field}</strong> [{e.code}] {e.message}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Generation history</CardTitle></CardHeader>
          <CardContent className="p-0">
            {history.length === 0 ? (
              <EmptyState title="No statutory files generated yet" body="Generated drafts with validation results and source references appear here." />
            ) : (
              <div className="divide-y">
                {history.map((h) => (
                  <div key={h.id} className="p-4 flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-sm font-medium">{h.export_type} <span className="text-gray-400">· {h.client_name || '—'} · FY {h.financial_year} · {h.tax_period}</span></p>
                      <p className="text-xs text-gray-500">{new Date(h.created_at).toLocaleString()} · Schema {h.schema_version}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge variant={h.validation_passed ? 'success' : 'danger'}>{h.validation_status}</Badge>
                      <Button size="sm" variant="secondary" disabled={!h.validation_passed}
                        onClick={() => statutoryApi.downloadFile(h.id, `${h.export_type}.json`).catch(() => toast.error('Only validated drafts can be downloaded'))}>
                        <Download className="h-3.5 w-3.5 mr-1" /> Draft file
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </DashboardLayout>
  );
}
