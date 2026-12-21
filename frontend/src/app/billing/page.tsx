'use client';

import { useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Badge } from '@/components/ui/Badge';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/Table';
import { PageLoading, EmptyState, ErrorState } from '@/components/ui/State';
import { formatCurrency } from '@/lib/utils';
import { ShieldCheck, Receipt, RefreshCw, ArrowUpRight, ArrowDownRight } from 'lucide-react';
import toast from 'react-hot-toast';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

interface CanonicalTier {
  id: 'starter' | 'professional' | 'enterprise';
  badge: string;
  name: string;
  defaultPricePaise: number;
  seats: number;
  clients: number;
  storageLabel: string;
  highlights: string[];
}

const CANONICAL_TIERS: CanonicalTier[] = [
  {
    id: 'starter',
    badge: 'STARTER',
    name: 'Starter',
    defaultPricePaise: 99900,
    seats: 3,
    clients: 25,
    storageLabel: '1 GiB',
    highlights: [
      'Client Management & Practice Dashboard',
      'Task Management & Compliance Calendar',
      'Document Management',
      'Basic GST & TDS Desks',
      'Tally XML Import (Tally Companion)',
    ],
  },
  {
    id: 'professional',
    badge: 'PROFESSIONAL',
    name: 'Professional',
    defaultPricePaise: 299900,
    seats: 15,
    clients: 250,
    storageLabel: '25 GiB',
    highlights: [
      'Everything in Starter',
      'Notice & Litigation Tracker',
      'Income Tax Desk & Statutory Exports',
      'SA 230 Audit Workpapers & Maker-Checker',
      '8-Way GST Recon, Client Portal & Tally Export',
      'Practice Finance, Advance Tax & Doc Intelligence',
    ],
  },
  {
    id: 'enterprise',
    badge: 'ENTERPRISE',
    name: 'Enterprise',
    defaultPricePaise: 799900,
    seats: 100,
    clients: 5000,
    storageLabel: '250 GiB',
    highlights: [
      'Everything in Professional',
      'Granular Permissions & Multi-Branch Ready',
      'White-Labeling, Public API & Webhooks',
      'DSC & Credential Vault (Encrypted)',
      'ROC / MCA Compliance Tracker & Enterprise Security',
    ],
  },
];

