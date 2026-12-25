'use client';

import { ReactNode, useEffect } from 'react';
import { useCallback, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { CLIENT_ALLOWED_HREFS, Sidebar } from '@/components/layout/Sidebar';
import type { RbacMe } from '@/components/layout/Sidebar';
import { Header } from '@/components/layout/Header';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/utils';
import { apiHttp } from '@/lib/api/http';
import { ErrorState, PageLoading } from '@/components/ui/State';

interface DashboardLayoutProps {
  children: ReactNode;
}

export function DashboardLayout({ children }: DashboardLayoutProps) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, loading } = useAuth();
  const [rbacMe, setRbacMe] = useState<RbacMe | null>(null);
  const [rbacLoading, setRbacLoading] = useState(true);
  const [rbacError, setRbacError] = useState<string | null>(null);

  const loadRbac = useCallback(async () => {
    setRbacLoading(true);
    setRbacError(null);
    try {
      const response = await apiHttp.get<RbacMe>('/rbac/me');
      setRbacMe(response.data);
    } catch {
      setRbacMe(null);
      setRbacError('Role-based navigation is unavailable.');
    } finally {
      setRbacLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!loading && !user) {
      router.push('/login');
    }
  }, [user, loading, router]);

  useEffect(() => {
    if (user) void loadRbac();
  }, [user, loadRbac]);

  useEffect(() => {
    if (
      rbacMe?.role === 'client' &&
      !CLIENT_ALLOWED_HREFS.has(pathname)
    ) {
      router.replace('/portal');
    }
  }, [pathname, rbacMe, router]);

  if (loading) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <div className="animate-spin rounded-full h-8 w-8 border-4 border-primary-600 border-t-transparent" />
      </div>
    );
  }

  if (!user) return null;
  if (rbacMe?.role === 'client' && !CLIENT_ALLOWED_HREFS.has(pathname)) return null;

  return (
    <div className="min-h-screen bg-gray-50">
      <Sidebar
        me={rbacMe}
        loading={rbacLoading}
        error={rbacError}
        onRetry={() => void loadRbac()}
      />
      <div className={cn('lg:ml-64', 'transition-all duration-200')}>
        <Header
          me={rbacMe}
          rbacLoading={rbacLoading}
          rbacError={rbacError}
          onRetryRbac={() => void loadRbac()}
        />
        <main className="p-4 sm:p-6 lg:p-8" role="main">
          {rbacLoading ? (
            <PageLoading label="Checking workspace access…" />
          ) : rbacError ? (
            <ErrorState message={rbacError} onRetry={() => void loadRbac()} />
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}