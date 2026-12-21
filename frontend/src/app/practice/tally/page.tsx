'use client';

import { useCallback, useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  Download,
  FileCode2,
  History,
  Info,
  RefreshCw,
  RotateCcw,
  Scale,
  Upload,
  XCircle,
} from 'lucide-react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import {
  tallyApi,
  TallyFormatInfo,
  TallyJob,
  TallyPreviewResponse,
  TallyReconcileResponse,
} from '@/lib/api/tally';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { PageLoading } from '@/components/ui/State';

const SAMPLE_TALLY_XML = `<ENVELOPE>
  <BODY>
    <DATA>
      <TALLYMESSAGE>
        <LEDGER NAME="HDFC Bank Current A/c">
          <PARENT>Bank Accounts</PARENT>
          <OPENINGBALANCE>150000.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <LEDGER NAME="Apex Infotech Pvt Ltd">
          <PARENT>Sundry Debtors</PARENT>
          <OPENINGBALANCE>0.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <LEDGER NAME="Office Rent">
          <PARENT>Indirect Expenses</PARENT>
          <OPENINGBALANCE>0.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER VCHTYPE="Receipt" DATE="20261015">
          <VOUCHERNUMBER>RCT-001</VOUCHERNUMBER>
          <NARRATION>Payment received against invoice INV-101</NARRATION>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>HDFC Bank Current A/c</LEDGERNAME>
            <AMOUNT>50000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Apex Infotech Pvt Ltd</LEDGERNAME>
            <AMOUNT>-50000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER VCHTYPE="Payment" DATE="20261018">
          <VOUCHERNUMBER>PMT-042</VOUCHERNUMBER>
          <NARRATION>October office rent payment</NARRATION>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Office Rent</LEDGERNAME>
            <AMOUNT>25000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>HDFC Bank Current A/c</LEDGERNAME>
            <AMOUNT>-25000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
    </DATA>
  </BODY>
</ENVELOPE>`;

const DEFAULT_FORMAT_INFO: TallyFormatInfo = {
  positioning: 'Tally Companion (XML File Exchange & Reconciliation)',
  live_sync_claimed: false,
  tested_formats: [
    'Tally Prime / Tally.ERP 9 Masters XML (<ENVELOPE><BODY>...<LEDGER>)',
    'Tally Prime / Tally.ERP 9 Daybook / Vouchers XML (<ENVELOPE><BODY>...<VOUCHER>)',
    'TaxShield Export XML (<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST>...)',
  ],
  supported_voucher_types: ['Sales', 'Purchase', 'Payment', 'Receipt', 'Journal', 'Contra', 'Credit Note', 'Debit Note'],
  limitations: [
    'File-based XML exchange only; TaxShield does not perform live TallyPrime ODBC, HTTP port 9000, or background database sync.',
    'Supports standard Ledger masters and double-entry accounting vouchers; inventory item allocations, cost-centre breakups, and payroll sub-ledgers are not imported.',
    'XML uploads larger than 10 MB or containing <!DOCTYPE / <!ENTITY declarations are rejected for XXE security.',
  ],
};

function formatInr(amount: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount || 0);
}

function extractApiError(err: any, fallback: string): string {
  const detail = err?.response?.data?.detail ?? err?.response?.data?.error;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') return detail.message || JSON.stringify(detail);
  return fallback;
}