async function billingFetch(path: string, options: RequestInit = {}) {
  const token = api.getToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const errMsg =
      typeof data?.error === 'string'
        ? data.error
        : data?.error?.message || data?.detail?.message || data?.detail || `Request failed (${res.status})`;
    const err: any = new Error(errMsg);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export default function BillingPage() {
  const [sub, setSub] = useState<any>(null);
  const [ent, setEnt] = useState<any>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [plans, setPlans] = useState<any[]>([]);
  const [invoices, setInvoices] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wantPlan, setWantPlan] = useState<'starter' | 'professional' | 'enterprise'>('professional');
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'annual'>('monthly');
  const [provider, setProvider] = useState<'mock_gateway' | 'manual'>('mock_gateway');
  const [customerGstin, setCustomerGstin] = useState('');

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, e, h, p, inv] = await Promise.all([
        api.getSubscription(),
        api.getEntitlement(),
        api.getBillingHistory(),
        api.getPlans(),
        billingFetch('/billing/invoices').catch(() => ({ invoices: [] })),
      ]);
      setSub(s);
      setEnt(e);
      setHistory(h.history || []);
      setPlans(p.plans || []);
      setInvoices(inv.invoices || inv.items || (Array.isArray(inv) ? inv : []));
    } catch (err: any) {
      setError(err?.response?.data?.error || err?.message || 'Failed to load billing');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const planRank: Record<string, number> = {
    free: 0,
    starter: 1,
    business: 2,
    pro: 2,
    professional: 2,
    ca: 3,
    enterprise: 3,
  };

  const currentPlanId = (ent?.plan || sub?.plan || 'free').toLowerCase();
  const isDowngrade = (planRank[wantPlan] ?? 0) < (planRank[currentPlanId] ?? 0);

  const handlePlanAction = async (mode: 'upgrade' | 'downgrade') => {
    setBusy(true);
    try {
      const payload = {
        plan: wantPlan,
        billing_cycle: billingCycle,
        provider,
        customer_gstin: customerGstin.trim() || undefined,
      };
      const endpoint = mode === 'upgrade' ? '/billing/upgrade' : '/billing/downgrade';
      const r = await billingFetch(endpoint, { method: 'POST', body: JSON.stringify(payload) });
      toast.success(r.message || `Plan ${mode}d to ${wantPlan.toUpperCase()}`);
      await load();
    } catch (err: any) {
      if (err?.status === 404) {
        try {
          const fallback = await api.checkout(wantPlan, provider === 'mock_gateway' ? 'manual' : provider);
          toast.success(fallback.message || 'Subscription updated');
          await load();
          return;
        } catch (fbErr: any) {
          toast.error(fbErr?.response?.data?.error || fbErr?.message || 'Plan update failed');
          return;
        }
      }
      toast.error(err?.message || `Plan ${mode} failed`);
    } finally {
      setBusy(false);
    }
  };

  const renew = async () => {
    setBusy(true);
    try {
      const r = await billingFetch('/billing/renew', {
        method: 'POST',
        body: JSON.stringify({
          billing_cycle: billingCycle,
          provider,
          customer_gstin: customerGstin.trim() || undefined,
        }),
      });
      toast.success(r.message || 'Subscription renewed and GST invoice issued');
      await load();
    } catch (err: any) {
      toast.error(err?.message || 'Renewal failed');
    } finally {
      setBusy(false);
    }
  };

  const trial = async () => {
    setBusy(true);
    try {
      const r = await api.startTrial(wantPlan);
      toast.success(r.message);
      await load();
    } catch (err: any) {
      toast.error(err?.response?.data?.error || err?.response?.data?.detail || 'Trial failed');
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    if (!window.confirm('Cancel subscription? Access continues until period end, then Free applies with all historical data retained.')) return;
    setBusy(true);
    try {
      await api.cancelSubscription();
      toast.success('Subscription cancelled — historical data retained');
      await load();
    } catch {
      toast.error('Cancellation failed');
    } finally {
      setBusy(false);
    }
  };

  const bar = (used: number, limit: number) => {
    const pct = Math.min(100, Math.round((used / Math.max(limit, 1)) * 100));
    return (
      <div className="h-2 bg-gray-100 rounded-full overflow-hidden" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full bg-primary-600" style={{ width: `${pct}%` }} />
      </div>
    );
  };

  const getTierPrice = (tier: CanonicalTier) => {
    const found = plans.find((p) => p.id === tier.id);
    const paise = found?.price_inr ?? tier.defaultPricePaise;
    return formatCurrency(paise / 100);
  };

  const getTierLimits = (tier: CanonicalTier) => {
    const found = plans.find((p) => p.id === tier.id);
    return {
      seats: found?.limits?.seats ?? tier.seats,
      clients: found?.limits?.clients ?? tier.clients,
    };
  };

  return (
    <DashboardLayout>
      <div className="space-y-6 max-w-5xl">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-2xl font-bold text-gray-900">TaxShield Professional Billing &amp; Packaging</h2>
            <p className="text-gray-500 mt-1">
              Canonical STARTER, PROFESSIONAL &amp; ENTERPRISE plans · GST invoicing (SAC 998314) · Non-destructive downgrades
            </p>
          </div>
          {currentPlanId !== 'free' && (
            <Button variant="secondary" size="sm" onClick={renew} disabled={busy}>
              <RefreshCw className="h-4 w-4 mr-1.5" /> Renew Period
            </Button>
          )}
        </div>

        <Card className="border-sky-200 bg-sky-50/70">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-sky-950">
            <ShieldCheck className="h-5 w-5 text-sky-700 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">Mock Payment Gateway Notice (Pilot / Development Mode)</p>
              <p className="text-sky-900/90 mt-0.5">
                Payments processed via <code className="px-1 bg-sky-100 rounded">mock_gateway</code> or <code className="px-1 bg-sky-100 rounded">manual</code> simulate checkout and issue TaxShield GST invoices (SAC 998314, 18% GST) without charging any real card. TaxShield never stores card numbers, PAN/card tokens, or CVVs.
              </p>
            </div>
          </CardContent>
        </Card>

        {loading ? <PageLoading /> : error ? <ErrorState message={error} onRetry={load} /> : (
          <>
            <div className="grid sm:grid-cols-4 gap-4">
              <Card><CardContent className="p-4">
                <p className="text-xs uppercase text-gray-500">Current plan</p>
                <p className="text-xl font-bold">{ent?.plan_name || currentPlanId.toUpperCase()} <span className="text-xs font-normal text-gray-500">· {sub?.status}</span></p>
              </CardContent></Card>
              <Card><CardContent className="p-4">
                <p className="text-xs uppercase text-gray-500">Seats / Clients Cap</p>
                <p className="text-xl font-bold">{ent?.limits?.seats ?? '—'} seats · {ent?.limits?.clients ?? '—'} clients</p>
              </CardContent></Card>
              <Card><CardContent className="p-4">
                <p className="text-xs uppercase text-gray-500">Trial ends</p>
                <p className="text-xl font-bold">{sub?.trial_ends_at ? String(sub.trial_ends_at).slice(0, 10) : '—'}</p>
              </CardContent></Card>
              <Card><CardContent className="p-4">
                <p className="text-xs uppercase text-gray-500">Period ends</p>
                <p className="text-xl font-bold">{sub?.current_period_end ? String(sub.current_period_end).slice(0, 10) : '—'}</p>
              </CardContent></Card>
            </div>

            <div className="grid md:grid-cols-3 gap-4">
              {CANONICAL_TIERS.map((tier) => {
                const limits = getTierLimits(tier);
                const isCurrent = currentPlanId === tier.id;
                return (
                  <Card key={tier.id} className={isCurrent ? 'border-emerald-500 ring-1 ring-emerald-500/40' : ''}>
                    <CardHeader className="pb-2">
                      <div className="flex items-center justify-between">
                        <Badge variant={tier.id === 'professional' ? 'info' : tier.id === 'enterprise' ? 'success' : 'default'}>
                          {tier.badge}
                        </Badge>
                        {isCurrent && <span className="text-xs font-semibold text-emerald-700">Active Plan</span>}
                      </div>
                      <CardTitle className="mt-2">{tier.name}</CardTitle>
                      <p className="text-2xl font-bold text-gray-900">
                        {getTierPrice(tier)} <span className="text-xs font-normal text-gray-500">/ month + 18% GST</span>
                      </p>
                      <p className="text-xs text-gray-600 font-medium">
                        {limits.seats} team seats · {limits.clients.toLocaleString('en-IN')} clients · {tier.storageLabel} storage
                      </p>
                    </CardHeader>
                    <CardContent className="space-y-3 text-xs text-gray-600">
                      <ul className="space-y-1">
                        {tier.highlights.map((h) => (
                          <li key={h}>✓ {h}</li>
                        ))}
                      </ul>
                      <Button
                        size="sm"
                        variant={wantPlan === tier.id ? 'primary' : 'secondary'}
                        className="w-full"
                        onClick={() => setWantPlan(tier.id)}
                      >
                        {wantPlan === tier.id ? 'Selected Below' : `Select ${tier.badge}`}
                      </Button>
                    </CardContent>
                  </Card>
                );
              })}
            </div>

            <Card>
              <CardHeader><CardTitle>Usage vs Plan Limits</CardTitle></CardHeader>
              <CardContent>
                <div className="grid sm:grid-cols-2 gap-4">
                  {Object.entries(ent?.limits || {})
                    .filter(([k]) => k !== 'storage_bytes' && k !== 'assistant_per_day')
                    .map(([k, limit]) => (
                      <div key={k}>
                        <p className="text-sm flex justify-between">
                          <span className="capitalize">{k}</span>
                          <span>{ent?.usage?.[k] ?? 0} / {(limit as number).toLocaleString('en-IN')}</span>
                        </p>
                        {bar(ent?.usage?.[k] ?? 0, limit as number)}
                      </div>
                    ))}
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader><CardTitle>Upgrade, Downgrade, Trial &amp; GST Billing</CardTitle></CardHeader>
              <CardContent className="space-y-4">
                <div className="grid sm:grid-cols-4 gap-3">
                  <Select
                    label="Target Plan"
                    value={wantPlan}
                    onChange={(e) => setWantPlan(e.target.value as any)}
                    options={CANONICAL_TIERS.map((t) => ({
                      value: t.id,
                      label: `${t.badge} (${getTierPrice(t)}/mo)`,
                    }))}
                  />
                  <Select
                    label="Billing Cycle"
                    value={billingCycle}
                    onChange={(e) => setBillingCycle(e.target.value as any)}
                    options={[
                      { value: 'monthly', label: 'Monthly' },
                      { value: 'annual', label: 'Annual (12 months)' },
                    ]}
                  />
                  <Select
                    label="Payment Provider"
                    value={provider}
                    onChange={(e) => setProvider(e.target.value as any)}
                    options={[
                      { value: 'mock_gateway', label: 'Mock Gateway (Instant Sim)' },
                      { value: 'manual', label: 'Manual Activation' },
                    ]}
                  />
                  <Input
                    label="Firm GSTIN (Optional)"
                    value={customerGstin}
                    onChange={(e) => setCustomerGstin(e.target.value.toUpperCase())}
                    placeholder="27ABCDE1234F1Z5"
                  />
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => handlePlanAction(isDowngrade ? 'downgrade' : 'upgrade')} disabled={busy}>
                    {isDowngrade ? (
                      <><ArrowDownRight className="h-4 w-4 mr-1.5" /> Downgrade to {wantPlan.toUpperCase()}</>
                    ) : (
                      <><ArrowUpRight className="h-4 w-4 mr-1.5" /> Upgrade / Subscribe to {wantPlan.toUpperCase()}</>
                    )}
                  </Button>
                  <Button variant="secondary" onClick={trial} disabled={busy}>
                    Start 14-day Trial
                  </Button>
                  {currentPlanId !== 'free' && (
                    <Button variant="secondary" onClick={renew} disabled={busy}>
                      <RefreshCw className="h-4 w-4 mr-1.5" /> Renew Current Plan
                    </Button>
                  )}
                  {sub?.status !== 'CANCELLED' && currentPlanId !== 'free' && (
                    <Button variant="danger" onClick={cancel} disabled={busy}>
                      Cancel Subscription
                    </Button>
                  )}
                </div>
                <p className="text-xs text-gray-500">
                  Non-destructive downgrade policy: switching to a lower tier or cancelling never deletes existing clients, members, documents, or historical financial records — reads and exports remain available.
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Receipt className="h-5 w-5 text-emerald-600" />
                  TaxShield GST Billing Invoices (SAC 998314)
                </CardTitle>
              </CardHeader>
              <CardContent className="p-0">
                {invoices.length === 0 ? (
                  <div className="p-6">
                    <EmptyState title="No GST billing invoices yet" body="Upgrade, renew, or run a mock gateway checkout to generate a TaxShield GST invoice (SAC 998314)." />
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Invoice #</TableHead>
                        <TableHead>Plan / Cycle</TableHead>
                        <TableHead>SAC</TableHead>
                        <TableHead className="text-right">Base</TableHead>
                        <TableHead className="text-right">GST (18%)</TableHead>
                        <TableHead className="text-right">Total</TableHead>
                        <TableHead>Provider</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Date</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {invoices.map((inv: any, idx: number) => {
                        const base = Number(inv.base_amount_paise ?? 0) / 100;
                        const gst = (Number(inv.cgst_paise ?? 0) + Number(inv.sgst_paise ?? 0) + Number(inv.igst_paise ?? 0)) / 100;
                        const total = Number(inv.total_paise ?? 0) / 100;
                        return (
                          <TableRow key={inv.id || inv.invoice_number || idx}>
                            <TableCell className="font-mono text-xs font-semibold">{inv.invoice_number}</TableCell>
                            <TableCell className="capitalize text-xs">{inv.plan_id} · {inv.billing_cycle || 'monthly'}</TableCell>
                            <TableCell className="font-mono text-xs">{inv.sac_code || '998314'}</TableCell>
                            <TableCell className="text-right">{formatCurrency(base)}</TableCell>
                            <TableCell className="text-right">{formatCurrency(gst)}</TableCell>
                            <TableCell className="text-right font-semibold">{formatCurrency(total)}</TableCell>
                            <TableCell className="text-xs">{inv.provider || 'mock_gateway'}</TableCell>
                            <TableCell><Badge variant={inv.status === 'PAID' ? 'success' : 'warning'}>{inv.status}</Badge></TableCell>
                            <TableCell className="text-xs text-gray-500">{inv.issued_at ? String(inv.issued_at).slice(0, 10) : '—'}</TableCell>
                          </TableRow>
                        );
                      })}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader><CardTitle>Subscription Event History</CardTitle></CardHeader>
              <CardContent>
                {(history || []).length === 0 ? <EmptyState title="No billing events" body="Checkouts, trials, renewals and cancellations appear here." /> : (
                  <ul className="text-sm space-y-1">
                    {history.map((h: any, i: number) => (
                      <li key={i} className="border-b border-gray-100 py-1">{h.event}{h.plan ? ` · ${h.plan}` : ''} <span className="text-gray-400">· {String(h.at).slice(0, 10)}</span></li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
