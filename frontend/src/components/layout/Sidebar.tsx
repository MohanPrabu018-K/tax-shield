'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/lib/utils';
import {
  LayoutDashboard,
  CreditCard,
  Landmark,
  Users,
  UserRound,
  FileText,
  BookOpen,
  Scale,
  Sheet,
  Droplets,
  Receipt,
  LineChart,
  FolderOpen,
  ShieldCheck,
  ClipboardCheck,
  MessageCircle,
  Settings,
  Sparkles,
  Bell,
  UserCheck,
} from 'lucide-react';

interface NavItem {
  name: string;
  href: string;
  icon: any;
  badge?: string;
  /** Backend permission required to show this item (mirrors API enforcement). */
  perm?: string;
  /** SaaS plan feature required to show this item (mirrors API gating). */
  feature?: string;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

export const PRACTICE_GROUPS: NavGroup[] = [
  {
    label: 'Practice Management',
    items: [
      { name: 'Practice Overview', href: '/practice', icon: LayoutDashboard },
      { name: 'Practice Setup', href: '/practice/setup', icon: Sparkles },
      { name: 'Client Master 360°', href: '/practice/clients', icon: Users },
      { name: 'Leads & CRM', href: '/practice/crm', icon: UserRound },
      { name: 'Engagements', href: '/practice/engagements', icon: FileText },
    ],
  },
  {
    label: 'Work Management',
    items: [
      { name: 'All Tasks (12 Stages)', href: '/practice/tasks', icon: ClipboardCheck },
      { name: 'Team Workload', href: '/practice/team', icon: Users },
      { name: 'Review Queue', href: '/practice/reviews', icon: ShieldCheck, badge: 'SQC-1' },
      { name: 'Audit Workpapers', href: '/practice/workpapers', icon: BookOpen, badge: 'SA 230' },
    ],
  },
  {
    label: 'Compliance Desks',
    items: [
      { name: 'GST Practice Desk', href: '/practice/gst', icon: Receipt },
      { name: 'TDS Practice Desk', href: '/practice/tds', icon: Droplets },
      { name: 'Income Tax Desk', href: '/practice/tax', icon: Scale },
      { name: 'UDIN Tracker', href: '/practice/udin', icon: ShieldCheck, badge: 'ICAI' },
      { name: 'Compliance Calendar', href: '/practice/calendar', icon: ClipboardCheck },
    ],
  },
  {
    label: 'Professional Desks',
    items: [
      { name: 'Notice & Litigation Tracker', href: '/practice/notices', icon: Scale, badge: 'PRO', perm: 'notices:read' },
      { name: 'Tally Companion', href: '/practice/tally', icon: BookOpen, badge: 'XML', perm: 'tally:sync' },
      { name: 'Client Communications', href: '/practice/communications', icon: MessageCircle, perm: 'comms:send' },
      { name: 'Statutory File Preparation', href: '/practice/statutory', icon: FileText, perm: 'statutory:export' },
      { name: 'DSC & Credential Vault', href: '/practice/vault', icon: ShieldCheck, badge: 'ENT', perm: 'vault:read_masked', feature: 'dsc_vault' },
      { name: 'ROC / MCA Tracker', href: '/practice/mca', icon: ClipboardCheck, badge: 'ENT', perm: 'mca:manage', feature: 'mca_tracker' },
      { name: 'Advance Tax', href: '/practice/advance-tax', icon: Landmark, perm: 'tax:desk' },
      { name: 'Document Intelligence', href: '/practice/doc-intel', icon: Sparkles, feature: 'doc_intelligence' },
    ],
  },
  {
    label: 'Practice Finance',
    items: [
      { name: 'Fee & Billing', href: '/practice/finance', icon: CreditCard, perm: 'practice_finance:read' },
      { name: 'Plan & SaaS Billing', href: '/billing', icon: Receipt, perm: 'firm:manage_billing' },
    ],
  },
  {
    label: 'Client Portal',
    items: [
      { name: 'Client Portal View', href: '/portal', icon: Landmark },
    ],
  },
  {
    label: 'Client Accounting',
    items: [
      { name: 'Books & Ledger', href: '/accounting', icon: BookOpen },
      { name: 'Invoices & Sell', href: '/invoices', icon: FileText },
      { name: 'Banking', href: '/banking', icon: Landmark },
      { name: 'Transactions', href: '/transactions', icon: CreditCard },
      { name: 'AIS / Form 26AS', href: '/ais', icon: Sheet },
      { name: 'Month-End Close', href: '/close', icon: ClipboardCheck },
    ],
  },
  {
    label: 'Intelligence & Settings',
    items: [
      { name: 'CA Assistant', href: '/assistant', icon: MessageCircle, badge: 'AI' },
      { name: 'Reports & Analytics', href: '/reports', icon: LineChart },
      { name: 'Documents Vault', href: '/documents', icon: FolderOpen },
      { name: 'Notifications', href: '/notifications', icon: Bell },
      { name: 'Firm Settings', href: '/settings', icon: Settings },
    ],
  },
];

export interface RbacMe {
  role: string;
  role_label: string;
  plan: string;
  organization_name?: string;
  permissions: string[];
  entitled_features: string[];
}

/** Client-portal roles only ever see their own workspace surface. */
export const CLIENT_ALLOWED_HREFS = new Set(['/portal', '/documents', '/notifications', '/settings']);

export function visibleGroups(me: RbacMe): NavGroup[] {
  const perms = new Set(me.permissions || []);
  const features = new Set(me.entitled_features || []);
  return PRACTICE_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => {
      if (me.role === 'client' && !CLIENT_ALLOWED_HREFS.has(item.href)) return false;
      if (item.perm && !perms.has(item.perm)) return false;
      if (item.feature && !features.has(item.feature)) return false;
      return true;
    }),
  })).filter((group) => group.items.length > 0);
}