export default function PracticeTallyPage() {
  const [clients, setClients] = useState<any[]>([]);
  const [selectedClientId, setSelectedClientId] = useState<string>('');
  const [loadingClients, setLoadingClients] = useState(true);

  const [xmlContent, setXmlContent] = useState('');
  const [strictLedgers, setStrictLedgers] = useState(false);
  const [ledgerMappings, setLedgerMappings] = useState<Record<string, string>>({});

  const [preview, setPreview] = useState<TallyPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [exportLoading, setExportLoading] = useState(false);

  const [jobs, setJobs] = useState<TallyJob[]>([]);
  const [reconcileData, setReconcileData] = useState<TallyReconcileResponse | null>(null);
  const [formatInfo, setFormatInfo] = useState<TallyFormatInfo>(DEFAULT_FORMAT_INFO);
  const [rollingBackId, setRollingBackId] = useState<string | null>(null);

  const loadClientWorkspace = useCallback(async (cid: string) => {
    if (!cid) return;
    try {
      const [jobsRes, reconRes] = await Promise.all([
        tallyApi.listJobs(cid),
        tallyApi.reconcile(cid),
      ]);
      setJobs(jobsRes.jobs || []);
      setReconcileData(reconRes);
      if (reconRes.format_info) setFormatInfo(reconRes.format_info);
      else if (jobsRes.format_info) setFormatInfo(jobsRes.format_info);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to load Tally jobs & reconciliation'));
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      setLoadingClients(true);
      try {
        const list = await api.getPracticeClients();
        if (!active) return;
        const arr = Array.isArray(list) ? list : [];
        setClients(arr);
        if (arr.length > 0) {
          const firstId = String(arr[0].id || arr[0]._id);
          setSelectedClientId(firstId);
        }
      } catch {
        if (active) toast.error('Failed to load clients');
      } finally {
        if (active) setLoadingClients(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (selectedClientId) {
      setPreview(null);
      setLedgerMappings({});
      loadClientWorkspace(selectedClientId);
    }
  }, [selectedClientId, loadClientWorkspace]);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      toast.error('XML file exceeds 10 MB limit');
      return;
    }
    const text = await file.text();
    setXmlContent(text);
    setPreview(null);
    toast.success(`Loaded ${file.name}`);
  };

  const handlePreview = async () => {
    if (!selectedClientId) {
      toast.error('Select a client first');
      return;
    }
    if (!xmlContent.trim()) {
      toast.error('Upload or paste Tally XML first');
      return;
    }
    setPreviewLoading(true);
    try {
      const res = await tallyApi.preview({
        client_id: selectedClientId,
        xml_content: xmlContent,
        ledger_mappings: ledgerMappings,
        strict_ledgers: strictLedgers,
      });
      setPreview(res);
      setLedgerMappings(res.suggested_mappings || {});
      if (res.format_info) setFormatInfo(res.format_info);
      await loadClientWorkspace(selectedClientId);
      if (res.errors.length > 0) {
        toast.error(`Preview parsed with ${res.errors.length} validation error(s)`);
      } else {
        toast.success(`Preview ready: ${res.valid_vouchers_count} valid voucher(s)`);
      }
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to preview Tally XML'));
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleConfirm = async () => {
    if (!selectedClientId || !preview) return;
    setConfirmLoading(true);
    try {
      const res = await tallyApi.confirm({
        client_id: selectedClientId,
        job_id: preview.job_id,
        xml_content: xmlContent,
        ledger_mappings: ledgerMappings,
        strict_ledgers: strictLedgers,
        skip_invalid_vouchers: true,
      });
      toast.success(
        `Imported ${res.imported_journals_count} journal(s) and synced ${res.upserted_accounts_count} COA account(s)`
      );
      setPreview(null);
      await loadClientWorkspace(selectedClientId);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to confirm Tally import'));
    } finally {
      setConfirmLoading(false);
    }
  };

  const handleExportXml = async () => {
    if (!selectedClientId) {
      toast.error('Select a client first');
      return;
    }
    setExportLoading(true);
    try {
      const res = await tallyApi.exportXml({
        client_id: selectedClientId,
        include_masters: true,
      });
      const blob = new Blob([res.xml_content], { type: 'application/xml;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = res.filename || `tally-export-${selectedClientId}.xml`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(`Exported ${res.vouchers_count} voucher(s) to Tally XML`);
      await loadClientWorkspace(selectedClientId);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to export Tally XML'));
    } finally {
      setExportLoading(false);
    }
  };

  const handleRollback = async (jobId: string) => {
    if (!window.confirm('Roll back this confirmed Tally import? Imported journals will be removed from client books.')) {
      return;
    }
    setRollingBackId(jobId);
    try {
      const res = await tallyApi.rollbackJob(jobId);
      toast.success(`Rolled back ${res.removed_journals_count} journal(s)`);
      await loadClientWorkspace(selectedClientId);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Rollback failed'));
    } finally {
      setRollingBackId(null);
    }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h1 className="text-2xl font-bold text-slate-900">Tally Companion — XML Round-Trip</h1>
              <Badge variant="info">File Exchange Companion (Not Live TallyPrime ODBC Sync)</Badge>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Import Tally Prime / ERP 9 XML masters & vouchers into TaxShield Chart of Accounts, reconcile Trial Balance totals, and export journals back to Tally XML.
            </p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => selectedClientId && loadClientWorkspace(selectedClientId)}
              disabled={!selectedClientId}
            >
              <RefreshCw className="h-4 w-4 mr-1.5" />
              Refresh Recon
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={handleExportXml}
              loading={exportLoading}
              disabled={!selectedClientId}
            >
              <Download className="h-4 w-4 mr-1.5" />
              Export Tally XML
            </Button>
          </div>
        </div>

        {loadingClients ? (
          <PageLoading label="Loading client workspaces…" />
        ) : clients.length === 0 ? (
          <Card className="border border-slate-200">
            <CardContent className="py-10 text-center text-sm text-slate-600">
              No clients found. Create a client in <strong>Clients</strong> first before importing or exporting Tally XML.
            </CardContent>
          </Card>
        ) : (
          <>
            {/* Client Selector + XML Upload Card */}
            <Card className="border border-slate-200 shadow-sm">
              <CardHeader className="pb-3 border-b border-slate-100">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                    <ArrowLeftRight className="h-4 w-4 text-primary-600" />
                    1. Select Client & Upload Tally XML
                  </CardTitle>
                  <div className="flex items-center gap-3 flex-wrap">
                    <select
                      aria-label="Select client"
                      value={selectedClientId}
                      onChange={(e) => setSelectedClientId(e.target.value)}
                      className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs bg-white font-medium text-slate-800"
                    >
                      {clients.map((c) => {
                        const cid = String(c.id || c._id);
                        return (
                          <option key={cid} value={cid}>
                            {c.name} {c.pan ? `(${c.pan})` : ''}
                          </option>
                        );
                      })}
                    </select>
                    <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={strictLedgers}
                        onChange={(e) => setStrictLedgers(e.target.checked)}
                        className="rounded border-slate-300"
                      />
                      Strict ledger validation
                    </label>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="pt-4 space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                  <label className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-slate-50 hover:bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-800 cursor-pointer">
                    <Upload className="h-3.5 w-3.5" />
                    Choose .XML File (max 10 MB)
                    <input
                      type="file"
                      accept=".xml,text/xml,application/xml"
                      onChange={handleFileUpload}
                      className="hidden"
                    />
                  </label>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setXmlContent(SAMPLE_TALLY_XML);
                      setPreview(null);
                      toast.success('Loaded sample Tally XML');
                    }}
                  >
                    <FileCode2 className="h-3.5 w-3.5 mr-1.5" />
                    Load Sample Tally XML
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={handlePreview}
                    loading={previewLoading}
                    disabled={!xmlContent.trim()}
                  >
                    Preview & Validate XML
                  </Button>
                </div>

                <textarea
                  aria-label="Tally XML payload"
                  rows={6}
                  value={xmlContent}
                  onChange={(e) => setXmlContent(e.target.value)}
                  placeholder="Paste Tally Prime <ENVELOPE>...</ENVELOPE> XML here or upload an .xml file above..."
                  className="w-full rounded-lg border border-slate-300 p-3 font-mono text-xs text-slate-800 focus:outline-none focus:ring-2 focus:ring-primary-500"
                />
              </CardContent>
            </Card>

            {/* Preview Results */}
            {preview && (
              <Card className="border-2 border-primary-500 shadow-md">
                <CardHeader className="bg-primary-50/50 border-b border-primary-100 pb-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <CardTitle className="text-sm font-bold text-slate-900">
                      2. Import Preview & COA Ledger Mapping (Job #{preview.job_id.slice(-6)})
                    </CardTitle>
                    <div className="flex items-center gap-2">
                      <Badge variant="info">{preview.ledgers_found} Ledgers</Badge>
                      <Badge variant="success">{preview.valid_vouchers_count} Valid Vouchers</Badge>
                      {preview.duplicate_count > 0 && (
                        <Badge variant="warning">{preview.duplicate_count} Duplicates Skipped</Badge>
                      )}
                      {preview.unbalanced_count > 0 && (
                        <Badge variant="danger">{preview.unbalanced_count} Unbalanced</Badge>
                      )}
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={handleConfirm}
                        loading={confirmLoading}
                        disabled={preview.valid_vouchers_count === 0 && preview.ledgers_found === 0}
                      >
                        <CheckCircle2 className="h-4 w-4 mr-1.5" />
                        Confirm Import
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="pt-4 space-y-5">
                  {/* Errors & Warnings */}
                  {preview.errors.length > 0 && (
                    <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 space-y-1">
                      <div className="flex items-center gap-1.5 text-xs font-bold text-rose-800">
                        <XCircle className="h-4 w-4" /> Validation Errors ({preview.errors.length})
                      </div>
                      <ul className="list-disc pl-5 text-xs text-rose-700 space-y-0.5">
                        {preview.errors.map((e, i) => (
                          <li key={i}>
                            <span className="font-mono font-semibold">[{e.code}]</span> {e.message}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {preview.warnings.length > 0 && (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 space-y-1">
                      <div className="flex items-center gap-1.5 text-xs font-bold text-amber-900">
                        <AlertTriangle className="h-4 w-4" /> Warnings ({preview.warnings.length})
                      </div>
                      <ul className="list-disc pl-5 text-xs text-amber-800 space-y-0.5">
                        {preview.warnings.map((w, i) => (
                          <li key={i}>{w}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Ledger Mapping Table */}
                  {preview.ledgers.length > 0 && (
                    <div>
                      <h3 className="text-xs font-bold uppercase text-slate-600 mb-2">
                        Ledger Masters → TaxShield Chart of Accounts Mapping
                      </h3>
                      <div className="overflow-x-auto border border-slate-200 rounded-lg">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                            <tr>
                              <th className="py-2 px-3">Tally Ledger</th>
                              <th className="py-2 px-3">Tally Parent</th>
                              <th className="py-2 px-3">Type</th>
                              <th className="py-2 px-3 text-right">Opening Bal</th>
                              <th className="py-2 px-3">Mapped TaxShield COA</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {preview.ledgers.map((l) => (
                              <tr key={l.name}>
                                <td className="py-2 px-3 font-medium text-slate-900">{l.name}</td>
                                <td className="py-2 px-3 text-slate-600">{l.tally_parent}</td>
                                <td className="py-2 px-3 capitalize">{l.account_type}</td>
                                <td className="py-2 px-3 text-right font-mono">
                                  {formatInr(l.opening_balance)} ({l.balance_type === 'credit' ? 'Cr' : 'Dr'})
                                </td>
                                <td className="py-2 px-3">
                                  <select
                                    aria-label={`COA mapping for ${l.name}`}
                                    value={ledgerMappings[l.name] || l.suggested_coa_code}
                                    onChange={(e) =>
                                      setLedgerMappings((prev) => ({
                                        ...prev,
                                        [l.name]: e.target.value,
                                      }))
                                    }
                                    className="rounded border border-slate-300 px-2 py-1 text-xs bg-white"
                                  >
                                    {preview.coa_options.map((opt) => (
                                      <option key={opt.code} value={opt.code}>
                                        {opt.code} — {opt.name} ({opt.type})
                                      </option>
                                    ))}
                                  </select>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* Vouchers Preview Table */}
                  {preview.vouchers.length > 0 && (
                    <div>
                      <h3 className="text-xs font-bold uppercase text-slate-600 mb-2">
                        Vouchers Preview ({preview.vouchers.length})
                      </h3>
                      <div className="overflow-x-auto border border-slate-200 rounded-lg">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                            <tr>
                              <th className="py-2 px-3">Voucher #</th>
                              <th className="py-2 px-3">Date</th>
                              <th className="py-2 px-3">Type</th>
                              <th className="py-2 px-3">Narration</th>
                              <th className="py-2 px-3 text-right">Debit</th>
                              <th className="py-2 px-3 text-right">Credit</th>
                              <th className="py-2 px-3">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {preview.vouchers.map((v, idx) => (
                              <tr key={`${v.voucher_number}-${idx}`}>
                                <td className="py-2 px-3 font-mono font-semibold text-slate-900">
                                  {v.voucher_number || `#${idx + 1}`}
                                </td>
                                <td className="py-2 px-3 font-mono">{v.date || '—'}</td>
                                <td className="py-2 px-3">{v.voucher_type}</td>
                                <td className="py-2 px-3 text-slate-600 max-w-xs truncate">
                                  {v.narration || '—'}
                                </td>
                                <td className="py-2 px-3 text-right font-mono">{formatInr(v.total_debit)}</td>
                                <td className="py-2 px-3 text-right font-mono">{formatInr(v.total_credit)}</td>
                                <td className="py-2 px-3">
                                  {v.has_errors || !v.is_balanced ? (
                                    <Badge variant="danger">Error / Unbalanced</Badge>
                                  ) : v.is_duplicate ? (
                                    <Badge variant="warning">Duplicate</Badge>
                                  ) : (
                                    <Badge variant="success">Valid</Badge>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            )}

            {/* Reconciliation Summary Card */}
            {reconcileData && (
              <Card className="border border-slate-200 shadow-sm">
                <CardHeader className="pb-2 border-b border-slate-100">
                  <div className="flex items-center justify-between gap-2">
                    <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                      <Scale className="h-4 w-4 text-emerald-600" />
                      Reconciliation Summary — {reconcileData.client_name || 'Selected Client'}
                    </CardTitle>
                    <Badge variant={reconcileData.reconciliation.reconciled ? 'success' : 'warning'}>
                      {reconcileData.reconciliation.reconciled ? 'RECONCILED' : 'VARIANCE DETECTED'}
                    </Badge>
                  </div>
                </CardHeader>
                <CardContent className="pt-4 space-y-4">
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-slate-500">Tally Imported Debit</p>
                      <p className="text-base font-bold text-slate-900 mt-0.5">
                        {formatInr(reconcileData.reconciliation.tally_total_debit)}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-slate-500">TaxShield Books Debit</p>
                      <p className="text-base font-bold text-slate-900 mt-0.5">
                        {formatInr(reconcileData.reconciliation.books_total_debit)}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-slate-500">TaxShield Books Credit</p>
                      <p className="text-base font-bold text-slate-900 mt-0.5">
                        {formatInr(reconcileData.reconciliation.books_total_credit)}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-slate-500">Debit Variance</p>
                      <p className="text-base font-bold text-slate-900 mt-0.5">
                        {formatInr(reconcileData.reconciliation.difference_debit)}
                      </p>
                    </div>
                  </div>

                  {reconcileData.trial_balance?.rows?.length > 0 && (
                    <div className="overflow-x-auto border border-slate-200 rounded-lg">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                          <tr>
                            <th className="py-2 px-3">COA Code</th>
                            <th className="py-2 px-3">Account Name</th>
                            <th className="py-2 px-3">Category</th>
                            <th className="py-2 px-3 text-right">Debit</th>
                            <th className="py-2 px-3 text-right">Credit</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {reconcileData.trial_balance.rows.map((r) => (
                            <tr key={r.code}>
                              <td className="py-2 px-3 font-mono text-slate-700">{r.code}</td>
                              <td className="py-2 px-3 font-medium text-slate-900">{r.name}</td>
                              <td className="py-2 px-3 capitalize text-slate-600">{r.type}</td>
                              <td className="py-2 px-3 text-right font-mono">{formatInr(r.debit)}</td>
                              <td className="py-2 px-3 text-right font-mono">{formatInr(r.credit)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>
            )}

            {/* Job History with Rollback */}
            <Card className="border border-slate-200 shadow-sm overflow-hidden">
              <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 mb-0">
                <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                  <History className="h-4 w-4 text-slate-600" />
                  Import & Export Job History ({jobs.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="p-0">
                {jobs.length === 0 ? (
                  <div className="p-8 text-center text-xs text-slate-500">
                    No Tally import or export jobs recorded for this client yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                        <tr>
                          <th className="py-2.5 px-4">Direction</th>
                          <th className="py-2.5 px-4">Status</th>
                          <th className="py-2.5 px-4 text-center">Ledgers</th>
                          <th className="py-2.5 px-4 text-center">Vouchers</th>
                          <th className="py-2.5 px-4">Created</th>
                          <th className="py-2.5 px-4 text-right">Recovery</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {jobs.map((j) => (
                          <tr key={j.id} className="hover:bg-slate-50">
                            <td className="py-2.5 px-4 uppercase font-semibold text-slate-800">
                              {j.direction}
                            </td>
                            <td className="py-2.5 px-4">
                              <Badge
                                variant={
                                  j.status === 'CONFIRMED'
                                    ? 'success'
                                    : j.status === 'ROLLED_BACK'
                                    ? 'warning'
                                    : j.status === 'FAILED'
                                    ? 'danger'
                                    : 'info'
                                }
                              >
                                {j.status}
                              </Badge>
                            </td>
                            <td className="py-2.5 px-4 text-center">{j.ledgers_count}</td>
                            <td className="py-2.5 px-4 text-center">{j.vouchers_count}</td>
                            <td className="py-2.5 px-4 text-slate-500 font-mono">
                              {j.created_at ? new Date(j.created_at).toLocaleString() : '—'}
                            </td>
                            <td className="py-2.5 px-4 text-right">
                              {j.direction === 'import' && j.status === 'CONFIRMED' && (
                                <Button
                                  size="sm"
                                  variant="danger"
                                  loading={rollingBackId === j.id}
                                  onClick={() => handleRollback(j.id)}
                                >
                                  <RotateCcw className="h-3.5 w-3.5 mr-1" />
                                  Rollback
                                </Button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Honest Positioning, Tested XML Formats & Limitations */}
            <Card className="border border-slate-200 bg-slate-50/70">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                  <Info className="h-4 w-4 text-blue-600" />
                  Tested XML Formats & Limitations (Tally Companion — Not Live TallyPrime ODBC Sync)
                </CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs text-slate-700">
                <div>
                  <h4 className="font-semibold text-slate-900 mb-1.5">Tested XML Formats</h4>
                  <ul className="list-disc pl-4 space-y-1">
                    {formatInfo.tested_formats.map((f, i) => (
                      <li key={i} className="font-mono text-[11px]">{f}</li>
                    ))}
                  </ul>
                  <p className="mt-2 text-slate-600">
                    <strong>Supported Voucher Types:</strong> {formatInfo.supported_voucher_types.join(', ')}
                  </p>
                </div>
                <div>
                  <h4 className="font-semibold text-slate-900 mb-1.5">Explicit Limitations</h4>
                  <ul className="list-disc pl-4 space-y-1">
                    {formatInfo.limitations.map((lim, i) => (
                      <li key={i}>{lim}</li>
                    ))}
                  </ul>
                </div>
              </CardContent>
            </Card>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
