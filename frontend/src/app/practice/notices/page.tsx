'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import {
  CreateNoticePayload,
  NoticeActivity,
  NoticeDashboard,
  NoticeDomain,
  NoticeRecord,
  NoticeStatus,
  noticesApi,
} from '@/lib/api/notices';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Modal } from '@/components/ui/Modal';
import { EmptyState, ErrorState, PageLoading } from '@/components/ui/State';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Clock,
  FileCheck2,
  FileText,
  Gavel,
  History,
  MessageSquare,
  Paperclip,
  Plus,
  RefreshCw,
  Scale,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import toast from 'react-hot-toast';

const DOMAIN_OPTIONS: { value: NoticeDomain; label: string }[] = [
  { value: 'INCOME_TAX', label: 'Income Tax' },
  { value: 'GST', label: 'GST' },
  { value: 'TDS', label: 'TDS' },
  { value: 'ROC', label: 'ROC / MCA' },
  { value: 'OTHER', label: 'Other Compliance' },
];

const STATUS_OPTIONS: { value: NoticeStatus; label: string }[] = [
  { value: 'NEW', label: 'New' },
  { value: 'UNDER_REVIEW', label: 'Under Review' },
  { value: 'DRAFT_READY', label: 'Draft Ready' },
  { value: 'PENDING_APPROVAL', label: 'Pending Approval' },
  { value: 'APPROVED_TO_SUBMIT', label: 'Approved to Submit' },
  { value: 'SUBMITTED_RECORDED', label: 'Submitted (Recorded)' },
  { value: 'HEARING_SCHEDULED', label: 'Hearing Scheduled' },
  { value: 'CLOSED', label: 'Closed' },
];

type BucketKey = keyof NoticeDashboard['counts'] | 'all';

function statusBadgeVariant(status: NoticeStatus): 'default' | 'info' | 'warning' | 'success' | 'danger' {
  switch (status) {
    case 'NEW':
      return 'info';
    case 'UNDER_REVIEW':
    case 'DRAFT_READY':
    case 'PENDING_APPROVAL':
      return 'warning';
    case 'APPROVED_TO_SUBMIT':
    case 'SUBMITTED_RECORDED':
      return 'success';
    case 'HEARING_SCHEDULED':
      return 'danger';
    case 'CLOSED':
    default:
      return 'default';
  }
}

function domainBadgeLabel(domain: string): string {
  const found = DOMAIN_OPTIONS.find((d) => d.value === domain);
  return found ? found.label : domain;
}

function extractApiError(err: any, fallback: string): string {
  const data = err?.response?.data;
  if (typeof data?.detail === 'string') return data.detail;
  if (typeof data?.error === 'string') return data.error;
  if (data?.error?.message) return data.error.message;
  if (data?.detail?.message) return data.detail.message;
  return fallback;
}

