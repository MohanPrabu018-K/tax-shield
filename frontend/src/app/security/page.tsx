'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import axios from 'axios';
import toast from 'react-hot-toast';
import {
  ShieldCheck,
  ShieldAlert,
  Lock,
  LogOut,
  KeyRound,
  HardDrive,
  Activity,
  RefreshCw,
} from 'lucide-react';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { Sidebar } from '@/components/layout/Sidebar';
import { Header } from '@/components/layout/Header';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

const SAFEGUARDS: { title: string; detail: string; status: string }[] = [
  {
    title: 'Authentication & Sessions',
    detail:
      'JWT bearer sessions bound to token_version for instant logout-all revocation, bcrypt-hashed passwords, rate-limited login/register/password-reset.',
    status: 'Enforced',
  },
  {
    title: 'TOTP MFA & Role Prioritization',
    detail:
      'RFC 6238 TOTP authenticator app MFA with hashed single-use recovery codes. Prioritized for Firm Owner, Managing Partner, Partner, and Practice Admin.',
    status: 'Active',
  },
  {
    title: '12-Role RBAC & Client Isolation',
    detail:
      'Server-side permission checks, client/engagement assignment ACLs, SQC-1 maker-checker self-approval block, and ACCESS_DENIED telemetry.',
    status: 'Enforced',
  },
  {
    title: 'DSC & Credential Vault Encryption',
    detail:
      'Fernet (AES-128-CBC + HMAC-SHA256) with HKDF key derivation. Fails closed in production if VAULT_ENCRYPTION_KEY is unset; rejects raw .pfx/.p12/PEM private keys.',
    status: 'Fail-Closed',
  },
  {
    title: 'Tamper-Evident Backups & Restore Guard',
    detail:
      'Extended JSON dumps across all core and Professional collections, SHA-256 file manifests, optional HMAC seal, dry-run verification, and over-production restore block.',
    status: 'Verified',
  },
  {
    title: 'Transport & File Safeguards',
    detail:
      'Single-origin CORS, nosniff/X-Frame-Options/Referrer-Policy headers, 10 MB upload cap, allowlisted MIME/extensions, and authenticated downloads only.',
    status: 'Enforced',
  },
];

interface AccessLogItem {
  id: string;
  event: string;
  email?: string;
  ip?: string;
  request_id?: string;
  created_at?: string;
  meta?: Record<string, unknown>;
}

interface SecurityPolicy {
  require_mfa_for_privileged_roles: boolean;
  privileged_mfa_roles: string[];
  coverage?: {
    total_members: number;
    total_mfa_enabled: number;
    privileged_members: number;
    privileged_mfa_enabled: number;
  };
}

