'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import toast from 'react-hot-toast';
import {
  Shield,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
  Users,
  Link2,
  Trash2,
  KeyRound,
  CheckCircle2,
  AlertTriangle,
  Lock,
} from 'lucide-react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { PageLoading } from '@/components/ui/State';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

interface RbacRole {
  role: string;
  label: string;
  description: string;
  is_firm_wide: boolean;
  mfa_prioritized: boolean;
  permissions: string[];
}

interface RbacTemplate {
  name: string;
  description: string;
  role: string;
  permissions: string[];
}

interface FirmMember {
  id: string;
  organization_id: string;
  user_id: string;
  email: string;
  name: string;
  role: string;
  role_label: string;
  is_firm_wide: boolean;
  branch_id?: string | null;
  permission_template: string;
  permissions: string[];
  active: boolean;
  mfa_enabled: boolean;
  mfa_recommended: boolean;
}

interface ClientAssignment {
  id: string;
  client_id: string;
  user_id: string;
  role_override?: string | null;
  created_at?: string;
}

interface RbacMe {
  user_id: string;
  email: string;
  name: string;
  organization_id: string;
  organization_name: string;
  plan: string;
  seat_limit: number;
  role: string;
  role_label: string;
  permissions: string[];
  mfa_enabled: boolean;
  mfa_recommended: boolean;
  require_mfa_for_privileged_roles: boolean;
}

type TabKey = 'members' | 'assignments' | 'roles' | 'workload';

