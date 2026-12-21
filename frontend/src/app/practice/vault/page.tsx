'use client';

import { useCallback, useEffect, useState } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { proApi, extractApiError, ClientOption } from '@/lib/api/pro';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { EmptyState, ErrorState, PageLoading } from '@/components/ui/State';
import { KeyRound, ShieldAlert, Eye, Ban } from 'lucide-react';
import toast from 'react-hot-toast';

export default function DscVaultPage() {
  const [items, setItems] = useState<any[]>([]);
  const [clients, setClients] = useState<ClientOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [form, setForm] = useState({ label: '', holder_name: '', credential_type: 'DSC_CLASS_3_SIGN', expiry_date: '', client_id: '', secret: '' });
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [vault, cl] = await Promise.all([proApi.listVault(), proApi.getClients().catch(() => [])]);
      setItems(vault.items || []); setClients(cl as ClientOption[]);
    } catch (err) {
      setError(extractApiError(err, 'Failed to load DSC vault. Enterprise plan with vault permission is required.'));
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const create = async () => {
    if (!form.label.trim()) { toast.error('Label is required'); return; }
    setBusy(true);
    try {
      await proApi.createVault({
        label: form.label, holder_name: form.holder_name || undefined,
        credential_type: form.credential_type, expiry_date: form.expiry_date || undefined,
        client_id: form.client_id || undefined, secret: form.secret || undefined,
      });
      toast.success('Vault entry stored (secret encrypted, never shown in lists)');
      setForm({ label: '', holder_name: '', credential_type: 'DSC_CLASS_3_SIGN', expiry_date: '', client_id: '', secret: '' });
      load();
    } catch (err) { toast.error(extractApiError(err, 'Could not store vault entry')); }
    finally { setBusy(false); }
  };

  const reveal = async (item: any) => {
    if (!confirm(`Reveal secret for "${item.label}"? This is audited and shown once.`)) return;
    try {
      const r = await proApi.revealVault(item.id);
      toast.success(`Secret for ${r.label || 'entry'}: ${r.secret}`, { duration: 15000 });
    } catch (err) { toast.error(extractApiError(err, 'Reveal failed (no secret stored, or permission/MFA required)')); }
  };

  const revoke = async (item: any) => {
    if (!confirm(`Revoke vault entry "${item.label}"? Stored secret will be destroyed.`)) return;
    try { await proApi.revokeVault(item.id); toast.success('Vault entry revoked'); load(); }
    catch (err) { toast.error(extractApiError(err, 'Revoke failed')); }
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2"><KeyRound className="h-6 w-6" /> DSC &amp; Credential Vault</h1>
          <p className="text-sm text-gray-500 mt-1">Encrypted credential references with masked listing, expiry reminders and audited reveal. DSC private keys stay on the hardware token — TaxShield never stores private-key material.</p>
        </div>

        <Card>
          <CardHeader><CardTitle>Add vault entry</CardTitle></CardHeader>
          <CardContent>
            <div className="grid md:grid-cols-3 gap-3">
              <Input label="Label" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} placeholder="Director DSC — Apex" />
              <Input label="Holder name" value={form.holder_name} onChange={(e) => setForm({ ...form, holder_name: e.target.value })} />
              <Select label="Type" value={form.credential_type} onChange={(e) => setForm({ ...form, credential_type: e.target.value })}
                options={[{ value: 'DSC_CLASS_3_SIGN', label: 'DSC Class 3 (Sign)' }, { value: 'DSC_CLASS_3_ENCRYPT', label: 'DSC Class 3 (Encrypt)' }, { value: 'OTHER_CREDENTIAL', label: 'Other credential' }]} />
              <Input label="Expiry date" type="date" value={form.expiry_date} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} />
              <Select label="Client (optional)" value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })}
                placeholder="Firm-level credential" options={clients.map((c) => ({ value: c.id, label: c.name }))} />
              <Input label="Secret (optional, encrypted at rest)" type="password" value={form.secret} onChange={(e) => setForm({ ...form, secret: e.target.value })} placeholder="Leave blank for token-held DSC" />
            </div>
            <div className="flex items-center gap-2 mt-3 text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              Never paste a DSC private key or .pfx password for token export here — the vault rejects private-key material. Portal passwords belong with the token holder.
            </div>
            <Button className="mt-4" loading={busy} onClick={create}>Store securely</Button>
          </CardContent>
        </Card>

        {loading ? <PageLoading /> : error ? <ErrorState message={error} onRetry={load} /> : items.length === 0 ? (
          <EmptyState title="No vault entries yet" body="Add DSC expiry references to get 90/30-day reminders before tokens expire." />
        ) : (
          <Card>
            <CardContent className="p-0">
              <div className="divide-y">
                {items.map((item) => (
                  <div key={item.id} className="p-4 flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="font-medium text-sm">{item.label} <span className="text-gray-400">· {item.credential_type}</span></p>
                      <p className="text-xs text-gray-500">{item.holder_name || '—'} · Expiry: {item.expiry_date || 'not set'} · Secret: {item.secret_masked || 'token-held (none stored)'}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge variant={item.expiry_status === 'EXPIRED' ? 'danger' : item.reminder_due ? 'warning' : 'success'}>
                        {item.expiry_status}{item.days_to_expiry != null ? ` · ${item.days_to_expiry}d` : ''}
                      </Badge>
                      {item.has_secret_stored && (
                        <Button size="sm" variant="secondary" onClick={() => reveal(item)}><Eye className="h-3.5 w-3.5 mr-1" /> Reveal</Button>
                      )}
                      <Button size="sm" variant="danger" onClick={() => revoke(item)}><Ban className="h-3.5 w-3.5 mr-1" /> Revoke</Button>
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        )}
      </div>
    </DashboardLayout>
  );
}