function getAuthHeaders(): Record<string, string> {
  const token =
    api.getToken() || (typeof window !== 'undefined' ? localStorage.getItem('token') : null);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export default function SecurityPage() {
  const { user, loading: authLoading } = useAuth();
  const [me, setMe] = useState<any>(null);
  const [policy, setPolicy] = useState<SecurityPolicy | null>(null);
  const [logs, setLogs] = useState<AccessLogItem[]>([]);
  const [sessions, setSessions] = useState<any[]>([]);
  const [eventFilter, setEventFilter] = useState<string>('');
  const [loadingData, setLoadingData] = useState(false);
  const [loggingOutAll, setLoggingOutAll] = useState(false);
  const [updatingPolicy, setUpdatingPolicy] = useState(false);
  const [logsForbidden, setLogsForbidden] = useState(false);

  const loadSecurityPosture = useCallback(async () => {
    const headers = getAuthHeaders();
    if (!headers.Authorization) return;
    setLoadingData(true);
    setLogsForbidden(false);
    try {
      const [meRes, policyRes, sessRes] = await Promise.all([
        axios.get(`${API_BASE}/rbac/me`, { headers }),
        axios.get(`${API_BASE}/rbac/policy`, { headers }),
        axios.get(`${API_BASE}/auth/sessions`, { headers }).catch(() => ({ data: { sessions: [] } })),
      ]);
      setMe(meRes.data);
      setPolicy(policyRes.data);
      setSessions(sessRes.data?.sessions || []);

      if (meRes.data?.permissions?.includes('firm:manage_rbac')) {
        const params = eventFilter ? { event: eventFilter, limit: 50 } : { limit: 50 };
        const logsRes = await axios.get(`${API_BASE}/rbac/access-logs`, { headers, params });
        setLogs(logsRes.data?.logs || []);
      } else {
        setLogsForbidden(true);
      }
    } catch (err: any) {
      if (err?.response?.status === 403) {
        setLogsForbidden(true);
      } else {
        toast.error(err?.response?.data?.detail || 'Could not load security posture');
      }
    } finally {
      setLoadingData(false);
    }
  }, [eventFilter]);

  useEffect(() => {
    if (!authLoading && user) {
      loadSecurityPosture();
    }
  }, [authLoading, user, loadSecurityPosture]);

  const handleLogoutAll = async () => {
    setLoggingOutAll(true);
    try {
      const res = await axios.post(
        `${API_BASE}/auth/logout-all`,
        {},
        { headers: getAuthHeaders() }
      );
      if (res.data?.access_token) {
        api.setToken(res.data.access_token);
      }
      toast.success('All other active sessions have been revoked');
      await loadSecurityPosture();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to revoke sessions');
    } finally {
      setLoggingOutAll(false);
    }
  };

  const handleToggleMfaPolicy = async () => {
    if (!policy) return;
    setUpdatingPolicy(true);
    try {
      const next = !policy.require_mfa_for_privileged_roles;
      const res = await axios.put(
        `${API_BASE}/rbac/policy`,
        { require_mfa_for_privileged_roles: next },
        { headers: getAuthHeaders() }
      );
      setPolicy((prev) =>
        prev
          ? { ...prev, require_mfa_for_privileged_roles: res.data.require_mfa_for_privileged_roles }
          : prev
      );
      toast.success(
        next
          ? 'Privileged roles now require MFA for governance & vault mutations'
          : 'MFA policy set to recommended (advisory)'
      );
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Could not update MFA policy');
    } finally {
      setUpdatingPolicy(false);
    }
  };

  const content = (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Security Posture & Access Logs</h1>
          <p className="text-xs text-slate-500 mt-1">
            Live RBAC access telemetry, MFA prioritization across privileged roles, session revocation,
            and encryption/backup safeguards.
          </p>
        </div>
        {user ? (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" onClick={loadSecurityPosture} loading={loadingData}>
              <RefreshCw className="h-4 w-4 mr-1.5" /> Refresh
            </Button>
            <Button size="sm" variant="danger" onClick={handleLogoutAll} loading={loggingOutAll}>
              <LogOut className="h-4 w-4 mr-1.5" /> Logout All Other Sessions
            </Button>
          </div>
        ) : (
          <Link
            href="/login"
            className="inline-flex items-center justify-center rounded-lg bg-primary-600 px-4 py-2 text-xs font-semibold text-white hover:bg-primary-700"
          >
            Sign in for Live Access Logs
          </Link>
        )}
      </div>

      {/* Authenticated Posture Cards */}
      {user && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Card className="border border-slate-200 shadow-sm">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-primary-600" /> Your Account MFA
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-slate-600">Current Role</span>
                <Badge variant="default">{me?.role_label || me?.role || 'User'}</Badge>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-600">TOTP MFA</span>
                {me?.mfa_enabled ? (
                  <Badge variant="success">Enabled</Badge>
                ) : (
                  <Badge variant={me?.mfa_recommended ? 'warning' : 'default'}>
                    {me?.mfa_recommended ? 'Recommended' : 'Disabled'}
                  </Badge>
                )}
              </div>
              <div className="pt-1">
                <Link href="/settings" className="text-primary-700 font-semibold hover:underline">
                  Manage TOTP & Recovery Codes →
                </Link>
              </div>
            </CardContent>
          </Card>

          <Card className="border border-slate-200 shadow-sm">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-emerald-600" /> Privileged MFA Policy
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-slate-600">Privileged Coverage</span>
                <span className="font-bold text-slate-900">
                  {policy?.coverage?.privileged_mfa_enabled ?? 0} /{' '}
                  {policy?.coverage?.privileged_members ?? 0}
                </span>
              </div>
              <div className="flex flex-wrap gap-1">
                {(policy?.privileged_mfa_roles || [
                  'firm_owner',
                  'managing_partner',
                  'partner',
                  'practice_admin',
                ]).map((r) => (
                  <span
                    key={r}
                    className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
                  >
                    {r}
                  </span>
                ))}
              </div>
              {me?.permissions?.includes('firm:manage_rbac') && (
                <div className="pt-1 flex items-center justify-between">
                  <span className="text-slate-600">Enforce MFA for privileged actions</span>
                  <Button
                    size="sm"
                    variant={policy?.require_mfa_for_privileged_roles ? 'primary' : 'secondary'}
                    onClick={handleToggleMfaPolicy}
                    loading={updatingPolicy}
                  >
                    {policy?.require_mfa_for_privileged_roles ? 'Enforced' : 'Advisory'}
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>

          <Card className="border border-slate-200 shadow-sm">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <Activity className="h-4 w-4 text-blue-600" /> Recent Personal Sessions
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-1.5 text-xs">
              {sessions.length === 0 ? (
                <p className="text-slate-500">No session events recorded yet.</p>
              ) : (
                sessions.slice(0, 4).map((s, idx) => (
                  <div key={idx} className="flex items-center justify-between text-[11px]">
                    <span className="font-mono text-slate-700">{s.action}</span>
                    <span className="text-slate-400">
                      {s.at ? new Date(s.at).toLocaleString() : ''}
                    </span>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Live RBAC Access Logs */}
      {user && (
        <Card className="border border-slate-200 shadow-sm overflow-hidden">
          <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 mb-0 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
            <CardTitle className="text-sm font-bold text-slate-900">
              Organization Security & Access Logs
            </CardTitle>
            {!logsForbidden && (
              <select
                aria-label="Filter access log events"
                value={eventFilter}
                onChange={(e) => setEventFilter(e.target.value)}
                className="rounded border border-slate-300 px-2.5 py-1 text-xs bg-white"
              >
                <option value="">All Events</option>
                <option value="ACCESS_DENIED">ACCESS_DENIED</option>
                <option value="LOGIN">LOGIN</option>
                <option value="LOGIN_FAILED">LOGIN_FAILED</option>
                <option value="MFA_VERIFIED">MFA_VERIFIED</option>
                <option value="LOGOUT_ALL">LOGOUT_ALL</option>
                <option value="TOKEN_REVOKED">TOKEN_REVOKED</option>
              </select>
            )}
          </CardHeader>
          <CardContent className="p-0">
            {logsForbidden ? (
              <div className="p-8 text-center text-xs text-slate-500 flex flex-col items-center gap-2">
                <Lock className="h-6 w-6 text-slate-400" />
                <span>
                  Organization-wide access logs require <code>firm:manage_rbac</code> permission.
                </span>
              </div>
            ) : logs.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No access log entries recorded for this filter yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                    <tr>
                      <th className="py-2.5 px-4">Event</th>
                      <th className="py-2.5 px-4">User</th>
                      <th className="py-2.5 px-4">IP / Request ID</th>
                      <th className="py-2.5 px-4">Details</th>
                      <th className="py-2.5 px-4 text-right">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {logs.map((log) => (
                      <tr key={log.id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-4">
                          <Badge
                            variant={
                              log.event === 'ACCESS_DENIED' || log.event === 'LOGIN_FAILED'
                                ? 'danger'
                                : log.event === 'LOGOUT_ALL'
                                ? 'warning'
                                : 'success'
                            }
                          >
                            {log.event}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-4 font-medium text-slate-800">
                          {log.email || '—'}
                        </td>
                        <td className="py-2.5 px-4 font-mono text-[11px] text-slate-500">
                          {log.ip || 'local'} • {log.request_id || 'n/a'}
                        </td>
                        <td className="py-2.5 px-4 text-[11px] text-slate-600">
                          {log.meta ? JSON.stringify(log.meta) : '—'}
                        </td>
                        <td className="py-2.5 px-4 text-right text-slate-500">
                          {log.created_at ? new Date(log.created_at).toLocaleString() : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Safeguards & Backup Summary */}
      <Card className="border border-slate-200 shadow-sm">
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <HardDrive className="h-4 w-4 text-slate-700" />
            Encryption, Backup & Operational Safeguards
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {SAFEGUARDS.map((item) => (
              <div
                key={item.title}
                className="rounded-lg border border-slate-200 p-3.5 text-xs bg-slate-50/50"
              >
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-semibold text-slate-900">{item.title}</h2>
                  <Badge variant="success">{item.status}</Badge>
                </div>
                <p className="mt-1.5 text-slate-600 leading-relaxed">{item.detail}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 flex items-center justify-between text-xs text-slate-500 border-t border-slate-100 pt-3">
            <span className="flex items-center gap-1.5">
              <ShieldAlert className="h-3.5 w-3.5 text-slate-400" />
              Report security concerns via Support — incidents follow a detected → reviewed workflow.
            </span>
            <Link href="/support" className="font-medium text-primary-700 hover:underline">
              Report an issue →
            </Link>
          </div>
        </CardContent>
      </Card>
    </div>
  );

  if (!authLoading && user) {
    return (
      <div className="min-h-screen bg-gray-50">
        <Sidebar />
        <div className="lg:ml-64 transition-all duration-200">
          <Header />
          <main className="p-4 sm:p-6 lg:p-8" role="main">
            {content}
          </main>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-white text-gray-900">
      <header className="border-b border-gray-100">
        <div className="max-w-6xl mx-auto px-4 h-16 flex items-center justify-between">
          <Link href="/" className="text-xl font-bold">
            TaxShield
          </Link>
          <div className="flex items-center gap-4 text-sm">
            <Link href="/support" className="font-medium text-primary-700 hover:underline">
              Report an issue →
            </Link>
          </div>
        </div>
      </header>
      <main className="px-4 py-10">{content}</main>
    </div>
  );
}