function getAuthHeaders(): Record<string, string> {
  const token =
    api.getToken() || (typeof window !== 'undefined' ? localStorage.getItem('token') : null);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export default function PracticeTeamPage() {
  const [tab, setTab] = useState<TabKey>('members');
  const [loading, setLoading] = useState(true);
  const [me, setMe] = useState<RbacMe | null>(null);
  const [roles, setRoles] = useState<RbacRole[]>([]);
  const [templates, setTemplates] = useState<Record<string, RbacTemplate>>({});
  const [members, setMembers] = useState<FirmMember[]>([]);
  const [assignments, setAssignments] = useState<ClientAssignment[]>([]);
  const [clients, setClients] = useState<any[]>([]);
  const [workload, setWorkload] = useState<any[]>([]);
  const [rbacForbidden, setRbacForbidden] = useState(false);

  // Add member state
  const [newEmail, setNewEmail] = useState('');
  const [newName, setNewName] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState('accountant');
  const [newTemplate, setNewTemplate] = useState('accountant');
  const [addingMember, setAddingMember] = useState(false);

  // Client assignment state
  const [assignUserId, setAssignUserId] = useState('');
  const [assignClientId, setAssignClientId] = useState('');
  const [assigning, setAssigning] = useState(false);

  const canManageRbac = Boolean(me?.permissions?.includes('firm:manage_rbac'));

  const loadAll = useCallback(async () => {
    setLoading(true);
    setRbacForbidden(false);
    const headers = getAuthHeaders();
    try {
      const [meRes, rolesRes] = await Promise.all([
        axios.get(`${API_BASE}/rbac/me`, { headers }),
        axios.get(`${API_BASE}/rbac/roles`, { headers }),
      ]);
      const meData: RbacMe = meRes.data;
      setMe(meData);
      setRoles(rolesRes.data?.roles || []);
      setTemplates(rolesRes.data?.templates || {});

      if (meData.permissions?.includes('firm:manage_rbac')) {
        const [memRes, assignRes, clientsRes] = await Promise.all([
          axios.get(`${API_BASE}/rbac/members`, { headers }),
          axios.get(`${API_BASE}/rbac/client-assignments`, { headers }),
          api.getPracticeClients().catch(() => []),
        ]);
        const memList: FirmMember[] = memRes.data?.members || [];
        setMembers(memList);
        setAssignments(assignRes.data?.assignments || []);
        setClients(Array.isArray(clientsRes) ? clientsRes : []);
        if (memList.length > 0 && !assignUserId) {
          setAssignUserId(memList[0].user_id);
        }
        if (Array.isArray(clientsRes) && clientsRes.length > 0 && !assignClientId) {
          setAssignClientId(clientsRes[0].id || clientsRes[0]._id);
        }
      } else {
        setRbacForbidden(true);
      }

      try {
        const wlRes = await api.getTeamWorkload();
        setWorkload(wlRes?.workload || []);
      } catch {
        setWorkload([]);
      }
    } catch (err: any) {
      if (err?.response?.status === 403) {
        setRbacForbidden(true);
      } else {
        toast.error(err?.response?.data?.detail || 'Failed to load team & RBAC workspace');
      }
    } finally {
      setLoading(false);
    }
  }, [assignClientId, assignUserId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const memberByUserId = useMemo(() => {
    const map: Record<string, FirmMember> = {};
    for (const m of members) map[m.user_id] = m;
    return map;
  }, [members]);

  const clientById = useMemo(() => {
    const map: Record<string, any> = {};
    for (const c of clients) {
      const id = c.id || c._id;
      if (id) map[String(id)] = c;
    }
    return map;
  }, [clients]);

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newEmail.trim()) {
      toast.error('Member email is required');
      return;
    }
    setAddingMember(true);
    try {
      await axios.post(
        `${API_BASE}/rbac/members`,
        {
          email: newEmail.trim(),
          name: newName.trim() || undefined,
          password: newPassword.trim() || undefined,
          role: newRole,
          permission_template: newTemplate,
        },
        { headers: getAuthHeaders() }
      );
      toast.success('Team member added');
      setNewEmail('');
      setNewName('');
      setNewPassword('');
      await loadAll();
    } catch (err: any) {
      const detail = err?.response?.data?.detail || err?.response?.data?.error;
      const msg =
        typeof detail === 'object' ? detail?.message || JSON.stringify(detail) : detail;
      toast.error(msg || 'Could not add team member');
    } finally {
      setAddingMember(false);
    }
  };

  const handleUpdateMember = async (
    memberId: string,
    patch: Partial<{ role: string; permission_template: string; active: boolean }>
  ) => {
    try {
      await axios.patch(`${API_BASE}/rbac/members/${memberId}`, patch, {
        headers: getAuthHeaders(),
      });
      toast.success('Member access updated');
      await loadAll();
    } catch (err: any) {
      const detail = err?.response?.data?.detail || err?.response?.data?.error;
      const msg = typeof detail === 'object' ? detail?.message : detail;
      toast.error(msg || 'Failed to update member');
    }
  };

  const handleAssignClient = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assignUserId || !assignClientId) {
      toast.error('Select both a team member and a client');
      return;
    }
    setAssigning(true);
    try {
      await axios.post(
        `${API_BASE}/rbac/client-assignments`,
        { user_id: assignUserId, client_id: assignClientId },
        { headers: getAuthHeaders() }
      );
      toast.success('Client assignment saved');
      await loadAll();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to assign client');
    } finally {
      setAssigning(false);
    }
  };

  const handleDeleteAssignment = async (id: string) => {
    try {
      await axios.delete(`${API_BASE}/rbac/client-assignments/${id}`, {
        headers: getAuthHeaders(),
      });
      toast.success('Assignment removed');
      await loadAll();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to remove assignment');
    }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">Team, Roles & RBAC Governance</h1>
            <p className="text-xs text-slate-500 mt-1">
              12-role firm permissions, permission templates, client-level ACLs, and MFA protection status
            </p>
          </div>
          {me && (
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="info">{me.organization_name || 'Practice Workspace'}</Badge>
              <Badge variant="default">Plan: {me.plan.toUpperCase()}</Badge>
              <Badge variant="default">Your Role: {me.role_label}</Badge>
              {me.mfa_enabled ? (
                <Badge variant="success">MFA Active</Badge>
              ) : me.mfa_recommended ? (
                <Badge variant="warning">MFA Recommended</Badge>
              ) : (
                <Badge variant="default">MFA Off</Badge>
              )}
            </div>
          )}
        </div>

        {me?.mfa_recommended && !me.mfa_enabled && (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
              <span>
                Your role (<strong>{me.role_label}</strong>) is a privileged role. Enable Two-Factor
                Authentication in Settings or Security to protect firm governance and vault unlock.
              </span>
            </div>
            <a
              href="/settings"
              className="font-semibold text-amber-900 underline whitespace-nowrap"
            >
              Configure MFA →
            </a>
          </div>
        )}

        {/* Navigation Tabs */}
        <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
          <Button
            size="sm"
            variant={tab === 'members' ? 'primary' : 'secondary'}
            onClick={() => setTab('members')}
          >
            <Users className="h-4 w-4 mr-1.5" />
            Members & Roles ({members.length})
          </Button>
          <Button
            size="sm"
            variant={tab === 'assignments' ? 'primary' : 'secondary'}
            onClick={() => setTab('assignments')}
          >
            <Link2 className="h-4 w-4 mr-1.5" />
            Client Assignments ({assignments.length})
          </Button>
          <Button
            size="sm"
            variant={tab === 'roles' ? 'primary' : 'secondary'}
            onClick={() => setTab('roles')}
          >
            <Shield className="h-4 w-4 mr-1.5" />
            12-Role Matrix & Templates
          </Button>
          <Button
            size="sm"
            variant={tab === 'workload' ? 'primary' : 'secondary'}
            onClick={() => setTab('workload')}
          >
            Workload Analytics
          </Button>
        </div>

        {loading ? (
          <PageLoading label="Loading team governance…" />
        ) : (
          <>
            {tab === 'members' && (
              <div className="space-y-6">
                {rbacForbidden && !canManageRbac ? (
                  <Card className="border border-slate-200">
                    <CardContent className="py-10 text-center space-y-2">
                      <Lock className="h-8 w-8 text-slate-400 mx-auto" />
                      <h3 className="text-sm font-semibold text-slate-900">
                        RBAC Administration Restricted
                      </h3>
                      <p className="text-xs text-slate-500 max-w-md mx-auto">
                        Your current role ({me?.role_label || 'Member'}) does not include{' '}
                        <code>firm:manage_rbac</code>. Firm Owners, Managing Partners, and Practice
                        Administrators manage team seats and role permissions.
                      </p>
                    </CardContent>
                  </Card>
                ) : (
                  <>
                    {/* Add Member Card */}
                    <Card className="border border-slate-200 shadow-sm">
                      <CardHeader className="pb-2">
                        <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                          <UserPlus className="h-4 w-4 text-primary-600" />
                          Add or Invite Team Member
                          {me && (
                            <span className="text-xs font-normal text-slate-500 ml-auto">
                              Seats used: {members.filter((m) => m.active).length} / {me.seat_limit}
                            </span>
                          )}
                        </CardTitle>
                      </CardHeader>
                      <CardContent>
                        <form
                          onSubmit={handleAddMember}
                          className="grid grid-cols-1 md:grid-cols-6 gap-3 items-end"
                        >
                          <div className="md:col-span-2">
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Work Email *
                            </label>
                            <input
                              type="email"
                              required
                              value={newEmail}
                              onChange={(e) => setNewEmail(e.target.value)}
                              placeholder="staff@cafirm.in"
                              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-primary-500"
                            />
                          </div>
                          <div>
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Full Name
                            </label>
                            <input
                              type="text"
                              value={newName}
                              onChange={(e) => setNewName(e.target.value)}
                              placeholder="Priya Sharma"
                              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-primary-500"
                            />
                          </div>
                          <div>
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Canonical Role
                            </label>
                            <select
                              value={newRole}
                              onChange={(e) => {
                                setNewRole(e.target.value);
                                setNewTemplate(e.target.value);
                              }}
                              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-primary-500"
                            >
                              {roles.map((r) => (
                                <option key={r.role} value={r.role}>
                                  {r.label}
                                </option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Permission Template
                            </label>
                            <select
                              value={newTemplate}
                              onChange={(e) => setNewTemplate(e.target.value)}
                              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-primary-500"
                            >
                              {Object.entries(templates).map(([key, t]) => (
                                <option key={key} value={key}>
                                  {t.name}
                                </option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Initial Password (opt.)
                            </label>
                            <div className="flex gap-2">
                              <input
                                type="password"
                                value={newPassword}
                                onChange={(e) => setNewPassword(e.target.value)}
                                placeholder="Min 8 chars"
                                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-primary-500"
                              />
                              <Button type="submit" size="sm" loading={addingMember}>
                                Add
                              </Button>
                            </div>
                          </div>
                        </form>
                      </CardContent>
                    </Card>

                    {/* Members Table */}
                    <Card className="border border-slate-200 shadow-sm overflow-hidden">
                      <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 mb-0">
                        <CardTitle className="text-sm font-bold text-slate-900">
                          Firm Members & Access Controls ({members.length})
                        </CardTitle>
                      </CardHeader>
                      <CardContent className="p-0">
                        <div className="overflow-x-auto">
                          <table className="w-full text-left text-xs">
                            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                              <tr>
                                <th className="py-3 px-4">Member</th>
                                <th className="py-3 px-4">Role</th>
                                <th className="py-3 px-4">Permission Template</th>
                                <th className="py-3 px-4">Scope</th>
                                <th className="py-3 px-4">MFA Status</th>
                                <th className="py-3 px-4">Status</th>
                                <th className="py-3 px-4 text-right">Actions</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {members.map((m) => (
                                <tr key={m.id} className="hover:bg-slate-50">
                                  <td className="py-3 px-4">
                                    <div className="font-semibold text-slate-900">
                                      {m.name || 'Unnamed User'}
                                    </div>
                                    <div className="text-slate-500">{m.email}</div>
                                  </td>
                                  <td className="py-3 px-4">
                                    <select
                                      aria-label={`Role for ${m.email}`}
                                      value={m.role}
                                      onChange={(e) =>
                                        handleUpdateMember(m.id, { role: e.target.value })
                                      }
                                      className="rounded border border-slate-300 px-2 py-1 text-xs bg-white"
                                    >
                                      {roles.map((r) => (
                                        <option key={r.role} value={r.role}>
                                          {r.label}
                                        </option>
                                      ))}
                                    </select>
                                  </td>
                                  <td className="py-3 px-4">
                                    <select
                                      aria-label={`Template for ${m.email}`}
                                      value={m.permission_template}
                                      onChange={(e) =>
                                        handleUpdateMember(m.id, {
                                          permission_template: e.target.value,
                                        })
                                      }
                                      className="rounded border border-slate-300 px-2 py-1 text-xs bg-white"
                                    >
                                      {Object.entries(templates).map(([key, t]) => (
                                        <option key={key} value={key}>
                                          {t.name}
                                        </option>
                                      ))}
                                    </select>
                                  </td>
                                  <td className="py-3 px-4">
                                    {m.is_firm_wide ? (
                                      <Badge variant="info">Firm-wide</Badge>
                                    ) : (
                                      <Badge variant="default">Assigned Only</Badge>
                                    )}
                                  </td>
                                  <td className="py-3 px-4">
                                    {m.mfa_enabled ? (
                                      <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                                        <ShieldCheck className="h-3.5 w-3.5" /> Protected
                                      </span>
                                    ) : m.mfa_recommended ? (
                                      <span className="inline-flex items-center gap-1 text-amber-700 font-medium">
                                        <ShieldAlert className="h-3.5 w-3.5" /> Recommended
                                      </span>
                                    ) : (
                                      <span className="text-slate-400">Optional (Off)</span>
                                    )}
                                  </td>
                                  <td className="py-3 px-4">
                                    <Badge variant={m.active ? 'success' : 'danger'}>
                                      {m.active ? 'ACTIVE' : 'INACTIVE'}
                                    </Badge>
                                  </td>
                                  <td className="py-3 px-4 text-right">
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      onClick={() =>
                                        handleUpdateMember(m.id, { active: !m.active })
                                      }
                                    >
                                      {m.active ? 'Deactivate' : 'Activate'}
                                    </Button>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </CardContent>
                    </Card>
                  </>
                )}
              </div>
            )}

            {tab === 'assignments' && (
              <div className="space-y-6">
                {rbacForbidden && !canManageRbac ? (
                  <Card className="border border-slate-200">
                    <CardContent className="py-10 text-center text-xs text-slate-500">
                      Only firm governance roles can modify client assignments.
                    </CardContent>
                  </Card>
                ) : (
                  <>
                    <Card className="border border-slate-200 shadow-sm">
                      <CardHeader className="pb-2">
                        <CardTitle className="text-sm font-bold text-slate-900">
                          Assign Staff or Client User to Client Workspace
                        </CardTitle>
                      </CardHeader>
                      <CardContent>
                        <form
                          onSubmit={handleAssignClient}
                          className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end"
                        >
                          <div>
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Team / Portal Member
                            </label>
                            <select
                              value={assignUserId}
                              onChange={(e) => setAssignUserId(e.target.value)}
                              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white"
                            >
                              <option value="">Select member…</option>
                              {members.map((m) => (
                                <option key={m.user_id} value={m.user_id}>
                                  {m.name || m.email} ({m.role_label})
                                </option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="block text-xs font-medium text-slate-700 mb-1">
                              Client
                            </label>
                            <select
                              value={assignClientId}
                              onChange={(e) => setAssignClientId(e.target.value)}
                              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white"
                            >
                              <option value="">Select client…</option>
                              {clients.map((c) => {
                                const cid = String(c.id || c._id);
                                return (
                                  <option key={cid} value={cid}>
                                    {c.name} {c.pan ? `(${c.pan})` : ''}
                                  </option>
                                );
                              })}
                            </select>
                          </div>
                          <div>
                            <Button type="submit" size="sm" loading={assigning}>
                              Assign Client Access
                            </Button>
                          </div>
                        </form>
                      </CardContent>
                    </Card>

                    <Card className="border border-slate-200 shadow-sm overflow-hidden">
                      <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 mb-0">
                        <CardTitle className="text-sm font-bold text-slate-900">
                          Active Client Assignments ({assignments.length})
                        </CardTitle>
                      </CardHeader>
                      <CardContent className="p-0">
                        {assignments.length === 0 ? (
                          <div className="p-8 text-center text-xs text-slate-500">
                            No explicit client assignments yet. Client-scoped staff roles require
                            explicit assignment before accessing client records.
                          </div>
                        ) : (
                          <table className="w-full text-left text-xs">
                            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                              <tr>
                                <th className="py-3 px-4">Member</th>
                                <th className="py-3 px-4">Role</th>
                                <th className="py-3 px-4">Client</th>
                                <th className="py-3 px-4 text-right">Revoke</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {assignments.map((a) => {
                                const m = memberByUserId[a.user_id];
                                const c = clientById[a.client_id];
                                return (
                                  <tr key={a.id} className="hover:bg-slate-50">
                                    <td className="py-3 px-4 font-medium text-slate-900">
                                      {m ? `${m.name} (${m.email})` : a.user_id}
                                    </td>
                                    <td className="py-3 px-4">
                                      <Badge variant="default">
                                        {m?.role_label || a.role_override || 'Assigned'}
                                      </Badge>
                                    </td>
                                    <td className="py-3 px-4 text-slate-700">
                                      {c ? c.name : a.client_id}
                                    </td>
                                    <td className="py-3 px-4 text-right">
                                      <button
                                        onClick={() => handleDeleteAssignment(a.id)}
                                        className="inline-flex items-center gap-1 text-rose-600 hover:text-rose-800 font-medium"
                                      >
                                        <Trash2 className="h-3.5 w-3.5" /> Remove
                                      </button>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        )}
                      </CardContent>
                    </Card>
                  </>
                )}
              </div>
            )}

            {tab === 'roles' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {roles.map((r) => (
                  <Card key={r.role} className="border border-slate-200 shadow-sm">
                    <CardHeader className="pb-2">
                      <div className="flex items-center justify-between gap-2">
                        <CardTitle className="text-sm font-bold text-slate-900">
                          {r.label}{' '}
                          <span className="text-xs font-mono font-normal text-slate-400">
                            ({r.role})
                          </span>
                        </CardTitle>
                        <div className="flex items-center gap-1.5">
                          {r.is_firm_wide ? (
                            <Badge variant="info">Firm-wide</Badge>
                          ) : (
                            <Badge variant="default">Client-scoped</Badge>
                          )}
                          {r.mfa_prioritized && (
                            <Badge variant="warning">
                              <KeyRound className="h-3 w-3 mr-1" /> MFA Prioritized
                            </Badge>
                          )}
                        </div>
                      </div>
                      <p className="text-xs text-slate-500 mt-1">{r.description}</p>
                    </CardHeader>
                    <CardContent>
                      <div className="flex flex-wrap gap-1.5">
                        {r.permissions.map((perm) => (
                          <span
                            key={perm}
                            className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 text-[11px] font-mono text-slate-700"
                          >
                            <CheckCircle2 className="h-2.5 w-2.5 text-emerald-600" />
                            {perm}
                          </span>
                        ))}
                      </div>
                    </CardContent>
                  </Card>
                ))}
              </div>
            )}

            {tab === 'workload' && (
              <Card className="border border-slate-200 shadow-sm overflow-hidden">
                <CardHeader className="bg-slate-50 border-b border-slate-200 px-5 py-3.5 mb-0">
                  <CardTitle className="text-sm font-bold text-slate-900 uppercase tracking-wide">
                    Team Capacity & Task Distribution ({workload.length} Professionals)
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-0">
                  {workload.length === 0 ? (
                    <div className="p-12 text-center text-xs text-slate-500">
                      No staff workload metrics available yet.
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase">
                          <tr>
                            <th className="py-3 px-4">Staff Member</th>
                            <th className="py-3 px-4">Role & Dept</th>
                            <th className="py-3 px-4 text-center">Open Tasks</th>
                            <th className="py-3 px-4 text-center">Overdue</th>
                            <th className="py-3 px-4 text-center">In Review</th>
                            <th className="py-3 px-4">Capacity Utilization</th>
                            <th className="py-3 px-4 text-right">Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {workload.map((w, idx) => (
                            <tr key={idx} className="hover:bg-slate-50 transition-colors">
                              <td className="py-3 px-4 font-bold text-slate-900">{w.name}</td>
                              <td className="py-3 px-4 text-slate-600 capitalize">
                                {w.role} •{' '}
                                <span className="text-slate-400 font-medium">{w.department}</span>
                              </td>
                              <td className="py-3 px-4 text-center font-bold text-slate-800">
                                {w.open_tasks}
                              </td>
                              <td className="py-3 px-4 text-center">
                                {w.overdue_tasks > 0 ? (
                                  <span className="font-bold text-rose-600">
                                    {w.overdue_tasks}
                                  </span>
                                ) : (
                                  <span className="text-slate-400">0</span>
                                )}
                              </td>
                              <td className="py-3 px-4 text-center font-semibold text-purple-700">
                                {w.pending_reviews}
                              </td>
                              <td className="py-3 px-4">
                                <div className="w-36 space-y-1">
                                  <div className="flex justify-between text-[10px] text-slate-500">
                                    <span>Load</span>
                                    <span className="font-bold">
                                      {w.capacity_utilization_pct}%
                                    </span>
                                  </div>
                                  <div className="w-full bg-slate-200 rounded-full h-1.5 overflow-hidden">
                                    <div
                                      className={`h-1.5 rounded-full ${
                                        w.capacity_utilization_pct > 80
                                          ? 'bg-rose-500'
                                          : w.capacity_utilization_pct > 50
                                          ? 'bg-amber-500'
                                          : 'bg-emerald-500'
                                      }`}
                                      style={{ width: `${w.capacity_utilization_pct}%` }}
                                    />
                                  </div>
                                </div>
                              </td>
                              <td className="py-3 px-4 text-right">
                                <Badge variant={w.status === 'overloaded' ? 'danger' : 'success'}>
                                  {w.status?.toUpperCase()}
                                </Badge>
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
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
