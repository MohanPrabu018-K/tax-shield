'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { EmptyState, ErrorState, PageLoading } from '@/components/ui/State';
import {
  complianceApi,
  ComplianceDomain,
  ComplianceRule,
  ComplianceTaskItem,
  RequiredDocumentItem,
} from '@/lib/api/compliance';
import {
  AlertTriangle,
  Calendar as CalendarIcon,
  CheckCircle2,
  Clock,
  FileCheck2,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import toast from 'react-hot-toast';

const DOMAIN_OPTIONS: Array<{ value: 'ALL' | ComplianceDomain; label: string }> = [
  { value: 'ALL', label: 'All Domains' },
  { value: 'GST', label: 'GST' },
  { value: 'TDS', label: 'TDS' },
  { value: 'ITR', label: 'Income Tax' },
  { value: 'ADVANCE_TAX', label: 'Advance Tax' },
  { value: 'ROC', label: 'ROC / MCA' },
  { value: 'TAX_AUDIT', label: 'Tax Audit' },
];

const FY_OPTIONS = ['2024-25', '2025-26'];

const TAX_PERIOD_OPTIONS = [
  { value: 'ALL', label: 'All Periods (View)' },
  { value: 'ANNUAL', label: 'Annual & Quarterly (Generate)' },
  { value: 'FULL_FY', label: 'Full FY (All 12 Months + Annual)' },
  { value: 'Q1', label: 'Q1 (Apr–Jun)' },
  { value: 'Q2', label: 'Q2 (Jul–Sep)' },
  { value: 'Q3', label: 'Q3 (Oct–Dec)' },
  { value: 'Q4', label: 'Q4 (Jan–Mar)' },
  { value: '2024-10', label: 'Oct 2024 (2024-10)' },
  { value: '2024-11', label: 'Nov 2024 (2024-11)' },
  { value: '2024-12', label: 'Dec 2024 (2024-12)' },
  { value: '2025-01', label: 'Jan 2025 (2025-01)' },
  { value: '2025-02', label: 'Feb 2025 (2025-02)' },
  { value: '2025-03', label: 'Mar 2025 (2025-03)' },
  { value: '2025-04', label: 'Apr 2025 (2025-04)' },
  { value: '2025-11', label: 'Nov 2025 (2025-11)' },
];

function statusVariant(status: string, isOverdue?: boolean): 'danger' | 'success' | 'warning' | 'info' | 'default' {
  if (isOverdue) return 'danger';
  const s = (status || '').toUpperCase();
  if (s === 'COMPLETED' || s === 'APPROVED') return 'success';
  if (s === 'UNDER_REVIEW' || s === 'PREPARED') return 'info';
  if (s === 'IN_PROGRESS' || s === 'DOCUMENTS_RECEIVED') return 'warning';
  return 'default';
}

function ruleStatusVariant(status: string): 'success' | 'info' | 'warning' | 'default' {
  const s = (status || '').toUpperCase();
  if (s === 'ACTIVE') return 'success';
  if (s === 'APPROVED') return 'info';
  if (s === 'TESTED') return 'warning';
  return 'default';
}

export default function ComplianceCalendarPage() {
  const [activeTab, setActiveTab] = useState<'calendar' | 'rules'>('calendar');
  const [financialYear, setFinancialYear] = useState<string>('2024-25');
  const [taxPeriod, setTaxPeriod] = useState<string>('ALL');
  const [domainFilter, setDomainFilter] = useState<'ALL' | ComplianceDomain>('ALL');
  const [dueWindow, setDueWindow] = useState<'all' | 'overdue' | 'upcoming'>('all');
  const [selectedClientId, setSelectedClientId] = useState<string>('');

  const [items, setItems] = useState<ComplianceTaskItem[]>([]);
  const [summary, setSummary] = useState({
    total: 0,
    overdue: 0,
    upcoming: 0,
    due_within_15_days: 0,
    completed: 0,
    open: 0,
  });
  const [rules, setRules] = useState<ComplianceRule[]>([]);
  const [clients, setClients] = useState<Array<{ id: string; name: string }>>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  // Evidence attachment modal state
  const [evidenceTask, setEvidenceTask] = useState<ComplianceTaskItem | null>(null);
  const [ackRef, setAckRef] = useState('');
  const [filingDate, setFilingDate] = useState('');
  const [evidenceNotes, setEvidenceNotes] = useState('');
  const [attachmentLabel, setAttachmentLabel] = useState('');
  const [reqDocsDraft, setReqDocsDraft] = useState<RequiredDocumentItem[]>([]);
  const [markCompleted, setMarkCompleted] = useState(false);
  const [savingEvidence, setSavingEvidence] = useState(false);

  // New rule modal state
  const [showNewRuleModal, setShowNewRuleModal] = useState(false);
  const [newRuleCode, setNewRuleCode] = useState('');
  const [newRuleDomain, setNewRuleDomain] = useState<ComplianceDomain>('GST');
  const [newRuleTitle, setNewRuleTitle] = useState('');
  const [newRuleFrequency, setNewRuleFrequency] = useState<'monthly' | 'quarterly' | 'annual'>('monthly');
  const [newRuleDueDay, setNewRuleDueDay] = useState('11');
  const [newRuleFixedMonth, setNewRuleFixedMonth] = useState('7');
  const [newRuleEffFrom, setNewRuleEffFrom] = useState('2025-04-01');
  const [newRuleEffUntil, setNewRuleEffUntil] = useState('2026-03-31');
  const [newRuleAuthority, setNewRuleAuthority] = useState('CBIC / CBDT');
  const [newRuleCitation, setNewRuleCitation] = useState('');
  const [savingRule, setSavingRule] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [calRes, rulesRes, clientsRes] = await Promise.all([
        complianceApi.getCalendar({
          financial_year: financialYear,
          domain: domainFilter === 'ALL' ? undefined : domainFilter,
          client_id: selectedClientId || undefined,
          tax_period: taxPeriod === 'ALL' || taxPeriod === 'ANNUAL' || taxPeriod === 'FULL_FY' ? undefined : taxPeriod,
          due_window: dueWindow === 'all' ? undefined : dueWindow,
        }),
        complianceApi.getRules({
          domain: domainFilter === 'ALL' ? undefined : domainFilter,
        }),
        complianceApi.getPracticeClients().catch(() => []),
      ]);
      setItems(calRes.items || []);
      setSummary(
        calRes.summary || {
          total: 0,
          overdue: 0,
          upcoming: 0,
          due_within_15_days: 0,
          completed: 0,
          open: 0,
        }
      );
      setRules(rulesRes.rules || []);
      setClients(Array.isArray(clientsRes) ? clientsRes : []);
    } catch (err: any) {
      const msg =
        err?.response?.data?.detail?.message ||
        err?.response?.data?.detail ||
        err?.response?.data?.error ||
        err?.message ||
        'Failed to load compliance calendar';
      setError(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setLoading(false);
    }
  }, [financialYear, domainFilter, selectedClientId, taxPeriod, dueWindow]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      const targetPeriod = taxPeriod === 'ALL' ? 'ANNUAL' : taxPeriod;
      const res = await complianceApi.generateTasks({
        client_id: selectedClientId || undefined,
        financial_year: financialYear,
        tax_period: targetPeriod,
      });
      toast.success(res.message || `Generated ${res.created_count} compliance task(s)`);
      await loadAll();
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Task generation failed';
      toast.error(typeof msg === 'string' ? msg : 'Task generation failed');
    } finally {
      setGenerating(false);
    }
  };

  const openEvidenceModal = (task: ComplianceTaskItem) => {
    setEvidenceTask(task);
    setAckRef(task.completion_evidence?.ack_reference || '');
    setFilingDate(task.completion_evidence?.filing_date || new Date().toISOString().slice(0, 10));
    setEvidenceNotes(task.completion_evidence?.notes || '');
    setAttachmentLabel('');
    setReqDocsDraft(
      (task.required_documents || []).map((d) =>
        typeof d === 'string' ? { name: d, attached: false } : { ...d }
      )
    );
    setMarkCompleted(task.status === 'COMPLETED');
  };

  const handleSaveEvidence = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!evidenceTask) return;
    setSavingEvidence(true);
    try {
      await complianceApi.attachEvidence(evidenceTask.id, {
        ack_reference: ackRef.trim() || undefined,
        filing_date: filingDate || undefined,
        notes: evidenceNotes.trim(),
        attachments: attachmentLabel.trim() ? [{ filename: attachmentLabel.trim() }] : undefined,
        required_documents: reqDocsDraft,
        mark_completed: markCompleted,
      });
      toast.success('Compliance evidence saved');
      setEvidenceTask(null);
      await loadAll();
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Failed to save evidence';
      toast.error(typeof msg === 'string' ? msg : 'Failed to save evidence');
    } finally {
      setSavingEvidence(false);
    }
  };

  const handleApproveRule = async (ruleId: string) => {
    try {
      await complianceApi.approveRule(ruleId, 'ACTIVE');
      toast.success('Rule approved and activated');
      await loadAll();
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Failed to approve rule';
      toast.error(typeof msg === 'string' ? msg : 'Failed to approve rule');
    }
  };

  const handleCreateRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRuleCode.trim() || !newRuleTitle.trim() || !newRuleCitation.trim()) {
      toast.error('Rule code, title, and source citation are required');
      return;
    }
    setSavingRule(true);
    try {
      await complianceApi.createRule({
        rule_code: newRuleCode.trim().toUpperCase(),
        domain: newRuleDomain,
        title: newRuleTitle.trim(),
        frequency: newRuleFrequency,
        due_day: newRuleFrequency === 'monthly' ? Number(newRuleDueDay) : undefined,
        fixed_month: newRuleFrequency !== 'monthly' ? Number(newRuleFixedMonth) : undefined,
        fixed_day: newRuleFrequency !== 'monthly' ? Number(newRuleDueDay) : undefined,
        effective_from: newRuleEffFrom,
        effective_until: newRuleEffUntil || undefined,
        source_authority: newRuleAuthority.trim(),
        source_citation: newRuleCitation.trim(),
        validation_status: 'DRAFT',
      });
      toast.success('New rule version created as DRAFT');
      setShowNewRuleModal(false);
      setNewRuleCode('');
      setNewRuleTitle('');
      setNewRuleCitation('');
      await loadAll();
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Failed to create rule';
      toast.error(typeof msg === 'string' ? msg : 'Failed to create rule');
    } finally {
      setSavingRule(false);
    }
  };

  const activeRulesCount = useMemo(
    () => rules.filter((r) => r.validation_status === 'ACTIVE').length,
    [rules]
  );

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-2xl font-bold text-slate-900">Practice Compliance Calendar</h1>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 border border-emerald-200">
                VERSIONED RULES ENGINE ({activeRulesCount} ACTIVE RULES)
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Deterministic Indian statutory obligations generated from client registrations (GSTIN, TAN, CIN/LLPIN, Tax Audit) with rule provenance and evidence tracking
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              onClick={handleGenerate}
              loading={generating}
              className="bg-emerald-600 hover:bg-emerald-500 text-white text-xs"
            >
              <Sparkles className="h-3.5 w-3.5 mr-1.5" />
              Generate Compliance Tasks
            </Button>
            <Button size="sm" variant="secondary" onClick={loadAll} className="text-xs">
              <RefreshCw className="h-3.5 w-3.5 mr-1" />
              Refresh
            </Button>
          </div>
        </div>

        {/* Summary KPI Strip */}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          <Card padding="sm" variant="bordered">
            <p className="text-[11px] font-semibold text-slate-500 uppercase">Total Obligations</p>
            <p className="text-xl font-bold text-slate-900 mt-1">{summary.total}</p>
          </Card>
          <Card padding="sm" variant="bordered" className="border-rose-200 bg-rose-50/40">
            <p className="text-[11px] font-semibold text-rose-700 uppercase">Overdue</p>
            <p className="text-xl font-bold text-rose-700 mt-1">{summary.overdue}</p>
          </Card>
          <Card padding="sm" variant="bordered" className="border-amber-200 bg-amber-50/40">
            <p className="text-[11px] font-semibold text-amber-700 uppercase">Due in 15 Days</p>
            <p className="text-xl font-bold text-amber-700 mt-1">{summary.due_within_15_days}</p>
          </Card>
          <Card padding="sm" variant="bordered">
            <p className="text-[11px] font-semibold text-slate-500 uppercase">Upcoming</p>
            <p className="text-xl font-bold text-slate-900 mt-1">{summary.upcoming}</p>
          </Card>
          <Card padding="sm" variant="bordered" className="border-emerald-200 bg-emerald-50/40">
            <p className="text-[11px] font-semibold text-emerald-700 uppercase">Completed</p>
            <p className="text-xl font-bold text-emerald-700 mt-1">{summary.completed}</p>
          </Card>
        </div>

        {/* Filter Bar + Tab Switcher */}
        <Card padding="sm" variant="bordered">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant={activeTab === 'calendar' ? 'primary' : 'secondary'}
                onClick={() => setActiveTab('calendar')}
                className="text-xs"
              >
                <CalendarIcon className="h-3.5 w-3.5 mr-1.5" />
                Compliance Tasks ({items.length})
              </Button>
              <Button
                size="sm"
                variant={activeTab === 'rules' ? 'primary' : 'secondary'}
                onClick={() => setActiveTab('rules')}
                className="text-xs"
              >
                <ShieldCheck className="h-3.5 w-3.5 mr-1.5" />
                Rules Registry ({rules.length})
              </Button>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                aria-label="Financial Year"
                value={financialYear}
                onChange={(e) => setFinancialYear(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
              >
                {FY_OPTIONS.map((fy) => (
                  <option key={fy} value={fy}>
                    FY {fy}
                  </option>
                ))}
              </select>

              <select
                aria-label="Tax Period"
                value={taxPeriod}
                onChange={(e) => setTaxPeriod(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
              >
                {TAX_PERIOD_OPTIONS.map((tp) => (
                  <option key={tp.value} value={tp.value}>
                    {tp.label}
                  </option>
                ))}
              </select>

              <select
                aria-label="Client Filter"
                value={selectedClientId}
                onChange={(e) => setSelectedClientId(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800 max-w-[200px]"
              >
                <option value="">All Active Clients</option>
                {clients.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>

              {activeTab === 'calendar' && (
                <select
                  aria-label="Due Window"
                  value={dueWindow}
                  onChange={(e) => setDueWindow(e.target.value as 'all' | 'overdue' | 'upcoming')}
                  className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
                >
                  <option value="all">All Due Dates</option>
                  <option value="overdue">Overdue Only</option>
                  <option value="upcoming">Upcoming Only</option>
                </select>
              )}
            </div>
          </div>

          {/* Domain Pills */}
          <div className="flex flex-wrap items-center gap-1.5 mt-3 pt-3 border-t border-slate-100">
            {DOMAIN_OPTIONS.map((dom) => (
              <button
                key={dom.value}
                type="button"
                onClick={() => setDomainFilter(dom.value)}
                className={`px-2.5 py-1 rounded-full text-xs font-medium transition-colors ${
                  domainFilter === dom.value
                    ? 'bg-slate-900 text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {dom.label}
              </button>
            ))}
          </div>
        </Card>

        {/* Main Content */}
        {loading ? (
          <PageLoading label="Loading compliance calendar…" />
        ) : error ? (
          <ErrorState message={error} onRetry={loadAll} />
        ) : activeTab === 'calendar' ? (
          items.length === 0 ? (
            <Card variant="bordered">
              <EmptyState
                title="No compliance tasks generated for these filters"
                body="Click 'Generate Compliance Tasks' to evaluate active client registrations (GSTIN, TAN, CIN/LLPIN, Tax Audit) against the versioned statutory rules registry."
                action={
                  <Button size="sm" onClick={handleGenerate} loading={generating}>
                    <Sparkles className="h-3.5 w-3.5 mr-1.5" />
                    Generate Tasks Now
                  </Button>
                }
              />
            </Card>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {items.map((item) => {
                const reqDocs = item.required_documents || [];
                const attachedCount = reqDocs.filter((d) => d.attached).length;
                return (
                  <Card
                    key={item.id}
                    variant="bordered"
                    padding="none"
                    className={`hover:border-emerald-400 transition-all ${
                      item.is_overdue ? 'border-rose-300 bg-rose-50/20' : ''
                    }`}
                  >
                    <CardContent className="p-4 space-y-3 text-xs">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <div
                            className={`px-2.5 py-1.5 rounded-lg font-bold text-center ${
                              item.is_overdue
                                ? 'bg-rose-900 text-rose-100'
                                : 'bg-slate-900 text-emerald-400'
                            }`}
                          >
                            <div className="text-[11px] leading-tight">{item.due_date || 'TBD'}</div>
                            <div className="text-[9px] uppercase tracking-wider text-slate-300">
                              {item.compliance_type}
                            </div>
                          </div>
                          <div>
                            <Badge variant={statusVariant(item.status, item.is_overdue)}>
                              {item.is_overdue ? 'OVERDUE' : item.status}
                            </Badge>
                            <p className="text-[10px] text-slate-500 mt-1">
                              {item.rule_code} • v{item.rule_version}
                            </p>
                          </div>
                        </div>
                      </div>

                      <div>
                        <h3 className="font-bold text-slate-900 text-sm">{item.title}</h3>
                        <p className="text-emerald-800 font-semibold mt-0.5">
                          {item.client_name || 'Client'}
                        </p>
                        {item.source_authority && (
                          <p className="text-[11px] text-slate-500 mt-1">
                            Provenance: {item.source_authority}
                          </p>
                        )}
                      </div>

                      <div className="bg-slate-50 rounded-lg p-2.5 space-y-1 border border-slate-100">
                        <div className="flex items-center justify-between">
                          <span className="text-slate-500">Assigned:</span>
                          <span className="font-medium text-slate-800">
                            {item.assigned_to || 'Unassigned'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between">
                          <span className="text-slate-500">Reviewer:</span>
                          <span className="font-medium text-slate-800">
                            {item.reviewer_id || 'Partner Review'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between">
                          <span className="text-slate-500">Required Docs:</span>
                          <span className="font-medium text-slate-800">
                            {attachedCount}/{reqDocs.length} attached
                          </span>
                        </div>
                        {item.completion_evidence?.ack_reference && (
                          <div className="flex items-center justify-between text-emerald-700">
                            <span>Filing Ack:</span>
                            <span className="font-bold">{item.completion_evidence.ack_reference}</span>
                          </div>
                        )}
                      </div>

                      <div className="pt-2 border-t border-slate-100 flex items-center justify-between gap-2">
                        <span className="text-[10px] text-slate-400">
                          FY {item.financial_year} • {item.tax_period || item.period}
                        </span>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => openEvidenceModal(item)}
                          className="text-xs"
                        >
                          <FileCheck2 className="h-3.5 w-3.5 mr-1" />
                          Evidence & Ack
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )
        ) : (
          /* Rules Registry Tab */
          <Card variant="bordered" padding="none">
            <CardHeader className="px-5 py-3.5 border-b border-slate-200 flex flex-row items-center justify-between mb-0">
              <div>
                <CardTitle className="text-sm font-bold text-slate-900">
                  Versioned Statutory Compliance Rules Registry
                </CardTitle>
                <p className="text-xs text-slate-500 mt-0.5">
                  All statutory deadlines carry source authority, citation, effective date range, and SHA-256 checksum
                </p>
              </div>
              <Button size="sm" onClick={() => setShowNewRuleModal(true)} className="text-xs">
                <Plus className="h-3.5 w-3.5 mr-1" />
                New Rule Version
              </Button>
            </CardHeader>
            <CardContent className="p-0 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-2.5">Rule Code & Version</th>
                    <th className="px-4 py-2.5">Domain</th>
                    <th className="px-4 py-2.5">Title & Provenance</th>
                    <th className="px-4 py-2.5">Effective Window</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rules.map((r) => (
                    <tr key={r.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3 font-mono font-semibold text-slate-900">
                        <div>{r.rule_code}</div>
                        <div className="text-[10px] text-slate-400">
                          v{r.version} • {r.checksum?.slice(0, 10)}…
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="info">{r.domain}</Badge>
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-semibold text-slate-900">{r.title}</div>
                        <div className="text-[11px] text-slate-500">{r.source_authority}</div>
                        <div className="text-[10px] text-slate-400">{r.source_citation}</div>
                      </td>
                      <td className="px-4 py-3 text-slate-700 whitespace-nowrap">
                        <div>{r.effective_from}</div>
                        <div className="text-[10px] text-slate-400">to {r.effective_until || 'open'}</div>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={ruleStatusVariant(r.validation_status)}>
                          {r.validation_status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        {r.validation_status !== 'ACTIVE' ? (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => handleApproveRule(r.id)}
                            className="text-xs"
                          >
                            Approve & Activate
                          </Button>
                        ) : (
                          <span className="text-[11px] text-emerald-700 font-semibold inline-flex items-center gap-1">
                            <CheckCircle2 className="h-3.5 w-3.5" /> Active
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        )}

        {/* Evidence Attachment Modal */}
        <Modal
          isOpen={!!evidenceTask}
          onClose={() => setEvidenceTask(null)}
          title={evidenceTask ? `Compliance Evidence — ${evidenceTask.rule_code}` : 'Compliance Evidence'}
          description={evidenceTask ? `${evidenceTask.client_name} • Due ${evidenceTask.due_date}` : ''}
          size="lg"
        >
          <form onSubmit={handleSaveEvidence} className="space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Filing / Challan Ack Reference
                </label>
                <input
                  type="text"
                  value={ackRef}
                  onChange={(e) => setAckRef(e.target.value)}
                  placeholder="e.g. ARN-AA271124001234 / BSR-00123"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Filing Date</label>
                <input
                  type="date"
                  value={filingDate}
                  onChange={(e) => setFilingDate(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>

            {reqDocsDraft.length > 0 && (
              <div>
                <label className="block font-semibold text-slate-700 mb-1.5">
                  Required Documents Checklist
                </label>
                <div className="space-y-1.5 bg-slate-50 p-3 rounded-lg border border-slate-200 max-h-40 overflow-y-auto">
                  {reqDocsDraft.map((d, idx) => (
                    <label key={d.name} className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={!!d.attached}
                        onChange={(e) => {
                          const next = [...reqDocsDraft];
                          next[idx] = { ...next[idx], attached: e.target.checked };
                          setReqDocsDraft(next);
                        }}
                      />
                      <span className={d.attached ? 'text-emerald-800 font-medium' : 'text-slate-700'}>
                        {d.name}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                Evidence Attachment Label / Reference
              </label>
              <input
                type="text"
                value={attachmentLabel}
                onChange={(e) => setAttachmentLabel(e.target.value)}
                placeholder="e.g. GSTR3B_Nov2024_Filed_Receipt.pdf"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label className="block font-semibold text-slate-700 mb-1">Notes</label>
              <textarea
                rows={2}
                value={evidenceNotes}
                onChange={(e) => setEvidenceNotes(e.target.value)}
                placeholder="Verification remarks or challan details"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <label className="flex items-center gap-2 font-semibold text-slate-800 cursor-pointer">
              <input
                type="checkbox"
                checked={markCompleted}
                onChange={(e) => setMarkCompleted(e.target.checked)}
              />
              Mark compliance task as COMPLETED
            </label>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button type="button" variant="secondary" size="sm" onClick={() => setEvidenceTask(null)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" loading={savingEvidence}>
                Save Evidence
              </Button>
            </div>
          </form>
        </Modal>

        {/* Create New Rule Version Modal */}
        <Modal
          isOpen={showNewRuleModal}
          onClose={() => setShowNewRuleModal(false)}
          title="Create Versioned Compliance Rule"
          description="New rules start in DRAFT status and require partner/admin approval before activating."
          size="lg"
        >
          <form onSubmit={handleCreateRule} className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Rule Code</label>
                <input
                  type="text"
                  required
                  value={newRuleCode}
                  onChange={(e) => setNewRuleCode(e.target.value)}
                  placeholder="e.g. GST_GSTR1_MONTHLY"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Domain</label>
                <select
                  value={newRuleDomain}
                  onChange={(e) => setNewRuleDomain(e.target.value as ComplianceDomain)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                >
                  <option value="GST">GST</option>
                  <option value="TDS">TDS</option>
                  <option value="ITR">ITR</option>
                  <option value="ADVANCE_TAX">ADVANCE_TAX</option>
                  <option value="ROC">ROC</option>
                  <option value="TAX_AUDIT">TAX_AUDIT</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block font-semibold text-slate-700 mb-1">Rule Title</label>
              <input
                type="text"
                required
                value={newRuleTitle}
                onChange={(e) => setNewRuleTitle(e.target.value)}
                placeholder="e.g. GSTR-1 Outward Supplies Return"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Frequency</label>
                <select
                  value={newRuleFrequency}
                  onChange={(e) => setNewRuleFrequency(e.target.value as 'monthly' | 'quarterly' | 'annual')}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                >
                  <option value="monthly">Monthly</option>
                  <option value="quarterly">Quarterly</option>
                  <option value="annual">Annual</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Due Day</label>
                <input
                  type="number"
                  min={1}
                  max={31}
                  value={newRuleDueDay}
                  onChange={(e) => setNewRuleDueDay(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              {newRuleFrequency !== 'monthly' && (
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Fixed Month (1-12)</label>
                  <input
                    type="number"
                    min={1}
                    max={12}
                    value={newRuleFixedMonth}
                    onChange={(e) => setNewRuleFixedMonth(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Effective From</label>
                <input
                  type="date"
                  required
                  value={newRuleEffFrom}
                  onChange={(e) => setNewRuleEffFrom(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Effective Until</label>
                <input
                  type="date"
                  value={newRuleEffUntil}
                  onChange={(e) => setNewRuleEffUntil(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Source Authority</label>
                <input
                  type="text"
                  required
                  value={newRuleAuthority}
                  onChange={(e) => setNewRuleAuthority(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Source Citation</label>
                <input
                  type="text"
                  required
                  value={newRuleCitation}
                  onChange={(e) => setNewRuleCitation(e.target.value)}
                  placeholder="Notification / Section reference"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button type="button" variant="secondary" size="sm" onClick={() => setShowNewRuleModal(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" loading={savingRule}>
                Save Rule Draft
              </Button>
            </div>
          </form>
        </Modal>
      </div>
    </DashboardLayout>
  );
}
