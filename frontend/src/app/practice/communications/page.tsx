'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import {
  CommsChannel,
  CommsTemplate,
  CommunicationLog,
  CommunicationPreferences,
  commsApi,
} from '@/lib/api/comms';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Modal } from '@/components/ui/Modal';
import { EmptyState, ErrorState, PageLoading } from '@/components/ui/State';
import {
  AlertTriangle,
  BellRing,
  CheckCircle2,
  Mail,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  ShieldOff,
  SlidersHorizontal,
} from 'lucide-react';
import toast from 'react-hot-toast';

interface ClientSummary {
  id: string;
  name: string;
  email?: string;
  phone?: string;
  contact?: string;
  pan?: string;
}

function extractApiError(err: any, fallback: string): string {
  const data = err?.response?.data;
  if (typeof data?.detail === 'string') return data.detail;
  if (typeof data?.error === 'string') return data.error;
  if (data?.detail?.message) return data.detail.message;
  if (data?.error?.message) return data.error.message;
  return fallback;
}

function statusBadgeVariant(status: string): 'default' | 'info' | 'warning' | 'success' | 'danger' {
  switch (status) {
    case 'SENT_MOCK':
    case 'DELIVERED_MOCK':
      return 'success';
    case 'FAILED':
      return 'danger';
    case 'OPTED_OUT':
      return 'warning';
    case 'QUEUED':
    case 'RETRYING':
    default:
      return 'info';
  }
}

