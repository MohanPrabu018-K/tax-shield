'use client';

export type UserType =
  | 'individual'
  | 'freelancer'
  | 'business'
  | 'accountant'
  | 'ca'
  | 'ca_partner'
  | 'firm_owner'
  | 'managing_partner'
  | 'manager'
  | 'gst_specialist'
  | 'tax_specialist'
  | 'audit_staff'
  | 'practice_admin'
  | 'client'
  | 'viewer';

export interface WorkspaceProfile {
  userType: UserType;
  businessName: string;
  businessType: string;
  gstApplicable: boolean;
  tdsApplicable: boolean;
  incomeSources: string[];
  taxPeriod: string;
  completedAt: string;
}

const KEY = 'taxshield_workspace';

export function getWorkspace(): WorkspaceProfile | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as WorkspaceProfile) : null;
  } catch {
    return null;
  }
}

export function saveWorkspace(profile: WorkspaceProfile) {
  localStorage.setItem(KEY, JSON.stringify(profile));
}

export function clearWorkspace() {
  localStorage.removeItem(KEY);
}

/**
 * Modules shown for a user type in TaxShield Professional.
 * Phase 1 Simplification: standalone POS (`/pos`), standalone Inventory (`/inventory`),
 * standalone Intelligence (`/intelligence`), and user-facing Branch Management are
 * excluded from default navigation (historical data remains preserved on the backend).
 */
export function visibleModules(userType: UserType | undefined): Set<string> {
  const practiceCore = new Set([
    'practice',
    'clients',
    'tasks',
    'gst',
    'tds',
    'tax',
    'accounting',
    'invoices',
    'documents',
    'reports',
    'tally_companion',
  ]);

  if (!userType) return practiceCore;

  if (userType === 'individual' || userType === 'freelancer' || userType === 'client' || userType === 'viewer') {
    return new Set(['portal', 'invoices', 'documents', 'gst', 'tds', 'reports']);
  }

  if (userType === 'business') {
    return new Set(['accounting', 'invoices', 'documents', 'gst', 'tds', 'reports', 'portal']);
  }

  // CA / Practice Owner / Partners / Specialists / Accountants / Audit Staff
  return practiceCore;
}
