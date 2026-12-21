'use client';

import { useState } from 'react';
import Link from 'next/link';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { api } from '@/lib/api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { PageLoading, EmptyState, ErrorState } from '@/components/ui/State';
import { Badge } from '@/components/ui/Badge';
import { useAsync } from '@/lib/useApi';
import { formatCurrency } from '@/lib/utils';
import { AlertTriangle, ArrowRight } from 'lucide-react';
import toast from 'react-hot-toast';

export default function IntelligencePage() {
  const [showLegacy, setShowLegacy] = useState(false);
  const anomalies = useAsync(() => api.getAnomalies());
  const health = useAsync(() => api.getHealth('2024-25'));
  const [opening, setOpening] = useState('100000');
  const [recv, setRecv] = useState('80000');
  const [pay, setPay] = useState('40000');
  const [tax, setTax] = useState('15000');
  const [recurring, setRecurring] = useState('25000');
  const [forecast, setForecast] = useState<any>(null);

  const runForecast = async () => {
    try {
      setForecast(await api.forecastCash({
        opening: parseFloat(opening), receivables_30: parseFloat(recv),
        payables_30: parseFloat(pay), tax_due_30: parseFloat(tax),
        recurring_30: parseFloat(recurring), months: 3,
      }));
    } catch {
      toast.error('Forecast failed');
    }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h2 className="text-2xl font-bold text-gray-900">Business Intelligence (Consolidated)</h2>
          <p className="text-gray-500 mt-1">Risk &amp; anomaly signals now live inside Reconciliation, Audit Workpapers &amp; Financial Reports</p>
        </div>

        <Card className="border-amber-200 bg-amber-50/70">
          <CardContent className="p-5 space-y-3">
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
              <div className="space-y-1.5 text-sm text-amber-950">
                <p className="font-semibold">Standalone Business Health, Cash Forecasting &amp; Anomaly Page is consolidated</p>
                <p className="text-amber-900/90">
                  In TaxShield Professional, anomaly detection is surfaced contextually inside <strong>8-Way GST Reconciliation</strong>, <strong>AIS / 26AS Reconciliation</strong>, and <strong>SA 230 Audit Workpapers</strong>, while Tax Readiness &amp; Cash Flow reside in <strong>Financial Reports</strong>. All historical data and APIs remain preserved.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Link href="/practice/gst" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700">
                8-Way GST Recon <ArrowRight className="h-3.5 w-3.5" />
              </Link>
              <Link href="/practice/workpapers" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-amber-300 text-amber-900 text-xs font-semibold hover:bg-amber-100">
                SA 230 Workpapers
              </Link>
              <Link href="/ais" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-amber-300 text-amber-900 text-xs font-semibold hover:bg-amber-100">
                AIS / 26AS Recon
              </Link>
              <Link href="/reports" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-amber-300 text-amber-900 text-xs font-semibold hover:bg-amber-100">
                Financial Reports
              </Link>
              <Button variant="secondary" size="sm" onClick={() => setShowLegacy((v) => !v)}>
                {showLegacy ? 'Hide Legacy Intelligence Tools' : 'Open Legacy Intelligence Tools (Preserved)'}
              </Button>
            </div>
          </CardContent>
        </Card>

        {showLegacy && (
        <>
        <div className="grid md:grid-cols-2 gap-6">
          <Card>
            <CardHeader><CardTitle>Financial health {health.data && `· ${health.data.score}/100`}</CardTitle></CardHeader>
            <CardContent>
              {health.loading ? <PageLoading /> : health.error ? <ErrorState message={health.error} onRetry={health.reload} /> : (
                <div className="text-sm space-y-1">
                  <p className="text-gray-500">Basis: {health.data?.basis}</p>
                  {(health.data?.negative || []).length === 0
                    ? <p className="text-green-700 font-medium">All factors positive.</p>
                    : health.data.negative.map((n: string) => <p key={n}>⚠ {n}</p>)}
                  <p className="text-xs text-gray-400">Period {health.data?.tax_period} · {health.data?.timestamp?.slice(0, 10)}</p>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>Anomalies ({anomalies.data?.count ?? 0})</CardTitle></CardHeader>
            <CardContent>
              {anomalies.loading ? <PageLoading /> : anomalies.error ? <ErrorState message={anomalies.error} onRetry={anomalies.reload} />
              : (anomalies.data?.flags || []).length === 0 ? <EmptyState title="No anomalies" body="Duplicate and high-value checks are clean." />
              : (
                <ul className="space-y-2 text-sm">
                  {(anomalies.data.flags || []).slice(0, 10).map((f: any, i: number) => (
                    <li key={i}><Badge variant="medium">{f.type}</Badge> <span className="text-gray-600">{f.detail}</span></li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader><CardTitle>Cash-flow forecast (30 / 60 / 90 days)</CardTitle></CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              <Input label="Opening (₹)" type="number" value={opening} onChange={(e) => setOpening(e.target.value)} />
              <Input label="Receivables (₹)" type="number" value={recv} onChange={(e) => setRecv(e.target.value)} />
              <Input label="Payables (₹)" type="number" value={pay} onChange={(e) => setPay(e.target.value)} />
              <Input label="Tax due (₹)" type="number" value={tax} onChange={(e) => setTax(e.target.value)} />
              <Input label="Recurring (₹)" type="number" value={recurring} onChange={(e) => setRecurring(e.target.value)} />
            </div>
            <Button variant="secondary" onClick={runForecast} className="mt-3">Project</Button>
            {forecast && (
              <div className="mt-3 text-sm">
                {(forecast.projection || []).map((p: any) => (
                  <p key={p.month} className="flex justify-between border-b border-gray-100 py-1">
                    <span>Month {p.month}</span><strong>{formatCurrency(p.projected_balance)}</strong>
                  </p>
                ))}
                <p className="text-xs text-gray-400 mt-2">
                  Assumptions: {forecast.assumptions?.method}, monthly net {formatCurrency(forecast.assumptions?.monthly_net)}. {forecast.assumptions?.guarantee}
                </p>
              </div>
            )}
          </CardContent>
        </Card>
        </>
        )}
      </div>
    </DashboardLayout>
  );
}