export default function PracticeCommunicationsPage() {
  const [templates, setTemplates] = useState<CommsTemplate[]>([]);
  const [banner, setBanner] = useState<string>(
    'Development/Test Mode — Mock Email & WhatsApp Providers Active (Zero External Messages Sent)'
  );
  const [clients, setClients] = useState<ClientSummary[]>([]);
  const [logs, setLogs] = useState<CommunicationLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Filters
  const [filterClientId, setFilterClientId] = useState('');
  const [filterChannel, setFilterChannel] = useState('');
  const [filterStatus, setFilterStatus] = useState('');

  // Client Consent & Opt-out Management
  const [prefsClientId, setPrefsClientId] = useState('');
  const [prefs, setPrefs] = useState<CommunicationPreferences | null>(null);
  const [loadingPrefs, setLoadingPrefs] = useState(false);
  const [savingPrefs, setSavingPrefs] = useState(false);

  // Notice Reminders Dispatch
  const [dispatchChannel, setDispatchChannel] = useState<CommsChannel>('email');
  const [withinDays, setWithinDays] = useState('7');
  const [dispatchingNotices, setDispatchingNotices] = useState(false);

  // Send Reminder Modal
  const [showSendModal, setShowSendModal] = useState(false);
  const [sending, setSending] = useState(false);
  const [sendClientId, setSendClientId] = useState('');
  const [sendChannel, setSendChannel] = useState<CommsChannel>('email');
  const [sendTemplateKey, setSendTemplateKey] = useState('DOC_REQUEST_REMINDER');
  const [sendRecipient, setSendRecipient] = useState('');
  const [sendSubject, setSendSubject] = useState('');
  const [sendBody, setSendBody] = useState('');
  const [varPrimary, setVarPrimary] = useState('');
  const [varDueDate, setVarDueDate] = useState('');

  // Retry Modal
  const [retryTarget, setRetryTarget] = useState<CommunicationLog | null>(null);
  const [retryRecipient, setRetryRecipient] = useState('');
  const [retrying, setRetrying] = useState(false);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [tplRes, logRes] = await Promise.all([
        commsApi.getTemplates(),
        commsApi.getLogs({
          client_id: filterClientId || undefined,
          channel: filterChannel || undefined,
          status: filterStatus || undefined,
        }),
      ]);
      setTemplates(tplRes.templates || []);
      if (tplRes.banner) setBanner(tplRes.banner);
      setLogs(logRes || []);
    } catch (err: any) {
      setErrorMsg(extractApiError(err, 'Failed to load Communications Hub.'));
    } finally {
      setLoading(false);
    }
  }, [filterClientId, filterChannel, filterStatus]);

  const loadClients = useCallback(async () => {
    try {
      const list = await commsApi.getClients();
      setClients(list || []);
      if (list && list.length > 0) {
        setPrefsClientId((prev) => prev || list[0].id);
        setSendClientId((prev) => prev || list[0].id);
      }
    } catch {
      // Non-fatal preload
    }
  }, []);

  useEffect(() => {
    loadClients();
  }, [loadClients]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  const loadClientPreferences = useCallback(async (cid: string) => {
    if (!cid) {
      setPrefs(null);
      return;
    }
    setLoadingPrefs(true);
    try {
      const res = await commsApi.getPreferences(cid);
      setPrefs(res);
    } catch {
      setPrefs(null);
    } finally {
      setLoadingPrefs(false);
    }
  }, []);

  useEffect(() => {
    if (prefsClientId) {
      loadClientPreferences(prefsClientId);
    }
  }, [prefsClientId, loadClientPreferences]);

  // Auto-fill recipient when client or channel changes in Send Modal
  useEffect(() => {
    const cl = clients.find((c) => c.id === sendClientId);
    if (!cl) return;
    if (sendChannel === 'email') {
      setSendRecipient(cl.email || '');
    } else {
      setSendRecipient(cl.phone || cl.contact || '');
    }
  }, [sendClientId, sendChannel, clients]);

  const activeTemplate = useMemo(
    () => templates.find((t) => t.key === sendTemplateKey) || null,
    [templates, sendTemplateKey]
  );

  // Sync template preview into subject/body when template or channel switches
  useEffect(() => {
    if (!activeTemplate || sendTemplateKey === 'CUSTOM') return;
    const clName = clients.find((c) => c.id === sendClientId)?.name || 'Client';
    const replacements: Record<string, string> = {
      ...activeTemplate.default_vars,
      client_name: clName,
      due_date: varDueDate || activeTemplate.default_vars.due_date || 'upcoming deadline',
      document_list: varPrimary || activeTemplate.default_vars.document_list || 'supporting documents',
      compliance_type: varPrimary || activeTemplate.default_vars.compliance_type || 'Statutory Return',
      invoice_number: varPrimary || activeTemplate.default_vars.invoice_number || 'PI-2025-001',
      task_title: varPrimary || activeTemplate.default_vars.task_title || 'Pending Review',
      reference_number: varPrimary || activeTemplate.default_vars.reference_number || 'Statutory Notice',
    };
    const interpolate = (raw: string) =>
      raw.replace(/\{([a-zA-Z0-9_]+)\}/g, (_, key) => replacements[key] ?? `[${key}]`);

    setSendSubject(interpolate(activeTemplate.email_subject));
    setSendBody(
      interpolate(sendChannel === 'whatsapp' ? activeTemplate.whatsapp_body : activeTemplate.email_body)
    );
  }, [activeTemplate, sendTemplateKey, sendChannel, sendClientId, clients, varPrimary, varDueDate]);

  const stats = useMemo(() => {
    const total = logs.length;
    const sent = logs.filter((l) => l.status === 'SENT_MOCK' || l.status === 'DELIVERED_MOCK').length;
    const optedOut = logs.filter((l) => l.status === 'OPTED_OUT').length;
    const failed = logs.filter((l) => l.status === 'FAILED' || l.status === 'RETRYING').length;
    return { total, sent, optedOut, failed };
  }, [logs]);

  const handleTogglePref = async (field: 'email_opt_in' | 'whatsapp_opt_in', nextValue: boolean) => {
    if (!prefsClientId) return;
    setSavingPrefs(true);
    try {
      const updated = await commsApi.updatePreferences(prefsClientId, { [field]: nextValue });
      setPrefs(updated);
      toast.success('Client communication preference updated');
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to update preferences'));
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleDispatchNoticeReminders = async () => {
    setDispatchingNotices(true);
    try {
      const res = await commsApi.dispatchNoticeReminders({
        within_days: Math.max(0, Number(withinDays) || 7),
        channel: dispatchChannel,
        client_id: filterClientId || undefined,
      });
      toast.success(
        `Processed ${res.total_reminders} notice reminder(s): ${res.sent_count} sent (mock), ${res.opted_out_count} opted-out, ${res.failed_count} failed, ${res.skipped_count} skipped.`
      );
      await loadWorkspace();
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to dispatch notice reminders'));
    } finally {
      setDispatchingNotices(false);
    }
  };

  const handleSendSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sendClientId) {
      toast.error('Please select a client');
      return;
    }
    if (!sendRecipient.trim()) {
      toast.error('Recipient address or WhatsApp number is required');
      return;
    }
    setSending(true);
    try {
      const logEntry = await commsApi.send({
        client_id: sendClientId,
        channel: sendChannel,
        recipient: sendRecipient.trim(),
        template_key: sendTemplateKey === 'CUSTOM' ? undefined : sendTemplateKey,
        subject: sendSubject.trim() || undefined,
        body: sendBody.trim() || undefined,
        context: {
          due_date: varDueDate || undefined,
          document_list: varPrimary || undefined,
          compliance_type: varPrimary || undefined,
          invoice_number: varPrimary || undefined,
          task_title: varPrimary || undefined,
          reference_number: varPrimary || undefined,
        },
      });
      if (logEntry.status === 'OPTED_OUT') {
        toast('Message blocked by client opt-out preference (recorded as OPTED_OUT)', { icon: '🛡️' });
      } else if (logEntry.status === 'FAILED') {
        toast.error('Mock provider simulated delivery failure — use Retry in the log table');
      } else {
        toast.success(`Reminder logged (${logEntry.status})`);
      }
      setShowSendModal(false);
      await loadWorkspace();
    } catch (err: any) {
      toast.error(extractApiError(err, 'Failed to send reminder'));
    } finally {
      setSending(false);
    }
  };

  const openRetryModal = (log: CommunicationLog) => {
    setRetryTarget(log);
    setRetryRecipient(log.recipient || '');
  };

  const handleRetrySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!retryTarget) return;
    setRetrying(true);
    try {
      const updated = await commsApi.retryLog(retryTarget.id, retryRecipient);
      if (updated.status === 'SENT_MOCK') {
        toast.success(`Retry succeeded (${updated.status}, attempts: ${updated.attempts})`);
      } else if (updated.status === 'OPTED_OUT') {
        toast('Retry blocked by client opt-out (OPTED_OUT)', { icon: '🛡️' });
      } else {
        toast.error(`Retry still ${updated.status} (attempts: ${updated.attempts})`);
      }
      setRetryTarget(null);
      await loadWorkspace();
    } catch (err: any) {
      toast.error(extractApiError(err, 'Retry failed'));
    } finally {
      setRetrying(false);
    }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
                <MessageSquare className="h-6 w-6 text-primary-600" />
                Client Communications Hub
              </h1>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200">
                MOCK EMAIL • MOCK WHATSAPP
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Templated client reminders for documents, compliance deadlines, fee payments, tasks, and statutory notices
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={loadWorkspace} disabled={loading}>
              <RefreshCw className={`h-4 w-4 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
            <Button size="sm" onClick={() => setShowSendModal(true)}>
              <Send className="h-4 w-4 mr-1.5" />
              Send Reminder
            </Button>
          </div>
        </div>

        {/* Mandatory Development/Test Mock Provider Banner */}
        <div className="rounded-lg border border-amber-200 bg-amber-50/90 px-4 py-3 flex items-start gap-3 text-xs text-amber-900">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">{banner}</span>
            <p className="mt-0.5 text-amber-800">
              All messages are recorded deterministically in <code className="px-1 bg-amber-100 rounded">communication_logs</code>{' '}
              after checking <code className="px-1 bg-amber-100 rounded">communication_preferences</code>. Use{' '}
              <code className="px-1 bg-amber-100 rounded">fail+...</code> emails or{' '}
              <code className="px-1 bg-amber-100 rounded">whatsapp:+910000000000</code> to test failure & retry flows.
            </p>
          </div>
        </div>

        {/* Summary KPI Cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <Card variant="bordered" padding="sm">
            <div className="text-xs text-slate-500 font-medium">Total Communications</div>
            <div className="mt-1 text-2xl font-bold text-slate-900">{stats.total}</div>
          </Card>
          <Card variant="bordered" padding="sm">
            <div className="text-xs text-emerald-700 font-medium flex items-center gap-1">
              <CheckCircle2 className="h-3.5 w-3.5" /> Sent (Mock)
            </div>
            <div className="mt-1 text-2xl font-bold text-emerald-700">{stats.sent}</div>
          </Card>
          <Card variant="bordered" padding="sm">
            <div className="text-xs text-amber-700 font-medium flex items-center gap-1">
              <ShieldOff className="h-3.5 w-3.5" /> Opted Out Blocked
            </div>
            <div className="mt-1 text-2xl font-bold text-amber-700">{stats.optedOut}</div>
          </Card>
          <Card variant="bordered" padding="sm">
            <div className="text-xs text-red-700 font-medium flex items-center gap-1">
              <RotateCcw className="h-3.5 w-3.5" /> Failed / Retryable
            </div>
            <div className="mt-1 text-2xl font-bold text-red-700">{stats.failed}</div>
          </Card>
        </div>

        {/* Consent & Opt-Out + Notice Reminders Dispatch */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Client Consent & Opt-Out Toggles */}
          <Card variant="bordered" padding="md">
            <CardHeader className="mb-3">
              <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <SlidersHorizontal className="h-4 w-4 text-primary-600" />
                Client Consent & Opt-Out Preferences
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {clients.length > 0 ? (
                <Select
                  label="Select Client"
                  value={prefsClientId}
                  onChange={(e) => setPrefsClientId(e.target.value)}
                  options={clients.map((c) => ({
                    value: c.id,
                    label: `${c.name}${c.pan ? ` (${c.pan})` : ''}`,
                  }))}
                />
              ) : (
                <Input
                  label="Client ID"
                  value={prefsClientId}
                  onChange={(e) => setPrefsClientId(e.target.value)}
                  placeholder="Enter client ID to manage consent"
                />
              )}

              {loadingPrefs ? (
                <div className="text-xs text-slate-500 py-2">Loading consent preferences...</div>
              ) : prefs ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="rounded-lg border border-slate-200 p-3 flex items-center justify-between">
                    <div>
                      <div className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
                        <Mail className="h-3.5 w-3.5 text-slate-500" /> Email Reminders
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        {prefs.email_opt_in ? 'Opted In' : 'Opted Out'}
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant={prefs.email_opt_in ? 'secondary' : 'danger'}
                      disabled={savingPrefs}
                      onClick={() => handleTogglePref('email_opt_in', !prefs.email_opt_in)}
                    >
                      {prefs.email_opt_in ? 'Opt Out' : 'Opt In'}
                    </Button>
                  </div>

                  <div className="rounded-lg border border-slate-200 p-3 flex items-center justify-between">
                    <div>
                      <div className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
                        <MessageSquare className="h-3.5 w-3.5 text-slate-500" /> WhatsApp Reminders
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        {prefs.whatsapp_opt_in ? 'Opted In' : 'Opted Out'}
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant={prefs.whatsapp_opt_in ? 'secondary' : 'danger'}
                      disabled={savingPrefs}
                      onClick={() => handleTogglePref('whatsapp_opt_in', !prefs.whatsapp_opt_in)}
                    >
                      {prefs.whatsapp_opt_in ? 'Opt Out' : 'Opt In'}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="text-xs text-slate-500">Select a client to view or update opt-in status.</div>
              )}
            </CardContent>
          </Card>

          {/* Upcoming Notice Reminders Dispatch */}
          <Card variant="bordered" padding="md">
            <CardHeader className="mb-3">
              <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <BellRing className="h-4 w-4 text-primary-600" />
                Dispatch Upcoming Notice Reminders
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-xs text-slate-600">
                Queries the Notice & Litigation Tracker for upcoming or overdue reply deadlines and scheduled hearings,
                checks client consent preferences, and logs mock reminders.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Select
                  label="Channel"
                  value={dispatchChannel}
                  onChange={(e) => setDispatchChannel(e.target.value as CommsChannel)}
                  options={[
                    { value: 'email', label: 'Email (Mock)' },
                    { value: 'whatsapp', label: 'WhatsApp (Mock)' },
                  ]}
                />
                <Input
                  label="Lookahead Window (Days)"
                  type="number"
                  min={0}
                  max={90}
                  value={withinDays}
                  onChange={(e) => setWithinDays(e.target.value)}
                />
              </div>
              <div className="flex items-center justify-between pt-1">
                <span className="text-[11px] text-slate-500 flex items-center gap-1">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                  Respects client opt-out preferences
                </span>
                <Button
                  size="sm"
                  onClick={handleDispatchNoticeReminders}
                  loading={dispatchingNotices}
                >
                  <BellRing className="h-4 w-4 mr-1.5" />
                  Dispatch Notice Reminders
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Reusable Template Catalog */}
        <Card variant="bordered" padding="md">
          <CardHeader className="mb-3">
            <CardTitle className="text-sm font-bold text-slate-900">
              Reminder Templates ({templates.length})
            </CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-3">
              {templates.map((tpl) => (
                <div
                  key={tpl.key}
                  className="rounded-lg border border-slate-200 p-3 flex flex-col justify-between bg-slate-50/50"
                >
                  <div>
                    <Badge variant="info" size="sm">
                      {tpl.category.toUpperCase()}
                    </Badge>
                    <h4 className="mt-2 text-xs font-bold text-slate-900">{tpl.name}</h4>
                    <p className="mt-1 text-[11px] text-slate-600 line-clamp-3">{tpl.description}</p>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    className="mt-3 w-full"
                    onClick={() => {
                      setSendTemplateKey(tpl.key);
                      setShowSendModal(true);
                    }}
                  >
                    Use Template
                  </Button>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>

        {/* Delivery Logs Filter & Table */}
        <Card variant="bordered" padding="none" className="overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 mb-0">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
                Communication Delivery Logs ({logs.length})
              </CardTitle>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 md:w-2/3">
                <Select
                  value={filterClientId}
                  onChange={(e) => setFilterClientId(e.target.value)}
                  options={[
                    { value: '', label: 'All Clients' },
                    ...clients.map((c) => ({ value: c.id, label: c.name })),
                  ]}
                />
                <Select
                  value={filterChannel}
                  onChange={(e) => setFilterChannel(e.target.value)}
                  options={[
                    { value: '', label: 'All Channels' },
                    { value: 'email', label: 'Email' },
                    { value: 'whatsapp', label: 'WhatsApp' },
                  ]}
                />
                <Select
                  value={filterStatus}
                  onChange={(e) => setFilterStatus(e.target.value)}
                  options={[
                    { value: '', label: 'All Statuses' },
                    { value: 'SENT_MOCK', label: 'Sent (Mock)' },
                    { value: 'FAILED', label: 'Failed' },
                    { value: 'OPTED_OUT', label: 'Opted Out' },
                    { value: 'RETRYING', label: 'Retrying' },
                  ]}
                />
              </div>
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? (
              <div className="p-8">
                <PageLoading label="Loading communication logs..." />
              </div>
            ) : errorMsg ? (
              <ErrorState message={errorMsg} onRetry={loadWorkspace} />
            ) : logs.length === 0 ? (
              <EmptyState
                title="No communication logs recorded yet"
                body="Send a templated reminder or dispatch upcoming notice reminders to see deterministic delivery status, consent checks, and retry controls."
                action={
                  <Button size="sm" onClick={() => setShowSendModal(true)}>
                    <Send className="h-4 w-4 mr-1.5" />
                    Send First Reminder
                  </Button>
                }
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-sm">
                  <thead className="bg-slate-50/70 text-xs font-semibold text-slate-600 uppercase tracking-wider">
                    <tr>
                      <th className="px-4 py-3 text-left">Client & Recipient</th>
                      <th className="px-4 py-3 text-left">Channel / Provider</th>
                      <th className="px-4 py-3 text-left">Template & Message</th>
                      <th className="px-4 py-3 text-left">Status & Attempts</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {logs.map((log) => (
                      <tr key={log.id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-3 align-top">
                          <div className="font-semibold text-slate-900">
                            {log.client_name || log.client_id}
                          </div>
                          <div className="text-xs text-slate-500">{log.recipient}</div>
                          {log.created_at && (
                            <div className="text-[11px] text-slate-400 mt-0.5">
                              {new Date(log.created_at).toLocaleString()}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3 align-top">
                          <Badge variant="info" size="sm">
                            {log.channel.toUpperCase()}
                          </Badge>
                          <div className="text-xs text-slate-500 mt-1">{log.provider}</div>
                        </td>
                        <td className="px-4 py-3 align-top max-w-md">
                          <div className="text-xs font-semibold text-slate-800">
                            {log.template_key || 'CUSTOM_MESSAGE'}
                          </div>
                          {log.subject && (
                            <div className="text-xs text-slate-700 font-medium mt-0.5">
                              {log.subject}
                            </div>
                          )}
                          <div className="text-xs text-slate-500 mt-0.5 line-clamp-2">
                            {log.body_preview || log.body}
                          </div>
                          {log.error_message && (
                            <div className="text-[11px] text-red-600 mt-1">{log.error_message}</div>
                          )}
                        </td>
                        <td className="px-4 py-3 align-top">
                          <Badge variant={statusBadgeVariant(log.status)} size="sm">
                            {log.status}
                          </Badge>
                          <div className="text-xs text-slate-500 mt-1">
                            Attempts: {log.attempts} • Consent: {log.consent_verified ? 'Verified' : 'Blocked'}
                          </div>
                        </td>
                        <td className="px-4 py-3 align-top text-right">
                          {(log.status === 'FAILED' || log.status === 'RETRYING') && (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => openRetryModal(log)}
                            >
                              <RotateCcw className="h-3.5 w-3.5 mr-1" />
                              Retry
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
      </div>

      {/* Send Reminder Modal */}
      <Modal
        isOpen={showSendModal}
        onClose={() => setShowSendModal(false)}
        title="Send Client Reminder (Mock Provider)"
        description="Checks client consent preferences and logs simulated delivery to communication_logs."
        size="lg"
      >
        <form onSubmit={handleSendSubmit} className="space-y-4 max-h-[75vh] overflow-y-auto pr-1">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {clients.length > 0 ? (
              <Select
                label="Client *"
                value={sendClientId}
                onChange={(e) => setSendClientId(e.target.value)}
                options={clients.map((c) => ({ value: c.id, label: c.name }))}
                required
              />
            ) : (
              <Input
                label="Client ID *"
                value={sendClientId}
                onChange={(e) => setSendClientId(e.target.value)}
                placeholder="Client ObjectId"
                required
              />
            )}

            <Select
              label="Channel *"
              value={sendChannel}
              onChange={(e) => setSendChannel(e.target.value as CommsChannel)}
              options={[
                { value: 'email', label: 'Mock Email (mock_email)' },
                { value: 'whatsapp', label: 'Mock WhatsApp (mock_whatsapp)' },
              ]}
            />

            <Select
              label="Reminder Template"
              value={sendTemplateKey}
              onChange={(e) => setSendTemplateKey(e.target.value)}
              options={[
                ...templates.map((t) => ({ value: t.key, label: `${t.name} (${t.category})` })),
                { value: 'CUSTOM', label: 'Custom Message' },
              ]}
            />

            <Input
              label={sendChannel === 'email' ? 'Recipient Email *' : 'Recipient WhatsApp *'}
              value={sendRecipient}
              onChange={(e) => setSendRecipient(e.target.value)}
              placeholder={
                sendChannel === 'email' ? 'client@company.in (or fail+test@company.in)' : 'whatsapp:+919820011223'
              }
              helperText={
                sendChannel === 'email'
                  ? 'Prefix local part with fail+ to simulate failure'
                  : 'Use whatsapp:+910000000000 to simulate failure'
              }
              required
            />

            <Input
              label="Reference / Item (Optional)"
              value={varPrimary}
              onChange={(e) => setVarPrimary(e.target.value)}
              placeholder="e.g. Form 16 & Bank Statements / GSTR-3B / PI-001"
            />

            <Input
              label="Target Due Date (Optional)"
              type="date"
              value={varDueDate}
              onChange={(e) => setVarDueDate(e.target.value)}
            />
          </div>

          {sendChannel === 'email' && (
            <Input
              label="Subject"
              value={sendSubject}
              onChange={(e) => setSendSubject(e.target.value)}
              placeholder="Reminder subject"
            />
          )}

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Message Body Preview</label>
            <textarea
              rows={4}
              value={sendBody}
              onChange={(e) => setSendBody(e.target.value)}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
              placeholder="Enter reminder message..."
              required
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={() => setShowSendModal(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={sending}>
              <Send className="h-4 w-4 mr-1.5" />
              Send Mock Reminder
            </Button>
          </div>
        </form>
      </Modal>

      {/* Retry Failed Communication Modal */}
      <Modal
        isOpen={Boolean(retryTarget)}
        onClose={() => setRetryTarget(null)}
        title="Retry Failed Communication"
        description="Update the recipient if needed (e.g. remove fail+ prefix) and retry mock delivery."
        size="md"
      >
        <form onSubmit={handleRetrySubmit} className="space-y-4">
          <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 space-y-1">
            <div>
              <strong>Channel:</strong> {retryTarget?.channel?.toUpperCase()}
            </div>
            <div>
              <strong>Current Attempts:</strong> {retryTarget?.attempts}
            </div>
            {retryTarget?.error_message && (
              <div className="text-red-600">
                <strong>Last Error:</strong> {retryTarget.error_message}
              </div>
            )}
          </div>

          <Input
            label="Recipient (Override Optional)"
            value={retryRecipient}
            onChange={(e) => setRetryRecipient(e.target.value)}
            required
          />

          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setRetryTarget(null)}>
              Cancel
            </Button>
            <Button type="submit" loading={retrying}>
              <RotateCcw className="h-4 w-4 mr-1.5" />
              Retry Now
            </Button>
          </div>
        </form>
      </Modal>
    </DashboardLayout>
  );
}