export default function NoticesLitigationPage() {
  const [dashboard, setDashboard] = useState<NoticeDashboard | null>(null);
  const [notices, setNotices] = useState<NoticeRecord[]>([]);
  const [clients, setClients] = useState<Array<{ id: string; name: string; pan?: string; gstin?: string }>>([]);
  const [documents, setDocuments] = useState<
    Array<{ id: string; original_filename?: string; filename?: string; document_type?: string }>
  >([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Filters
  const [activeBucket, setActiveBucket] = useState<BucketKey>('all');
  const [filterDomain, setFilterDomain] = useState<string>('');
  const [filterStatus, setFilterStatus] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState<string>('');

  // Create Modal
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<CreateNoticePayload>({
    client_id: '',
    domain: 'INCOME_TAX',
    reference_number: '',
    issuing_authority: '',
    section: '',
    assessment_year: '2024-25',
    subject: '',
    issue_date: '',
    receipt_date: '',
    reply_deadline: '',
    next_hearing_date: '',
    assigned_to: '',
    reviewer_id: '',
    supporting_doc_ids: [],
    draft_reply: '',
  });
  const [manualDocIdsText, setManualDocIdsText] = useState('');

  // Detail Drawer
  const [selectedNotice, setSelectedNotice] = useState<NoticeRecord | null>(null);
  const [drawerTab, setDrawerTab] = useState<'overview' | 'draft' | 'comments' | 'activities'>('overview');
  const [activities, setActivities] = useState<NoticeActivity[]>([]);
  const [loadingActivities, setLoadingActivities] = useState(false);

  // Drawer action state
  const [draftText, setDraftText] = useState('');
  const [approvalNotes, setApprovalNotes] = useState('');
  const [responseRef, setResponseRef] = useState('');
  const [submittedDate, setSubmittedDate] = useState('');
  const [responseNotes, setResponseNotes] = useState('');
  const [commentText, setCommentText] = useState('');
  const [editDeadline, setEditDeadline] = useState('');
  const [editHearing, setEditHearing] = useState('');
  const [editStatus, setEditStatus] = useState<NoticeStatus>('NEW');
  const [editDocsText, setEditDocsText] = useState('');
  const [busyAction, setBusyAction] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [dashRes, listRes] = await Promise.all([
        noticesApi.getDashboard(14),
        noticesApi.list({
          domain: filterDomain || undefined,
          status: filterStatus || undefined,
          search: searchQuery.trim() || undefined,
        }),
      ]);
      setDashboard(dashRes);
      setNotices(listRes || []);
    } catch (err: any) {
      setErrorMsg(extractApiError(err, 'Failed to load Notice & Litigation workspace.'));
    } finally {
      setLoading(false);
    }
  }, [filterDomain, filterStatus, searchQuery]);

  const loadReferenceLists = useCallback(async () => {
    try {
      const [cl, docs] = await Promise.all([
        noticesApi.getClients().catch(() => []),
        noticesApi.getDocuments().catch(() => []),
      ]);
      setClients(cl || []);
      setDocuments(docs || []);
      if (cl && cl.length > 0) {
        setForm((prev) => (prev.client_id ? prev : { ...prev, client_id: cl[0].id }));
      }
    } catch {
      // Non-fatal reference preload
    }
  }, []);

  useEffect(() => {
    loadReferenceLists();
  }, [loadReferenceLists]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const syncDrawerFields = (notice: NoticeRecord) => {
    setSelectedNotice(notice);
    setDraftText(notice.draft_reply || '');
    setApprovalNotes('');
    setResponseRef(notice.final_response_ref || '');
    setSubmittedDate(notice.submitted_at ? String(notice.submitted_at).slice(0, 10) : '');
    setResponseNotes('');
    setEditDeadline(notice.reply_deadline || '');
    setEditHearing(notice.next_hearing_date || '');
    setEditStatus(notice.status);
    setEditDocsText((notice.supporting_doc_ids || []).join(', '));
  };

  const openDrawer = async (notice: NoticeRecord, tab: 'overview' | 'draft' | 'comments' | 'activities' = 'overview') => {
    syncDrawerFields(notice);
    setDrawerTab(tab);
    setLoadingActivities(true);
    try {
      const [fresh, acts] = await Promise.all([
        noticesApi.get(notice.id),
        noticesApi.getActivities(notice.id),
      ]);
      syncDrawerFields(fresh);
      setActivities(acts || []);
    } catch {
      setActivities([]);
    } finally {
      setLoadingActivities(false);
    }
  };

  const refreshSelected = async (noticeId: string) => {
    const [fresh, acts] = await Promise.all([
      noticesApi.get(noticeId),
      noticesApi.getActivities(noticeId),
    ]);
    syncDrawerFields(fresh);
    setActivities(acts || []);
    await loadData();
  };

  const displayedNotices = useMemo(() => {
    if (activeBucket === 'all' || !dashboard) return notices;
    const bucketIds = new Set((dashboard.items[activeBucket] || []).map((x) => x.id));
    return notices.filter((n) => bucketIds.has(n.id));
  }, [activeBucket, dashboard, notices]);

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.client_id.trim()) {
      toast.error('Please select or enter a Client ID');
      return;
    }
    setCreating(true);
    try {
      const extraDocs = manualDocIdsText
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const docIds = Array.from(new Set([...(form.supporting_doc_ids || []), ...extraDocs]));
      const created = await noticesApi.create({
        ...form,
        supporting_doc_ids: docIds,
        issue_date: form.issue_date || null,
        receipt_date: form.receipt_date || null,
        reply_deadline: form.reply_deadline || null,
        next_hearing_date: form.next_hearing_date || null,
      });
      toast.success(`Notice ${created.reference_number} registered`);
      setShowCreateModal(false);
      setForm({
        client_id: clients[0]?.id || '',
        domain: 'INCOME_TAX',
        reference_number: '',
        issuing_authority: '',
        section: '',
        assessment_year: '2024-25',
        subject: '',
        issue_date: '',
        receipt_date: '',
        reply_deadline: '',
        next_hearing_date: '',
        assigned_to: '',
        reviewer_id: '',
        supporting_doc_ids: [],
        draft_reply: '',
      });
      setManualDocIdsText('');
      await loadData();
      await openDrawer(created, 'overview');
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to register notice'));
    } finally {
      setCreating(false);
    }
  };

  const handleSaveOverview = async () => {
    if (!selectedNotice) return;
    setBusyAction(true);
    try {
      const docIds = editDocsText
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      await noticesApi.update(selectedNotice.id, {
        status: editStatus,
        reply_deadline: editDeadline || null,
        next_hearing_date: editHearing || null,
        supporting_doc_ids: docIds,
      });
      toast.success('Notice updated');
      await refreshSelected(selectedNotice.id);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to update notice'));
    } finally {
      setBusyAction(false);
    }
  };

  const handleSaveDraft = async (submitForApproval: boolean) => {
    if (!selectedNotice) return;
    if (!draftText.trim()) {
      toast.error('Draft reply text cannot be empty');
      return;
    }
    setBusyAction(true);
    try {
      await noticesApi.saveDraft(selectedNotice.id, {
        draft_reply: draftText,
        submit_for_approval: submitForApproval,
      });
      toast.success(
        submitForApproval
          ? 'Draft saved and submitted for independent reviewer approval'
          : 'Draft reply saved (DRAFT_READY)'
      );
      await refreshSelected(selectedNotice.id);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to save draft'));
    } finally {
      setBusyAction(false);
    }
  };

  const handleApproveDraft = async () => {
    if (!selectedNotice) return;
    setBusyAction(true);
    try {
      await noticesApi.approve(selectedNotice.id, approvalNotes || undefined);
      toast.success('Draft reply approved by reviewer (APPROVED_TO_SUBMIT)');
      await refreshSelected(selectedNotice.id);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Approval blocked by governance rules'));
    } finally {
      setBusyAction(false);
    }
  };

  const handleRecordResponse = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedNotice) return;
    if (!responseRef.trim()) {
      toast.error('Final portal acknowledgement / ARN reference is required');
      return;
    }
    setBusyAction(true);
    try {
      await noticesApi.recordResponse(selectedNotice.id, {
        final_response_ref: responseRef.trim(),
        submitted_at: submittedDate || undefined,
        notes: responseNotes.trim() || undefined,
      });
      toast.success('Manual portal response recorded');
      await refreshSelected(selectedNotice.id);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Cannot record final response'));
    } finally {
      setBusyAction(false);
    }
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedNotice || !commentText.trim()) return;
    setBusyAction(true);
    try {
      await noticesApi.addComment(selectedNotice.id, commentText.trim());
      setCommentText('');
      toast.success('Internal comment added');
      await refreshSelected(selectedNotice.id);
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to add comment'));
    } finally {
      setBusyAction(false);
    }
  };

  const summaryCards: Array<{
    key: keyof NoticeDashboard['counts'];
    label: string;
    count: number;
    icon: any;
    tone: string;
    activeRing: string;
  }> = [
    {
      key: 'new_notices',
      label: 'New Notices',
      count: dashboard?.counts.new_notices ?? 0,
      icon: FileText,
      tone: 'text-blue-700 bg-blue-50 border-blue-200',
      activeRing: 'ring-2 ring-blue-500',
    },
    {
      key: 'upcoming_deadlines',
      label: 'Upcoming Deadlines',
      count: dashboard?.counts.upcoming_deadlines ?? 0,
      icon: CalendarClock,
      tone: 'text-amber-700 bg-amber-50 border-amber-200',
      activeRing: 'ring-2 ring-amber-500',
    },
    {
      key: 'overdue_replies',
      label: 'Overdue Replies',
      count: dashboard?.counts.overdue_replies ?? 0,
      icon: AlertTriangle,
      tone: 'text-red-700 bg-red-50 border-red-200',
      activeRing: 'ring-2 ring-red-500',
    },
    {
      key: 'upcoming_hearings',
      label: 'Upcoming Hearings',
      count: dashboard?.counts.upcoming_hearings ?? 0,
      icon: Gavel,
      tone: 'text-purple-700 bg-purple-50 border-purple-200',
      activeRing: 'ring-2 ring-purple-500',
    },
    {
      key: 'pending_internal_reviews',
      label: 'Pending Internal Reviews',
      count: dashboard?.counts.pending_internal_reviews ?? 0,
      icon: Clock,
      tone: 'text-orange-700 bg-orange-50 border-orange-200',
      activeRing: 'ring-2 ring-orange-500',
    },
    {
      key: 'closed_matters',
      label: 'Closed Matters',
      count: dashboard?.counts.closed_matters ?? 0,
      icon: CheckCircle2,
      tone: 'text-emerald-700 bg-emerald-50 border-emerald-200',
      activeRing: 'ring-2 ring-emerald-500',
    },
  ];

  const todayIso = new Date().toISOString().slice(0, 10);

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
                <Scale className="h-6 w-6 text-primary-600" />
                Notice & Litigation Tracker
              </h1>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-200">
                INCOME TAX • GST • TDS • ROC
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Manage statutory notices, response drafts, SQC-1 reviewer approvals, hearings, and manual portal acknowledgements
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={loadData} disabled={loading}>
              <RefreshCw className={`h-4 w-4 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
            <Button size="sm" onClick={() => setShowCreateModal(true)}>
              <Plus className="h-4 w-4 mr-1.5" />
              Register Notice
            </Button>
          </div>
        </div>

        {/* Mandatory Manual Submission Governance Banner */}
        <div className="rounded-lg border border-amber-200 bg-amber-50/80 px-4 py-3 flex items-start gap-3 text-xs text-amber-900">
          <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">Portal Filing & Governance Boundary:</span> Draft replies require independent
            reviewer approval (<code className="px-1 py-0.5 bg-amber-100 rounded">notices:approve</code>, non-preparer) before
            being marked ready. TaxShield <strong>never auto-submits</strong> to Income Tax, GSTN, TRACES, or MCA portals —
            acknowledgement references are recorded manually by the practitioner.
          </div>
        </div>

        {/* 6 Dashboard Summary Cards */}
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {summaryCards.map((card) => {
            const Icon = card.icon;
            const isActive = activeBucket === card.key;
            return (
              <button
                key={card.key}
                type="button"
                onClick={() => setActiveBucket(isActive ? 'all' : card.key)}
                className={`text-left rounded-xl border p-3.5 transition-all hover:shadow-sm ${card.tone} ${
                  isActive ? card.activeRing : ''
                }`}
              >
                <div className="flex items-center justify-between">
                  <Icon className="h-4 w-4 opacity-80" />
                  {isActive && (
                    <span className="text-[10px] font-bold uppercase tracking-wide underline">Active</span>
                  )}
                </div>
                <div className="mt-2 text-2xl font-bold">{card.count}</div>
                <div className="text-xs font-medium mt-0.5 leading-tight">{card.label}</div>
              </button>
            );
          })}
        </div>

        {/* Filter Bar */}
        <Card className="border border-slate-200 shadow-sm">
          <CardContent className="p-4">
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
              <div className="md:col-span-2">
                <label className="block text-xs font-medium text-slate-600 mb-1">Search Notices</label>
                <div className="relative">
                  <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Reference number, section (e.g. 143(2)), authority, subject..."
                    className="w-full pl-9 pr-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-primary-500"
                  />
                </div>
              </div>
              <Select
                label="Domain"
                value={filterDomain}
                onChange={(e) => setFilterDomain(e.target.value)}
                options={[{ value: '', label: 'All Domains' }, ...DOMAIN_OPTIONS]}
              />
              <Select
                label="Status"
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value)}
                options={[{ value: '', label: 'All Statuses' }, ...STATUS_OPTIONS]}
              />
            </div>

            {activeBucket !== 'all' && (
              <div className="mt-3 flex items-center gap-2 text-xs text-slate-600">
                <span>
                  Filtered by dashboard bucket:{' '}
                  <strong className="text-slate-900">
                    {summaryCards.find((c) => c.key === activeBucket)?.label}
                  </strong>
                </span>
                <button
                  type="button"
                  onClick={() => setActiveBucket('all')}
                  className="text-primary-600 hover:underline font-medium"
                >
                  Clear bucket filter
                </button>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Notices Table */}
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 flex flex-row items-center justify-between">
            <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
              Notice Register ({displayedNotices.length})
            </CardTitle>
            <span className="text-xs text-slate-500">Click any row to open workspace drawer</span>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8">
                <PageLoading label="Loading statutory notices..." />
              </div>
            ) : errorMsg ? (
              <ErrorState message={errorMsg} onRetry={loadData} />
            ) : displayedNotices.length === 0 ? (
              <EmptyState
                title="No statutory notices match your filters"
                body="Register an Income Tax, GST, TDS, or ROC notice to track deadlines, draft replies, reviewer approvals, and manual filing acknowledgements."
                action={
                  <Button size="sm" onClick={() => setShowCreateModal(true)}>
                    <Plus className="h-4 w-4 mr-1.5" />
                    Register First Notice
                  </Button>
                }
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-sm">
                  <thead className="bg-slate-50/70 text-xs font-semibold text-slate-600 uppercase tracking-wider">
                    <tr>
                      <th className="px-4 py-3 text-left">Notice & Authority</th>
                      <th className="px-4 py-3 text-left">Client</th>
                      <th className="px-4 py-3 text-left">Domain / Section</th>
                      <th className="px-4 py-3 text-left">Reply Deadline / Hearing</th>
                      <th className="px-4 py-3 text-left">Workflow & Draft</th>
                      <th className="px-4 py-3 text-left">Status</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {displayedNotices.map((n) => {
                      const isOverdue =
                        n.reply_deadline &&
                        n.reply_deadline < todayIso &&
                        n.status !== 'SUBMITTED_RECORDED' &&
                        n.status !== 'CLOSED';
                      return (
                        <tr
                          key={n.id}
                          onClick={() => openDrawer(n)}
                          className="hover:bg-slate-50/80 cursor-pointer transition-colors"
                        >
                          <td className="px-4 py-3 align-top">
                            <div className="font-semibold text-slate-900">{n.reference_number}</div>
                            <div className="text-xs text-slate-500">{n.issuing_authority}</div>
                            {n.subject && (
                              <div className="text-xs text-slate-600 mt-0.5 line-clamp-1">{n.subject}</div>
                            )}
                          </td>
                          <td className="px-4 py-3 align-top">
                            <div className="font-medium text-slate-800">{n.client_name || n.client_id}</div>
                            {n.assessment_year && (
                              <div className="text-xs text-slate-500">AY {n.assessment_year}</div>
                            )}
                          </td>
                          <td className="px-4 py-3 align-top">
                            <Badge variant="info" size="sm">
                              {domainBadgeLabel(n.domain)}
                            </Badge>
                            {n.section && <div className="text-xs text-slate-600 mt-1">u/s {n.section}</div>}
                          </td>
                          <td className="px-4 py-3 align-top">
                            {n.reply_deadline ? (
                              <div
                                className={`text-xs font-medium ${
                                  isOverdue ? 'text-red-600 font-bold' : 'text-slate-700'
                                }`}
                              >
                                Due: {n.reply_deadline} {isOverdue ? '(OVERDUE)' : ''}
                              </div>
                            ) : (
                              <div className="text-xs text-slate-400">No reply deadline</div>
                            )}
                            {n.next_hearing_date && (
                              <div className="text-xs text-purple-700 mt-0.5">
                                Hearing: {n.next_hearing_date}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3 align-top text-xs text-slate-600">
                            <div>Assignee: {n.assigned_to || 'Unassigned'}</div>
                            <div>
                              Draft: {n.draft_version ? `v${n.draft_version}` : 'None'}
                              {n.approved_by_name ? ` • Approved by ${n.approved_by_name}` : ''}
                            </div>
                          </td>
                          <td className="px-4 py-3 align-top">
                            <Badge variant={statusBadgeVariant(n.status)} size="sm">
                              {n.status.replace(/_/g, ' ')}
                            </Badge>
                          </td>
                          <td className="px-4 py-3 align-top text-right">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={(e) => {
                                e.stopPropagation();
                                openDrawer(n);
                              }}
                            >
                              Open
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
      </div>

      {/* Create Notice Modal */}
      <Modal
        isOpen={showCreateModal}
        onClose={() => setShowCreateModal(false)}
        title="Register Statutory Notice"
        description="Log an Income Tax, GST, TDS, or ROC notice for tracking, drafting, and reviewer approval."
        size="xl"
      >
        <form onSubmit={handleCreateSubmit} className="space-y-4 max-h-[75vh] overflow-y-auto pr-1">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {clients.length > 0 ? (
              <Select
                label="Client *"
                value={form.client_id}
                onChange={(e) => setForm({ ...form, client_id: e.target.value })}
                options={clients.map((c) => ({
                  value: c.id,
                  label: `${c.name}${c.pan ? ` (${c.pan})` : ''}`,
                }))}
                required
              />
            ) : (
              <Input
                label="Client ID *"
                value={form.client_id}
                onChange={(e) => setForm({ ...form, client_id: e.target.value })}
                placeholder="Mongo ObjectId of client"
                required
              />
            )}

            <Select
              label="Domain *"
              value={form.domain}
              onChange={(e) => setForm({ ...form, domain: e.target.value as NoticeDomain })}
              options={DOMAIN_OPTIONS}
              required
            />

            <Input
              label="Notice Reference / DIN *"
              value={form.reference_number}
              onChange={(e) => setForm({ ...form, reference_number: e.target.value })}
              placeholder="e.g. ITBA/AST/S/143(2)/2024-25/101"
              required
            />

            <Input
              label="Issuing Authority *"
              value={form.issuing_authority}
              onChange={(e) => setForm({ ...form, issuing_authority: e.target.value })}
              placeholder="e.g. NFAC Delhi / CGST Range II"
              required
            />

            <Input
              label="Section / Provision"
              value={form.section || ''}
              onChange={(e) => setForm({ ...form, section: e.target.value })}
              placeholder="e.g. 143(2) / DRC-01 / 201(1)"
            />

            <Input
              label="Assessment / Financial Year"
              value={form.assessment_year || ''}
              onChange={(e) => setForm({ ...form, assessment_year: e.target.value })}
              placeholder="e.g. 2024-25"
            />

            <Input
              label="Issue Date"
              type="date"
              value={form.issue_date || ''}
              onChange={(e) => setForm({ ...form, issue_date: e.target.value })}
            />

            <Input
              label="Receipt Date"
              type="date"
              value={form.receipt_date || ''}
              onChange={(e) => setForm({ ...form, receipt_date: e.target.value })}
            />

            <Input
              label="Reply Deadline"
              type="date"
              value={form.reply_deadline || ''}
              onChange={(e) => setForm({ ...form, reply_deadline: e.target.value })}
            />

            <Input
              label="Next Hearing Date"
              type="date"
              value={form.next_hearing_date || ''}
              onChange={(e) => setForm({ ...form, next_hearing_date: e.target.value })}
            />

            <Input
              label="Assigned Professional"
              value={form.assigned_to || ''}
              onChange={(e) => setForm({ ...form, assigned_to: e.target.value })}
              placeholder="Name or user ID"
            />

            <Input
              label="Designated Reviewer"
              value={form.reviewer_id || ''}
              onChange={(e) => setForm({ ...form, reviewer_id: e.target.value })}
              placeholder="Partner / Manager name or ID"
            />
          </div>

          <Input
            label="Subject / Matter Summary"
            value={form.subject || ''}
            onChange={(e) => setForm({ ...form, subject: e.target.value })}
            placeholder="Brief description of notice allegation or query"
          />

          <div className="space-y-2">
            <label className="block text-sm font-medium text-gray-700">
              Supporting Document IDs (optional)
            </label>
            {documents.length > 0 && (
              <div className="max-h-28 overflow-y-auto border border-slate-200 rounded-lg p-2 space-y-1 bg-slate-50">
                {documents.slice(0, 20).map((d) => {
                  const checked = (form.supporting_doc_ids || []).includes(d.id);
                  return (
                    <label key={d.id} className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) => {
                          const cur = form.supporting_doc_ids || [];
                          setForm({
                            ...form,
                            supporting_doc_ids: e.target.checked
                              ? [...cur, d.id]
                              : cur.filter((x) => x !== d.id),
                          });
                        }}
                      />
                      <span>{d.original_filename || d.filename || d.id}</span>
                      {d.document_type && <span className="text-slate-400">({d.document_type})</span>}
                    </label>
                  );
                })}
              </div>
            )}
            <Input
              value={manualDocIdsText}
              onChange={(e) => setManualDocIdsText(e.target.value)}
              placeholder="Comma-separated document IDs (if any)"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <Button type="button" variant="secondary" onClick={() => setShowCreateModal(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={creating}>
              Register Notice
            </Button>
          </div>
        </form>
      </Modal>

      {/* Notice Detail Drawer */}
      {selectedNotice && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={() => setSelectedNotice(null)}>
          <div
            className="w-full max-w-2xl bg-white h-full shadow-2xl flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-label="Notice Detail Drawer"
          >
            {/* Drawer Header */}
            <div className="px-6 py-4 border-b border-slate-200 bg-slate-50 flex items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="info" size="sm">
                    {domainBadgeLabel(selectedNotice.domain)}
                  </Badge>
                  <Badge variant={statusBadgeVariant(selectedNotice.status)} size="sm">
                    {selectedNotice.status.replace(/_/g, ' ')}
                  </Badge>
                  {selectedNotice.section && (
                    <span className="text-xs font-medium text-slate-600">u/s {selectedNotice.section}</span>
                  )}
                </div>
                <h2 className="text-lg font-bold text-slate-900 mt-1">{selectedNotice.reference_number}</h2>
                <p className="text-xs text-slate-500">
                  {selectedNotice.client_name || selectedNotice.client_id} • {selectedNotice.issuing_authority}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedNotice(null)}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg"
                aria-label="Close detail drawer"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Drawer Tabs */}
            <div className="px-6 border-b border-slate-200 flex gap-4 text-xs font-semibold bg-white overflow-x-auto">
              {[
                { id: 'overview', label: 'Overview & Docs', icon: FileText },
                { id: 'draft', label: 'Draft, Approval & Response', icon: ShieldCheck },
                {
                  id: 'comments',
                  label: `Comments (${selectedNotice.comments?.length || 0})`,
                  icon: MessageSquare,
                },
                {
                  id: 'activities',
                  label: `Activity Trail (${activities.length})`,
                  icon: History,
                },
              ].map((t) => {
                const Icon = t.icon;
                const active = drawerTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setDrawerTab(t.id as any)}
                    className={`py-3 border-b-2 flex items-center gap-1.5 whitespace-nowrap transition-colors ${
                      active
                        ? 'border-primary-600 text-primary-700'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {t.label}
                  </button>
                );
              })}
            </div>

            {/* Drawer Body */}
            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              {drawerTab === 'overview' && (
                <div className="space-y-4">
                  {selectedNotice.subject && (
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-sm text-slate-700">
                      <div className="text-xs font-semibold text-slate-500 uppercase mb-1">Matter Summary</div>
                      {selectedNotice.subject}
                    </div>
                  )}

                  <div className="grid grid-cols-2 gap-3 text-xs">
                    <div className="p-3 rounded-lg border border-slate-200">
                      <div className="text-slate-500">Issue Date</div>
                      <div className="font-semibold text-slate-900 mt-0.5">{selectedNotice.issue_date || '—'}</div>
                    </div>
                    <div className="p-3 rounded-lg border border-slate-200">
                      <div className="text-slate-500">Receipt Date</div>
                      <div className="font-semibold text-slate-900 mt-0.5">{selectedNotice.receipt_date || '—'}</div>
                    </div>
                    <div className="p-3 rounded-lg border border-slate-200">
                      <div className="text-slate-500">Assigned Professional</div>
                      <div className="font-semibold text-slate-900 mt-0.5">
                        {selectedNotice.assigned_to || 'Unassigned'}
                      </div>
                    </div>
                    <div className="p-3 rounded-lg border border-slate-200">
                      <div className="text-slate-500">Designated Reviewer</div>
                      <div className="font-semibold text-slate-900 mt-0.5">
                        {selectedNotice.reviewer_id || 'Any Approver'}
                      </div>
                    </div>
                  </div>

                  <div className="border-t border-slate-200 pt-4 space-y-3">
                    <h3 className="text-sm font-semibold text-slate-900">Update Status, Deadlines & Supporting Docs</h3>
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                      <Select
                        label="Status"
                        value={editStatus}
                        onChange={(e) => setEditStatus(e.target.value as NoticeStatus)}
                        options={STATUS_OPTIONS}
                      />
                      <Input
                        label="Reply Deadline"
                        type="date"
                        value={editDeadline}
                        onChange={(e) => setEditDeadline(e.target.value)}
                      />
                      <Input
                        label="Next Hearing Date"
                        type="date"
                        value={editHearing}
                        onChange={(e) => setEditHearing(e.target.value)}
                      />
                    </div>
                    <Input
                      label="Supporting Document IDs (comma-separated)"
                      value={editDocsText}
                      onChange={(e) => setEditDocsText(e.target.value)}
                      placeholder="doc_id_1, doc_id_2"
                    />
                    {(selectedNotice.supporting_doc_ids || []).length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {(selectedNotice.supporting_doc_ids || []).map((docId) => (
                          <span
                            key={docId}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-slate-100 text-xs text-slate-700 border border-slate-200"
                          >
                            <Paperclip className="h-3 w-3" />
                            {docId}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="flex justify-end">
                      <Button size="sm" onClick={handleSaveOverview} loading={busyAction}>
                        Save Changes
                      </Button>
                    </div>
                  </div>
                </div>
              )}

              {drawerTab === 'draft' && (
                <div className="space-y-6">
                  {/* Step 1: Draft Reply Editor */}
                  <div className="rounded-xl border border-slate-200 p-4 space-y-3">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-sm font-bold text-slate-900">1. Draft Reply Editor</h3>
                        <p className="text-xs text-slate-500">
                          Version: v{selectedNotice.draft_version || 0}
                          {selectedNotice.draft_author_name
                            ? ` • Last authored by ${selectedNotice.draft_author_name}`
                            : ''}
                        </p>
                      </div>
                    </div>
                    <textarea
                      rows={6}
                      value={draftText}
                      onChange={(e) => setDraftText(e.target.value)}
                      placeholder="Draft your legal & factual reply points, computation reconciliations, and annexure references..."
                      className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-primary-500"
                    />
                    <div className="flex flex-wrap justify-end gap-2">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => handleSaveDraft(false)}
                        loading={busyAction}
                      >
                        Save Draft (DRAFT_READY)
                      </Button>
                      <Button
                        size="sm"
                        onClick={() => handleSaveDraft(true)}
                        loading={busyAction}
                      >
                        <Send className="h-3.5 w-3.5 mr-1.5" />
                        Submit for Reviewer Approval
                      </Button>
                    </div>
                  </div>

                  {/* Step 2: Independent Reviewer Approval Gate */}
                  <div className="rounded-xl border border-purple-200 bg-purple-50/40 p-4 space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-bold text-purple-950 flex items-center gap-1.5">
                          <ShieldCheck className="h-4 w-4 text-purple-700" />
                          2. Reviewer Approval Gate (SQC-1)
                        </h3>
                        <p className="text-xs text-purple-800 mt-0.5">
                          Requires <code className="bg-purple-100 px-1 rounded">notices:approve</code> permission and an
                          independent reviewer (preparer cannot self-approve).
                        </p>
                      </div>
                      {selectedNotice.approved_at && (
                        <Badge variant="success" size="sm">
                          Approved
                        </Badge>
                      )}
                    </div>

                    {selectedNotice.approved_at ? (
                      <div className="rounded-lg bg-white border border-emerald-200 p-3 text-xs text-emerald-900 space-y-1">
                        <div>
                          <strong>Approved by:</strong> {selectedNotice.approved_by_name || selectedNotice.approved_by}
                        </div>
                        <div>
                          <strong>Approved at:</strong> {new Date(selectedNotice.approved_at).toLocaleString()}
                        </div>
                        {selectedNotice.approval_notes && (
                          <div>
                            <strong>Notes:</strong> {selectedNotice.approval_notes}
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <Input
                          label="Reviewer Notes (optional)"
                          value={approvalNotes}
                          onChange={(e) => setApprovalNotes(e.target.value)}
                          placeholder="e.g. Verified judicial precedents & computation annexures."
                        />
                        <div className="flex justify-end">
                          <Button
                            size="sm"
                            onClick={handleApproveDraft}
                            loading={busyAction}
                            disabled={!selectedNotice.draft_reply}
                            className="bg-emerald-600 hover:bg-emerald-500 text-white"
                          >
                            <ShieldCheck className="h-4 w-4 mr-1.5" />
                            Approve Draft Reply
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Step 3: Manual Portal Response Recorder */}
                  <form onSubmit={handleRecordResponse} className="rounded-xl border border-slate-200 p-4 space-y-3">
                    <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                      <FileCheck2 className="h-4 w-4 text-slate-700" />
                      3. Record Final Manual Portal Submission
                    </h3>
                    {!selectedNotice.approved_at && (
                      <div className="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-xs text-amber-800">
                        Locked until draft reply receives independent reviewer approval.
                      </div>
                    )}
                    {selectedNotice.status === 'SUBMITTED_RECORDED' && (
                      <div className="rounded-lg bg-emerald-50 border border-emerald-200 p-3 text-xs text-emerald-900 space-y-1">
                        <div>
                          <strong>Portal Acknowledgement Ref:</strong> {selectedNotice.final_response_ref}
                        </div>
                        <div>
                          <strong>Recorded At:</strong>{' '}
                          {selectedNotice.submitted_at
                            ? new Date(selectedNotice.submitted_at).toLocaleString()
                            : '—'}
                        </div>
                        <div className="italic text-emerald-800 pt-1">
                          {selectedNotice.submission_disclaimer ||
                            'Submission was recorded manually by the practitioner. TaxShield never auto-submits or files directly on government portals.'}
                        </div>
                      </div>
                    )}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <Input
                        label="Portal Reference / ARN / Ack No *"
                        value={responseRef}
                        onChange={(e) => setResponseRef(e.target.value)}
                        placeholder="e.g. ARN-27240911223344"
                        required
                      />
                      <Input
                        label="Submission Date"
                        type="date"
                        value={submittedDate}
                        onChange={(e) => setSubmittedDate(e.target.value)}
                      />
                    </div>
                    <Input
                      label="Filing Notes (optional)"
                      value={responseNotes}
                      onChange={(e) => setResponseNotes(e.target.value)}
                      placeholder="Manually uploaded PDF & annexures on e-Filing / GST portal"
                    />
                    <div className="flex justify-end">
                      <Button
                        type="submit"
                        size="sm"
                        loading={busyAction}
                        disabled={!selectedNotice.approved_at}
                      >
                        Record Manual Submission
                      </Button>
                    </div>
                  </form>
                </div>
              )}

              {drawerTab === 'comments' && (
                <div className="space-y-4">
                  <form onSubmit={handleAddComment} className="space-y-2">
                    <label className="block text-xs font-semibold text-slate-700">Add Internal Team Comment</label>
                    <textarea
                      rows={3}
                      value={commentText}
                      onChange={(e) => setCommentText(e.target.value)}
                      placeholder="Internal case notes, hearing instructions, or document follow-up..."
                      className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-primary-500"
                      required
                    />
                    <div className="flex justify-end">
                      <Button type="submit" size="sm" loading={busyAction}>
                        Post Comment
                      </Button>
                    </div>
                  </form>

                  <div className="space-y-2 pt-2 border-t border-slate-200">
                    {(selectedNotice.comments || []).length === 0 ? (
                      <p className="text-xs text-slate-500 text-center py-6">No internal comments yet.</p>
                    ) : (
                      (selectedNotice.comments || []).map((c) => (
                        <div key={c.id} className="rounded-lg border border-slate-200 p-3 bg-slate-50/70">
                          <div className="flex items-center justify-between text-xs">
                            <span className="font-semibold text-slate-900">
                              {c.author_name}{' '}
                              <span className="text-slate-500 font-normal">({c.author_role})</span>
                            </span>
                            <span className="text-slate-400">
                              {new Date(c.created_at).toLocaleString()}
                            </span>
                          </div>
                          <p className="text-sm text-slate-700 mt-1 whitespace-pre-wrap">{c.body}</p>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}

              {drawerTab === 'activities' && (
                <div className="space-y-3">
                  {loadingActivities ? (
                    <PageLoading label="Loading activity timeline..." />
                  ) : activities.length === 0 ? (
                    <p className="text-xs text-slate-500 text-center py-6">No activities recorded yet.</p>
                  ) : (
                    <div className="relative pl-4 border-l-2 border-slate-200 space-y-4">
                      {activities.map((a) => (
                        <div key={a.id} className="relative">
                          <span className="w-2.5 h-2.5 rounded-full bg-primary-600 absolute -left-[21px] top-1.5 ring-4 ring-white" />
                          <div className="rounded-lg border border-slate-200 p-3 bg-white">
                            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                              <span className="font-bold text-slate-900">{a.action.replace(/_/g, ' ')}</span>
                              <span className="text-slate-400">
                                {new Date(a.created_at).toLocaleString()}
                              </span>
                            </div>
                            <div className="text-xs text-slate-500 mt-0.5">
                              By {a.actor_name || 'System'} ({a.actor_role || 'staff'})
                            </div>
                            {a.notes && <p className="text-xs text-slate-700 mt-1.5">{a.notes}</p>}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </DashboardLayout>
  );
}