interface SidebarProps {
  me: RbacMe | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function Sidebar({ me, loading, error, onRetry }: SidebarProps) {
  const pathname = usePathname();
  const groups = me ? visibleGroups(me) : [];

  return (
    <aside className="fixed inset-y-0 left-0 z-50 w-64 bg-slate-900 text-slate-200 border-r border-slate-800 hidden lg:block" aria-label="Primary">
      <div className="flex flex-col h-full">
        {/* Brand Header */}
        <div className="flex items-center justify-between h-16 px-5 border-b border-slate-800 bg-slate-950/40">
          <Link href="/practice" className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <span className="text-base font-bold text-white tracking-tight">TaxShield</span>
              <span className="block text-[10px] font-semibold text-emerald-400 tracking-wider uppercase">
                Professional · Tally Companion
              </span>
            </div>
          </Link>
        </div>

        {/* Signed-in role + plan (real RBAC context from /api/rbac/me) */}
        <div className="px-4 py-3 bg-slate-950/60 border-b border-slate-800/80">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
            <UserCheck className="h-3 w-3 text-emerald-400" />
            {me ? me.role_label : 'Signed in'}
            {me?.plan && (
              <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 font-bold normal-case">
                {me.plan}
              </span>
            )}
          </p>
          {me?.organization_name && (
            <p className="text-xs text-slate-300 truncate mt-1" title={me.organization_name}>
              {me.organization_name}
            </p>
          )}
        </div>

        {/* Nav Links */}
        <nav className="flex-1 px-3 py-3 space-y-4 overflow-y-auto" aria-label="Main navigation">
          {loading ? (
            <p className="px-3 py-2 text-xs text-slate-400" role="status">Loading role-based navigation…</p>
          ) : error ? (
            <div className="px-3 py-2 text-xs text-rose-300" role="alert">
              <p>{error}</p>
              <button
                type="button"
                onClick={onRetry}
                className="mt-2 underline underline-offset-2 hover:text-white"
              >
                Retry
              </button>
            </div>
          ) : groups.map((group) => (
            <div key={group.label} className="space-y-1">
              <p className="px-3 text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                {group.label}
              </p>
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive = pathname === item.href || (item.href !== '/practice' && item.href !== '/dashboard' && pathname?.startsWith(item.href));
                return (
                  <Link
                    key={item.name}
                    href={item.href}
                    className={cn(
                      'flex items-center justify-between px-3 py-2 text-xs font-medium rounded-md transition-colors',
                      isActive
                        ? 'bg-emerald-500/15 text-emerald-400 font-semibold'
                        : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
                    )}
                  >
                    <div className="flex items-center gap-2.5">
                      <Icon className={cn('h-4 w-4 shrink-0', isActive ? 'text-emerald-400' : 'text-slate-400')} />
                      <span>{item.name}</span>
                    </div>
                    {item.badge && (
                      <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                        {item.badge}
                      </span>
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Footer Status */}
        <div className="p-3 border-t border-slate-800 bg-slate-950/40 text-[11px] text-slate-400 flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
            <span className="font-medium text-slate-300">Tally Companion OS</span>
          </div>
          <span className="text-[10px] text-slate-500">v2.0-IN</span>
        </div>
      </div>
    </aside>
  );
}
