'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { api } from '@/lib/api';
import { formatCurrency } from '@/lib/utils';

const CANONICAL_PLANS = [
  {
    id: 'starter',
    badge: 'STARTER',
    name: 'Starter',
    price_inr: 99900,
    interval: 'monthly',
    seats: 3,
    clients: 25,
    storage: '1 GiB',
    features: [
      'Client Management & Practice Dashboard',
      'Task Management & Compliance Calendar',
      'Document Management',
      'Basic GST & TDS',
      'Tally XML Import (Tally Companion)',
    ],
  },
  {
    id: 'professional',
    badge: 'PROFESSIONAL',
    name: 'Professional',
    price_inr: 299900,
    interval: 'monthly',
    seats: 15,
    clients: 250,
    storage: '25 GiB',
    features: [
      'Everything in Starter',
      'Notice & Litigation Tracker',
      'Income Tax Management & Statutory Exports',
      'Audit Workpapers (SA 230) & Maker-Checker',
      'Advanced 8-Way GST Reconciliation',
      'Client Portal, Notifications & Tally Import/Export',
      'Practice Finance, Advance Tax & Document Intelligence',
    ],
  },
  {
    id: 'enterprise',
    badge: 'ENTERPRISE',
    name: 'Enterprise',
    price_inr: 799900,
    interval: 'monthly',
    seats: 100,
    clients: 5000,
    storage: '250 GiB',
    features: [
      'Everything in Professional',
      'Advanced RBAC Permissions & Audit Controls',
      'Multi-Branch Ready Architecture',
      'White-Labeling, Public API & Webhooks',
      'DSC & Credential Vault (Encrypted)',
      'ROC / MCA Compliance Tracker & Advanced Reporting',
    ],
  },
];

export default function PricingPage() {
  const [apiPlans, setApiPlans] = useState<any[]>([]);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getPlans().then((r) => setApiPlans(r.plans || [])).catch(() => setError('Could not load live plans — showing standard packaging'));
  }, []);

  const mergedPlans = CANONICAL_PLANS.map((cp) => {
    const live = apiPlans.find((p) => p.id === cp.id);
    return {
      ...cp,
      price_inr: live?.price_inr ?? cp.price_inr,
      interval: live?.interval ?? cp.interval,
      seats: live?.limits?.seats ?? cp.seats,
      clients: live?.limits?.clients ?? cp.clients,
    };
  });

  const price = (p: any) =>
    p.price_inr === 0 ? 'Free' : `${formatCurrency(p.price_inr / 100)} / ${p.interval === 'monthly' ? 'month' : p.interval}`;

  return (
    <div className="min-h-screen bg-white text-gray-900">
      <header className="border-b border-gray-100">
        <div className="max-w-6xl mx-auto px-4 h-16 flex items-center justify-between">
          <Link href="/" className="text-xl font-bold">
            TaxShield <span className="text-sm font-semibold text-emerald-600">Professional</span>
          </Link>
          <div className="flex items-center gap-3">
            <Link href="/login" className="text-sm font-medium text-gray-600 hover:text-gray-900">Sign in</Link>
            <Link href="/register" className="px-4 py-2 text-sm font-medium text-white bg-primary-600 rounded-lg">Get started</Link>
          </div>
        </div>
      </header>
      <main className="max-w-6xl mx-auto px-4 py-14">
        <div className="text-center">
          <span className="inline-block px-3 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 mb-3">
            Tally Companion &amp; Practice OS for Indian CA Firms
          </span>
          <h1 className="text-3xl font-bold">Packaging built for Solo CAs, Practices &amp; Multi-Partner Firms</h1>
          <p className="text-gray-500 mt-2">
            14-day evaluation on paid plans, no auto-billing. Non-destructive downgrades — your historical data always stays accessible and exportable.
          </p>
        </div>
        {error && <p className="text-center text-amber-700 text-xs mt-4" role="status">{error}</p>}
        <div className="mt-10 grid md:grid-cols-3 gap-6">
          {mergedPlans.map((p) => (
            <div
              key={p.id}
              className={`border rounded-xl p-6 flex flex-col ${
                p.id === 'professional' ? 'border-emerald-500 ring-1 ring-emerald-500/30 shadow-sm' : 'border-gray-200'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold tracking-wider uppercase text-emerald-700 bg-emerald-50 px-2.5 py-0.5 rounded-full">
                  {p.badge}
                </span>
                {p.id === 'professional' && (
                  <span className="text-[11px] font-semibold text-gray-500">Most Popular</span>
                )}
              </div>
              <h2 className="text-xl font-bold mt-3">{p.name}</h2>
              <p className="mt-1 text-2xl font-bold">
                {price(p)} <span className="text-xs font-normal text-gray-500">+ 18% GST</span>
              </p>
              <p className="text-xs font-semibold text-gray-700 mt-2 pb-3 border-b border-gray-100">
                Up to {p.seats} team seats · {p.clients.toLocaleString('en-IN')} clients · {p.storage} storage
              </p>
              <ul className="mt-4 space-y-1.5 text-sm text-gray-600 flex-1">
                {p.features.map((f: string) => (
                  <li key={f}>✓ {f}</li>
                ))}
              </ul>
              <Link href="/register" className="mt-6 text-center px-4 py-2.5 font-medium text-white bg-primary-600 hover:bg-primary-700 rounded-lg">
                Choose {p.badge}
              </Link>
            </div>
          ))}
        </div>
        <div className="text-center text-xs text-gray-500 mt-8 space-y-1">
          <p>All TaxShield SaaS invoices are issued in INR under SAC 998314 with 18% GST (CGST + SGST or IGST).</p>
          <p>Development &amp; pilot checkouts use our Mock Payment Gateway — TaxShield never stores credit/debit card numbers or CVVs.</p>
        </div>
      </main>
    </div>
  );
}
