'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import {
  migrationApi,
  MigrationConfirmResponse,
  MigrationJob,
  MigrationPreviewResponse,
} from '@/lib/api/migration';
import { Card, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Badge } from '@/components/ui/Badge';
import { Modal } from '@/components/ui/Modal';
import { PageLoading } from '@/components/ui/State';
import {
  Plus,
  Search,
  AlertTriangle,
  ChevronRight,
  Upload,
  Download,
  FileSpreadsheet,
  History,
  CheckCircle2,
  XCircle,
  CopyCheck,
  X,
} from 'lucide-react';
import toast from 'react-hot-toast';

export default function ClientMasterPage() {
  const [clients, setClients] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [selectedTag, setSelectedTag] = useState('');
  const [selectedClient360, setSelectedClient360] = useState<any>(null);
  const [activeTab, setActiveTab] = useState('overview');

  // Add Client Modal
  const [showAddModal, setShowAddModal] = useState(false);
  const [name, setName] = useState('');
  const [entityType, setEntityType] = useState('pvt_ltd');
  const [pan, setPan] = useState('');
  const [gstin, setGstin] = useState('');
  const [tan, setTan] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [assignedAccountant, setAssignedAccountant] = useState('Rahul Verma');
  const [responsiblePartner, setResponsiblePartner] = useState('CA Kailash Nath');

  // Bulk Migration Modal & History Drawer
  const [showBulkModal, setShowBulkModal] = useState(false);
  const [showHistoryDrawer, setShowHistoryDrawer] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [csvText, setCsvText] = useState('');
  const [showCsvPaste, setShowCsvPaste] = useState(false);
  const [fieldMapping, setFieldMapping] = useState<Record<string, string>>({});
  const [previewData, setPreviewData] = useState<MigrationPreviewResponse | null>(null);
  const [confirmSummary, setConfirmSummary] = useState<MigrationConfirmResponse | null>(null);
  const [skipDuplicates, setSkipDuplicates] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState<'csv' | 'xlsx' | null>(null);
  const [migrationJobs, setMigrationJobs] = useState<MigrationJob[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadClients = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await api.getPracticeClients({ search, tag: selectedTag });
      setClients(rows || []);
    } catch {
      toast.error('Failed to load clients');
    } finally {
      setLoading(false);
    }
  }, [search, selectedTag]);

  useEffect(() => {
    loadClients();
  }, [loadClients]);

  const loadMigrationJobs = useCallback(async () => {
    setHistoryLoading(true);
    try {
      const res = await migrationApi.listJobs();
      setMigrationJobs(res.jobs || []);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      const msg = typeof detail === 'string' ? detail : detail?.message || 'Failed to load migration history';
      toast.error(msg);
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const handleOpenHistoryDrawer = () => {
    setShowHistoryDrawer(true);
    loadMigrationJobs();
  };

  const handleResetBulkModal = () => {
    setSelectedFile(null);
    setCsvText('');
    setShowCsvPaste(false);
    setFieldMapping({});
    setPreviewData(null);
    setConfirmSummary(null);
    setSkipDuplicates(false);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleDownloadTemplate = async (format: 'csv' | 'xlsx') => {
    setDownloadingFmt(format);
    try {
      const blob = await migrationApi.downloadTemplate(format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `taxshield_client_import_template.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(`Downloaded ${format.toUpperCase()} template`);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      const msg = typeof detail === 'string' ? detail : detail?.message || `Failed to download ${format.toUpperCase()} template`;
      toast.error(msg);
    } finally {
      setDownloadingFmt(null);
    }
  };

  const handleRunPreview = async (overrideMapping?: Record<string, string>) => {
    setPreviewLoading(true);
    setConfirmSummary(null);
    try {
      let res: MigrationPreviewResponse;
      if (previewData && overrideMapping) {
        res = await migrationApi.previewPayload({
          job_id: previewData.job_id,
          field_mapping: overrideMapping,
        });
      } else if (selectedFile) {
        res = await migrationApi.previewFile(selectedFile, overrideMapping);
      } else if (csvText.trim()) {
        res = await migrationApi.previewPayload({
          csv_text: csvText,
          filename: 'pasted_clients.csv',
          field_mapping: overrideMapping,
        });
      } else {
        toast.error('Select a CSV/XLSX file or paste CSV rows first');
        return;
      }
      setPreviewData(res);
      setFieldMapping(res.field_mapping || {});
      toast.success(`Previewed ${res.total_rows} row(s): ${res.valid_rows} valid`);
    } catch (err: any) {
      const detail = err?.response?.data?.detail || err?.response?.data?.error;
      const msg = typeof detail === 'string' ? detail : detail?.message || 'Failed to preview import file';
      toast.error(msg);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleConfirmImport = async () => {
    if (!previewData) return;
    setConfirmLoading(true);
    try {
      const res = await migrationApi.confirm({
        job_id: previewData.job_id,
        duplicate_policy: skipDuplicates ? 'skip' : 'error',
        skip_duplicates: skipDuplicates,
        field_mapping: fieldMapping,
      });
      setConfirmSummary(res);
      toast.success(`Imported ${res.created_count} client(s) successfully`);
      loadClients();
      if (showHistoryDrawer) {
        loadMigrationJobs();
      }
    } catch (err: any) {
      const detail = err?.response?.data?.detail || err?.response?.data?.error;
      const msg =
        typeof detail === 'string'
          ? detail
          : detail?.message || 'Failed to confirm bulk import';
      toast.error(msg);
    } finally {
      setConfirmLoading(false);
    }
  };

  const handleCreateClient = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createPracticeClient({
        name,
        entity_type: entityType,
        pan,
        gstin,
        tan,
        email,
        phone,
        assigned_accountant: assignedAccountant,
        responsible_partner: responsiblePartner,
      });
      toast.success('Client registered in Master Repository');
      setShowAddModal(false);
      setName('');
      setPan('');
      setGstin('');
      setTan('');
      loadClients();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to create client');
    }
  };

  const handleOpen360 = async (client: any) => {
    try {
      const full = await api.getClient360(client.id || client._id);
      setSelectedClient360(full);
      setActiveTab('overview');
    } catch {
      toast.error('Failed to load 360 profile');
    }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">Client Master 360°</h1>
            <p className="text-xs text-slate-500">
              Comprehensive legal entity registry, statutory registrations and 360-degree workspaces
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="secondary" onClick={handleOpenHistoryDrawer}>
              <History className="h-4 w-4 mr-1.5" />
              Import History
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                handleResetBulkModal();
                setShowBulkModal(true);
              }}
            >
              <Upload className="h-4 w-4 mr-1.5" />
              Bulk Import (CSV/Excel)
            </Button>
            <Button
              size="sm"
              onClick={() => setShowAddModal(true)}
              className="bg-emerald-600 hover:bg-emerald-500 text-white"
            >
              <Plus className="h-4 w-4 mr-1.5" />
              Add New Client
            </Button>
          </div>
        </div>

        {/* Post-import Summary Banner on Page */}
        {confirmSummary && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
              <div>
                <p className="font-bold text-emerald-900">
                  Bulk Migration Complete — {confirmSummary.filename}
                </p>
                <p className="text-emerald-800 mt-0.5">
                  Created <strong>{confirmSummary.created_count}</strong> new client(s) • Skipped{' '}
                  <strong>{confirmSummary.skipped_duplicates}</strong> duplicate(s) (never overwritten) •{' '}
                  <strong>{confirmSummary.error_count}</strong> error row(s)
                </p>
              </div>
            </div>
            <button
              onClick={() => setConfirmSummary(null)}
              className="text-emerald-700 hover:text-emerald-900 self-end sm:self-center"
              aria-label="Dismiss migration summary"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Filters */}
        <div className="flex flex-col sm:flex-row items-center gap-3">
          <div className="relative flex-1 w-full">
            <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
            <input
              type="text"
              placeholder="Search clients by name, PAN or GSTIN..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full text-xs pl-9 pr-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-emerald-500"
            />
          </div>
          <div className="flex items-center gap-1.5 overflow-x-auto w-full sm:w-auto">
            {['', 'High Priority', 'GST Monthly', 'Audit Applicable', 'Active'].map((t) => (
              <button
                key={t}
                onClick={() => setSelectedTag(t)}
                className={`text-xs px-2.5 py-1 rounded-md font-medium whitespace-nowrap transition-colors ${
                  selectedTag === t
                    ? 'bg-slate-800 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {t || 'All Tags'}
              </button>
            ))}
          </div>
        </div>

        {/* Client Master Table */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8">
                <PageLoading />
              </div>
            ) : clients.length === 0 ? (
              <div className="p-12 text-center text-slate-500 text-xs">
                No clients found matching criteria. Click &quot;Add New Client&quot; or &quot;Bulk Import
                (CSV/Excel)&quot; to onboard your clients.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase font-semibold">
                    <tr>
                      <th className="py-3 px-4">Client Name & Code</th>
                      <th className="py-3 px-4">Constitution</th>
                      <th className="py-3 px-4">PAN / TAN</th>
                      <th className="py-3 px-4">GSTIN</th>
                      <th className="py-3 px-4">Engagement Team</th>
                      <th className="py-3 px-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {clients.map((c) => (
                      <tr key={c.id || c._id} className="hover:bg-slate-50/80 transition-colors">
                        <td className="py-3 px-4">
                          <p className="font-bold text-slate-900">{c.name}</p>
                          <span className="text-[10px] text-slate-400 font-mono">{c.client_code}</span>
                        </td>
                        <td className="py-3 px-4">
                          <span className="capitalize px-2 py-0.5 rounded text-[10px] font-semibold bg-slate-100 text-slate-700">
                            {c.entity_type?.replace('_', ' ')}
                          </span>
                        </td>
                        <td className="py-3 px-4 font-mono text-[11px]">
                          <div>
                            PAN: <span className="font-semibold text-slate-800">{c.pan || '—'}</span>
                          </div>
                          {c.tan && <div className="text-slate-500 text-[10px]">TAN: {c.tan}</div>}
                        </td>
                        <td className="py-3 px-4 font-mono text-[11px]">
                          {c.gstin ? (
                            <span className="font-semibold text-slate-800">{c.gstin}</span>
                          ) : (
                            <span className="text-slate-400 italic">Unregistered</span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-[11px]">
                          <p className="text-slate-800 font-medium">CA: {c.responsible_partner || 'CA Kailash'}</p>
                          <p className="text-slate-500">Staff: {c.assigned_accountant || 'Rahul'}</p>
                        </td>
                        <td className="py-3 px-4 text-right">
                          <Button size="sm" variant="secondary" onClick={() => handleOpen360(c)} className="text-xs">
                            360° Profile
                            <ChevronRight className="h-3.5 w-3.5 ml-1" />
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

        {/* Bulk Import (CSV/Excel) Modal */}
        <Modal
          isOpen={showBulkModal}
          onClose={() => setShowBulkModal(false)}
          title="Bulk Client Onboarding & Migration (CSV / Excel)"
          description="Download a template, map columns, preview PAN/GSTIN/TAN checks and duplicate safety before importing."
          size="full"
        >
          <div className="space-y-4 text-xs max-h-[75vh] overflow-y-auto pr-1">
            {/* Step 1: Template Downloads & File Upload */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="p-3 rounded-lg border border-slate-200 bg-slate-50 space-y-2">
                <p className="font-semibold text-slate-800 flex items-center gap-1.5">
                  <FileSpreadsheet className="h-4 w-4 text-emerald-600" />
                  1. Download Import Template
                </p>
                <p className="text-[11px] text-slate-500">
                  Includes canonical headers (name, client_code, entity_type, pan, gstin, tan, cin_llpin, email, phone,
                  state, services, advance_tax_applicable, roc_applicable).
                </p>
                <div className="flex flex-wrap gap-2 pt-1">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => handleDownloadTemplate('csv')}
                    loading={downloadingFmt === 'csv'}
                  >
                    <Download className="h-3.5 w-3.5 mr-1.5" />
                    Download CSV Template
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => handleDownloadTemplate('xlsx')}
                    loading={downloadingFmt === 'xlsx'}
                  >
                    <Download className="h-3.5 w-3.5 mr-1.5" />
                    Download Excel (.xlsx)
                  </Button>
                </div>
              </div>

              <div className="p-3 rounded-lg border border-slate-200 bg-slate-50 space-y-2">
                <div className="flex items-center justify-between">
                  <p className="font-semibold text-slate-800 flex items-center gap-1.5">
                    <Upload className="h-4 w-4 text-emerald-600" />
                    2. Upload CSV or Excel (.xlsx)
                  </p>
                  <button
                    type="button"
                    onClick={() => setShowCsvPaste((v) => !v)}
                    className="text-[11px] text-emerald-700 hover:underline font-medium"
                  >
                    {showCsvPaste ? 'Use file upload' : 'Paste CSV text'}
                  </button>
                </div>

                {!showCsvPaste ? (
                  <div className="space-y-2">
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setSelectedFile(f);
                        setPreviewData(null);
                        setConfirmSummary(null);
                      }}
                      className="block w-full text-[11px] text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-semibold file:bg-slate-200 file:text-slate-800 hover:file:bg-slate-300"
                    />
                    {selectedFile && (
                      <p className="text-[11px] text-slate-600">
                        Selected: <strong>{selectedFile.name}</strong> ({(selectedFile.size / 1024).toFixed(1)} KB)
                      </p>
                    )}
                  </div>
                ) : (
                  <textarea
                    rows={4}
                    value={csvText}
                    onChange={(e) => {
                      setCsvText(e.target.value);
                      setPreviewData(null);
                    }}
                    placeholder="name,entity_type,pan,gstin,tan..."
                    className="w-full p-2 border border-slate-300 rounded-md font-mono text-[11px]"
                  />
                )}

                <div className="flex items-center gap-2 pt-1">
                  <Button
                    size="sm"
                    onClick={() => handleRunPreview()}
                    loading={previewLoading}
                    className="bg-emerald-600 hover:bg-emerald-500 text-white"
                  >
                    Preview & Validate
                  </Button>
                  {previewData && (
                    <Button size="sm" variant="ghost" onClick={handleResetBulkModal}>
                      Reset
                    </Button>
                  )}
                </div>
              </div>
            </div>

            {/* Step 2: Interactive Field Mapping */}
            {previewData && previewData.detected_headers.length > 0 && (
              <div className="p-3 rounded-lg border border-slate-200 bg-white space-y-2.5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <p className="font-semibold text-slate-900">3. Field Mapping</p>
                    <p className="text-[11px] text-slate-500">
                      Verify or remap source spreadsheet columns to TaxShield client fields.
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => handleRunPreview(fieldMapping)}
                    loading={previewLoading}
                  >
                    Apply Mapping & Refresh Preview
                  </Button>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                  {previewData.detected_headers.map((header) => (
                    <div key={header} className="p-2 rounded border border-slate-200 bg-slate-50">
                      <p className="text-[10px] font-mono text-slate-500 truncate" title={header}>
                        {header}
                      </p>
                      <select
                        value={fieldMapping[header] || '__ignore__'}
                        onChange={(e) => {
                          const val = e.target.value;
                          setFieldMapping((prev) => ({
                            ...prev,
                            [header]: val,
                          }));
                        }}
                        className="mt-1 w-full text-[11px] border border-slate-300 rounded px-1.5 py-1 bg-white"
                      >
                        <option value="__ignore__">— Ignore column —</option>
                        {previewData.canonical_headers.map((ch) => (
                          <option key={ch} value={ch}>
                            {ch}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Step 3: Preview Summary & Validation Table */}
            {previewData && (
              <div className="space-y-3">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <div className="p-2.5 rounded-lg border border-slate-200 bg-slate-50">
                    <p className="text-[10px] uppercase text-slate-500 font-semibold">Total Rows</p>
                    <p className="text-lg font-bold text-slate-900">{previewData.total_rows}</p>
                  </div>
                  <div className="p-2.5 rounded-lg border border-emerald-200 bg-emerald-50">
                    <p className="text-[10px] uppercase text-emerald-700 font-semibold">Valid New</p>
                    <p className="text-lg font-bold text-emerald-800">{previewData.valid_rows}</p>
                  </div>
                  <div className="p-2.5 rounded-lg border border-amber-200 bg-amber-50">
                    <p className="text-[10px] uppercase text-amber-700 font-semibold">Duplicates (Protected)</p>
                    <p className="text-lg font-bold text-amber-800">{previewData.duplicate_rows}</p>
                  </div>
                  <div className="p-2.5 rounded-lg border border-rose-200 bg-rose-50">
                    <p className="text-[10px] uppercase text-rose-700 font-semibold">Validation Errors</p>
                    <p className="text-lg font-bold text-rose-800">{previewData.error_rows}</p>
                  </div>
                </div>

                <div className="border border-slate-200 rounded-lg overflow-hidden">
                  <div className="overflow-x-auto max-h-64">
                    <table className="w-full text-left text-[11px]">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase font-semibold sticky top-0">
                        <tr>
                          <th className="py-2 px-3">Row</th>
                          <th className="py-2 px-3">Status</th>
                          <th className="py-2 px-3">Client Name</th>
                          <th className="py-2 px-3">PAN / GSTIN / TAN</th>
                          <th className="py-2 px-3">Diagnostics</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {previewData.rows.map((r) => (
                          <tr
                            key={r.row}
                            className={
                              r.status === 'VALID'
                                ? 'bg-emerald-50/30'
                                : r.status === 'DUPLICATE'
                                  ? 'bg-amber-50/40'
                                  : 'bg-rose-50/40'
                            }
                          >
                            <td className="py-2 px-3 font-mono text-slate-500">#{r.row}</td>
                            <td className="py-2 px-3">
                              {r.status === 'VALID' && (
                                <Badge variant="success" size="sm">
                                  <CheckCircle2 className="h-3 w-3 mr-1" />
                                  Valid
                                </Badge>
                              )}
                              {r.status === 'DUPLICATE' && (
                                <Badge variant="warning" size="sm">
                                  <CopyCheck className="h-3 w-3 mr-1" />
                                  Duplicate
                                </Badge>
                              )}
                              {r.status === 'ERROR' && (
                                <Badge variant="danger" size="sm">
                                  <XCircle className="h-3 w-3 mr-1" />
                                  Error
                                </Badge>
                              )}
                            </td>
                            <td className="py-2 px-3">
                              <p className="font-semibold text-slate-900">{r.client.name || '—'}</p>
                              <p className="text-[10px] text-slate-500">
                                {r.client.entity_type} {r.client.state ? `• ${r.client.state}` : ''}
                              </p>
                            </td>
                            <td className="py-2 px-3 font-mono text-[10px]">
                              <div>PAN: {r.client.pan || '—'}</div>
                              <div>GSTIN: {r.client.gstin || '—'}</div>
                              {r.client.tan && <div>TAN: {r.client.tan}</div>}
                            </td>
                            <td className="py-2 px-3">
                              {r.status === 'VALID' && (
                                <span className="text-emerald-700">Ready to import</span>
                              )}
                              {r.duplicate_reasons.map((reason, idx) => (
                                <p key={`dup-${idx}`} className="text-amber-800">
                                  {reason} (never overwritten)
                                </p>
                              ))}
                              {r.errors.map((err, idx) => (
                                <p key={`err-${idx}`} className="text-rose-700">
                                  {err.field}: {err.message}
                                </p>
                              ))}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Confirm Controls */}
                <div className="p-3 rounded-lg border border-slate-200 bg-slate-50 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={skipDuplicates}
                      onChange={(e) => setSkipDuplicates(e.target.checked)}
                      className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                    />
                    <span>
                      Skip duplicate rows and import only valid new clients (existing client records are{' '}
                      <strong>never</strong> overwritten)
                    </span>
                  </label>
                  <div className="flex items-center gap-2 self-end sm:self-center">
                    <Button variant="secondary" size="sm" onClick={() => setShowBulkModal(false)}>
                      Close
                    </Button>
                    <Button
                      size="sm"
                      onClick={handleConfirmImport}
                      loading={confirmLoading}
                      disabled={Boolean(confirmSummary)}
                      className="bg-emerald-600 hover:bg-emerald-500 text-white font-bold"
                    >
                      Confirm Import ({previewData.valid_rows} valid)
                    </Button>
                  </div>
                </div>

                {confirmSummary && (
                  <div className="p-3 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-900">
                    <p className="font-bold">
                      Import Confirmed — {confirmSummary.created_count} created,{' '}
                      {confirmSummary.skipped_duplicates} duplicates skipped, {confirmSummary.error_count}{' '}
                      error(s)
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        </Modal>

        {/* Migration History Drawer */}
        {showHistoryDrawer && (
          <div className="fixed inset-0 z-50 flex justify-end">
            <div
              className="fixed inset-0 bg-black/40"
              onClick={() => setShowHistoryDrawer(false)}
              aria-hidden="true"
            />
            <div className="relative z-10 w-full max-w-md bg-white h-full shadow-2xl flex flex-col">
              <div className="p-4 border-b border-slate-200 flex items-center justify-between">
                <div>
                  <h2 className="text-base font-bold text-slate-900">Bulk Migration History</h2>
                  <p className="text-[11px] text-slate-500">Past CSV & Excel client import jobs</p>
                </div>
                <button
                  onClick={() => setShowHistoryDrawer(false)}
                  className="p-1 text-slate-400 hover:text-slate-600"
                  aria-label="Close history drawer"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
              <div className="flex-1 overflow-y-auto p-4 space-y-3 text-xs">
                {historyLoading ? (
                  <PageLoading />
                ) : migrationJobs.length === 0 ? (
                  <div className="text-center text-slate-500 py-10">
                    No bulk migration jobs recorded yet.
                  </div>
                ) : (
                  migrationJobs.map((job) => (
                    <div key={job.id} className="p-3 rounded-lg border border-slate-200 bg-slate-50 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-slate-900 truncate">{job.filename}</span>
                        <Badge
                          variant={
                            job.status === 'CONFIRMED'
                              ? 'success'
                              : job.status === 'FAILED'
                                ? 'danger'
                                : 'info'
                          }
                          size="sm"
                        >
                          {job.status}
                        </Badge>
                      </div>
                      <p className="text-[11px] text-slate-600">
                        Format: <span className="uppercase font-mono">{job.file_type}</span> • Total rows:{' '}
                        <strong>{job.total_rows}</strong>
                      </p>
                      <div className="flex flex-wrap gap-2 text-[11px]">
                        <span className="text-emerald-700">Created: {job.created_count}</span>
                        <span className="text-amber-700">Skipped Dups: {job.skipped_duplicates}</span>
                        <span className="text-rose-700">Errors: {job.error_count}</span>
                      </div>
                      <p className="text-[10px] text-slate-400">
                        {new Date(job.confirmed_at || job.created_at).toLocaleString()}
                      </p>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        {/* Client 360° Profile Modal / Drawer */}
        {selectedClient360 && (
          <Modal
            isOpen={Boolean(selectedClient360)}
            onClose={() => setSelectedClient360(null)}
            title={`360° Workspace: ${selectedClient360.client?.name}`}
          >
            <div className="space-y-4">
              {/* Tabs */}
              <div className="flex items-center gap-2 border-b border-slate-200 pb-2 text-xs overflow-x-auto">
                {['overview', 'engagements', 'tasks', 'risk'].map((tab) => (
                  <button
                    key={tab}
                    onClick={() => setActiveTab(tab)}
                    className={`px-3 py-1.5 rounded-md font-semibold uppercase tracking-wider text-[10px] transition-colors ${
                      activeTab === tab
                        ? 'bg-emerald-600 text-white'
                        : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                    }`}
                  >
                    {tab}
                  </button>
                ))}
              </div>

              {activeTab === 'overview' && (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-2 gap-3 bg-slate-50 p-3 rounded-lg border border-slate-200">
                    <div>
                      <p className="text-slate-500">Legal Entity Type:</p>
                      <p className="font-bold text-slate-900 capitalize">{selectedClient360.client?.entity_type}</p>
                    </div>
                    <div>
                      <p className="text-slate-500">Financial Year:</p>
                      <p className="font-bold text-slate-900">{selectedClient360.client?.financial_year}</p>
                    </div>
                    <div>
                      <p className="text-slate-500">PAN:</p>
                      <p className="font-mono font-bold text-slate-900">{selectedClient360.client?.pan || '—'}</p>
                    </div>
                    <div>
                      <p className="text-slate-500">GSTIN:</p>
                      <p className="font-mono font-bold text-slate-900">{selectedClient360.client?.gstin || '—'}</p>
                    </div>
                    {selectedClient360.client?.state && (
                      <div>
                        <p className="text-slate-500">State:</p>
                        <p className="font-bold text-slate-900">{selectedClient360.client.state}</p>
                      </div>
                    )}
                    {Array.isArray(selectedClient360.client?.services) &&
                      selectedClient360.client.services.length > 0 && (
                        <div>
                          <p className="text-slate-500">Services:</p>
                          <p className="font-mono text-slate-900">
                            {selectedClient360.client.services.join(', ')}
                          </p>
                        </div>
                      )}
                  </div>

                  <div className="p-3 bg-amber-50 rounded-lg border border-amber-200 text-amber-900">
                    <p className="font-bold flex items-center gap-1.5">
                      <AlertTriangle className="h-4 w-4 text-amber-600" />
                      Client Health & Risk Score: {selectedClient360.risk?.risk_score}/100 (
                      {selectedClient360.risk?.risk_level})
                    </p>
                    <p className="mt-1 text-[11px]">{selectedClient360.risk?.recommended_action}</p>
                  </div>
                </div>
              )}

              {activeTab === 'engagements' && (
                <div className="space-y-2 text-xs">
                  {selectedClient360.engagements?.length === 0 ? (
                    <p className="text-slate-500">No active contracted engagements.</p>
                  ) : (
                    selectedClient360.engagements?.map((e: any) => (
                      <div
                        key={e.id}
                        className="p-3 bg-slate-50 rounded-lg border border-slate-200 flex justify-between items-center"
                      >
                        <div>
                          <p className="font-bold text-slate-900">{e.service_name}</p>
                          <p className="text-[11px] text-slate-500">
                            Scope: {e.scope} • Fee: ₹{e.agreed_fee}
                          </p>
                        </div>
                        <Badge variant="medium">{e.status}</Badge>
                      </div>
                    ))
                  )}
                </div>
              )}

              {activeTab === 'tasks' && (
                <div className="space-y-2 text-xs">
                  {selectedClient360.tasks?.length === 0 ? (
                    <p className="text-slate-500">No open compliance tasks.</p>
                  ) : (
                    selectedClient360.tasks?.map((t: any) => (
                      <div
                        key={t.id}
                        className="p-2.5 bg-slate-50 rounded-lg border border-slate-200 flex justify-between items-center"
                      >
                        <div>
                          <p className="font-bold text-slate-900">{t.title}</p>
                          <p className="text-[10px] text-slate-500">
                            Due: {t.due_date} • Assignee: {t.assigned_to}
                          </p>
                        </div>
                        <Badge variant="default">{t.status}</Badge>
                      </div>
                    ))
                  )}
                </div>
              )}

              {activeTab === 'risk' && (
                <div className="space-y-3 text-xs">
                  <p className="font-bold text-slate-900">Operational Risk Diagnostics:</p>
                  <ul className="space-y-1.5">
                    {selectedClient360.risk?.reasons?.map((r: string, idx: number) => (
                      <li
                        key={idx}
                        className="flex items-center gap-2 text-rose-700 bg-rose-50 p-2 rounded border border-rose-200"
                      >
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        <span>{r}</span>
                      </li>
                    ))}
                    {(!selectedClient360.risk?.reasons || selectedClient360.risk?.reasons.length === 0) && (
                      <li className="text-emerald-700 bg-emerald-50 p-2 rounded border border-emerald-200">
                        Zero compliance or documentation exceptions flagged.
                      </li>
                    )}
                  </ul>
                </div>
              )}
            </div>
          </Modal>
        )}

        {/* Add Client Modal */}
        <Modal isOpen={showAddModal} onClose={() => setShowAddModal(false)} title="Register New Client Master">
          <form onSubmit={handleCreateClient} className="space-y-4 text-xs">
            <Input
              label="Client / Business Legal Name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Entity Constitution</label>
                <select
                  value={entityType}
                  onChange={(e) => setEntityType(e.target.value)}
                  className="w-full text-xs border border-slate-300 rounded-md px-2.5 py-1.5 bg-white"
                >
                  <option value="pvt_ltd">Private Limited Company</option>
                  <option value="partnership">Partnership Firm</option>
                  <option value="llp">Limited Liability Partnership</option>
                  <option value="proprietorship">Sole Proprietorship</option>
                  <option value="individual">Individual / Salaried</option>
                  <option value="trust">Trust / Section 8</option>
                </select>
              </div>
              <Input label="PAN" value={pan} onChange={(e) => setPan(e.target.value)} placeholder="e.g. ABCDE1234F" />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <Input
                label="GSTIN (if applicable)"
                value={gstin}
                onChange={(e) => setGstin(e.target.value)}
                placeholder="27ABCDE1234F1Z5"
              />
              <Input
                label="TAN (if deductor)"
                value={tan}
                onChange={(e) => setTan(e.target.value)}
                placeholder="MUMB12345A"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <Input label="Primary Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
              <Input label="Contact Phone" value={phone} onChange={(e) => setPhone(e.target.value)} />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <Input
                label="Responsible Partner"
                value={responsiblePartner}
                onChange={(e) => setResponsiblePartner(e.target.value)}
              />
              <Input
                label="Assigned Staff Accountant"
                value={assignedAccountant}
                onChange={(e) => setAssignedAccountant(e.target.value)}
              />
            </div>

            <div className="flex justify-end gap-2 pt-4 border-t border-slate-200">
              <Button type="button" variant="secondary" onClick={() => setShowAddModal(false)}>
                Cancel
              </Button>
              <Button type="submit" className="bg-emerald-600 hover:bg-emerald-500 text-white font-bold">
                Save Client
              </Button>
            </div>
          </form>
        </Modal>
      </div>
    </DashboardLayout>
  );
}
