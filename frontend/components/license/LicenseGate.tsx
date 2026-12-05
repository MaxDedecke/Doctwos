"use client";

import { AlertTriangle, Lock, LogOut, X } from 'lucide-react';
import React, { useCallback, useEffect, useState } from 'react';

import { api } from '@/app/services/api';
import { CodenaLogo } from '@/components/Logo';
import { LicenseUpload } from '@/components/license/LicenseUpload';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { LICENSE_LOCKED_EVENT, formatLicenseDate, showsLicenseNotice, type LicenseStatus } from '@/lib/license';
import { cn } from '@/lib/utils';
import type { User } from '@/types/domain';

const REFRESH_MS = 15 * 60 * 1000;
const DISMISS_KEY = 'codena-license-notice-dismissed';

interface LicenseGateProps {
  currentUser: User | null;
  theme: string;
  onLogout: () => void;
  children: React.ReactNode;
}

/**
 * Zeigt bei gesperrter Lizenz statt der Anwendung die Sperrseite (Admins spielen dort eine neue
 * Lizenz ein) und kurz vor sowie nach dem Ablauf einen Hinweis. Die Sperre selbst setzt das Backend
 * durch (core/license_gate.py); dies hier ist nur die Darstellung.
 */
export function LicenseGate({ currentUser, theme, onLogout, children }: LicenseGateProps) {
  const [status, setStatus] = useState<LicenseStatus | null>(null);
  const [dismissed, setDismissed] = useState(false);

  const refresh = useCallback(() => {
    api.getLicenseStatus().then((res) => setStatus(res.data)).catch(() => undefined);
  }, []);

  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, REFRESH_MS);
    const onLocked = (event: Event) => {
      const detail = (event as CustomEvent<LicenseStatus | undefined>).detail;
      if (detail) setStatus(detail);
      else refresh();
    };
    window.addEventListener(LICENSE_LOCKED_EVENT, onLocked);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener(LICENSE_LOCKED_EVENT, onLocked);
    };
  }, [refresh]);

  useEffect(() => {
    if (status?.state === 'expiring' && window.sessionStorage.getItem(DISMISS_KEY) === status.valid_until) {
      queueMicrotask(() => setDismissed(true));
    }
  }, [status?.state, status?.valid_until]);

  if (status?.mode === 'locked') {
    return (
      <LicenseLockScreen
        status={status}
        isAdmin={!!currentUser?.is_admin}
        theme={theme}
        onLogout={onLogout}
        onInstalled={() => window.location.reload()}
      />
    );
  }

  const dismissible = status?.state === 'expiring';
  return (
    <>
      {children}
      {showsLicenseNotice(status) && !(dismissible && dismissed) && (
        <LicenseNotice
          status={status!}
          theme={theme}
          onDismiss={dismissible ? () => {
            window.sessionStorage.setItem(DISMISS_KEY, status!.valid_until ?? '');
            setDismissed(true);
          } : undefined}
        />
      )}
    </>
  );
}

function LicenseNotice({ status, theme, onDismiss }: { status: LicenseStatus; theme: string; onDismiss?: () => void }) {
  const { t } = useLanguage();
  const urgent = status.state === 'grace';
  return (
    <div
      role="status"
      data-testid="license-notice"
      className={cn(
        'fixed bottom-4 left-1/2 -translate-x-1/2 z-[90] flex items-center gap-2.5 pl-3.5 pr-2 py-2 rounded-lg border shadow-xl backdrop-blur-md text-xs font-semibold',
        urgent
          ? (theme === 'dark' ? 'bg-ds-red-950/90 border-ds-red-800/50 text-ds-red-200' : 'bg-ds-red-50/95 border-ds-red-200 text-ds-red-800')
          : (theme === 'dark' ? 'bg-ds-zinc-900/95 border-ds-amber-500/40 text-ds-zinc-100' : 'bg-ds-white/95 border-ds-amber-500/50 text-ds-zinc-800'),
      )}
    >
      <AlertTriangle className={cn('w-4 h-4 shrink-0', urgent ? 'text-ds-red-500' : 'text-ds-amber-500')} />
      <span>{status.message}</span>
      {status.days_left !== null && (
        <span className="opacity-70 font-medium whitespace-nowrap">{t('license.notice.daysLeft', { count: String(status.days_left) })}</span>
      )}
      {onDismiss && (
        <button type="button" onClick={onDismiss} aria-label={t('license.notice.dismiss')} className="h-6 w-6 rounded-md flex items-center justify-center hover:bg-ds-zinc-500/15">
          <X className="w-3.5 h-3.5" />
        </button>
      )}
    </div>
  );
}

function LicenseLockScreen({
  status,
  isAdmin,
  theme,
  onLogout,
  onInstalled,
}: {
  status: LicenseStatus;
  isAdmin: boolean;
  theme: string;
  onLogout: () => void;
  onInstalled: () => void;
}) {
  const { t, language } = useLanguage();
  const isDark = theme === 'dark';
  return (
    <div
      data-testid="license-lock-screen"
      className={cn('h-screen w-screen flex items-center justify-center p-6 codena-canvas', isDark ? 'bg-ds-zinc-950 text-ds-zinc-100' : 'bg-ds-zinc-50 text-ds-zinc-900')}
    >
      <div className={cn('w-full max-w-md rounded-xl border p-7 space-y-5 shadow-xl', isDark ? 'bg-ds-zinc-900/60 border-ds-zinc-800' : 'bg-ds-white border-ds-zinc-200')}>
        <CodenaLogo className="h-7" />
        <div className="flex items-start gap-3">
          <Lock className="w-5 h-5 shrink-0 mt-0.5 text-ds-red-500" />
          <div className="space-y-1.5">
            <h1 className="text-sm font-extrabold">{t('license.lock.title')}</h1>
            <p className="text-xs leading-relaxed text-ds-zinc-500">{status.message}</p>
          </div>
        </div>
        {(status.customer || status.valid_until) && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[0.6875rem]">
            {status.customer && (<><dt className="text-ds-zinc-500">{t('license.field.customer')}</dt><dd className="font-semibold">{status.customer}</dd></>)}
            {status.valid_until && (<><dt className="text-ds-zinc-500">{t('license.field.validUntil')}</dt><dd className="font-semibold">{formatLicenseDate(status.valid_until, language)}</dd></>)}
          </dl>
        )}
        {isAdmin ? (
          <div className="space-y-2">
            <p className="text-[0.6875rem] leading-relaxed text-ds-zinc-500">{t('license.lock.adminHint')}</p>
            <LicenseUpload onInstalled={onInstalled} />
          </div>
        ) : (
          <p className="text-[0.6875rem] leading-relaxed text-ds-zinc-500">{t('license.lock.userHint')}</p>
        )}
        <button type="button" onClick={onLogout} className="text-[0.6875rem] font-semibold text-ds-zinc-500 hover:text-ds-zinc-300 flex items-center gap-1.5">
          <LogOut className="w-3.5 h-3.5" />
          {t('license.lock.logout')}
        </button>
      </div>
    </div>
  );
}
