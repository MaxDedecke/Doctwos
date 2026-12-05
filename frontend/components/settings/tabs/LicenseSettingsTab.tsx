"use client";

import { Loader2 } from 'lucide-react';
import React, { useEffect, useState } from 'react';

import { api } from '@/app/services/api';
import { LicenseUpload } from '@/components/license/LicenseUpload';
import { useSettings } from '@/components/settings/SettingsContext';
import { cardClass, helpTextClass, sectionTitleClass, settingsRoot, strongTextClass } from '@/components/settings/settingsStyles';
import { apiErrorDetail } from '@/lib/apiError';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { formatLicenseDate, type LicenseDetails } from '@/lib/license';
import { cn } from '@/lib/utils';

const STATE_TONE: Record<string, string> = {
  valid: 'text-ds-emerald-500',
  unlicensed: 'text-ds-zinc-500',
  expiring: 'text-ds-amber-500',
  grace: 'text-ds-red-500',
};

/** Tab „Lizenz“ (nur Admins): Stand der eingespielten Lizenz und Einspielen einer neuen Datei. */
export function LicenseSettingsTab() {
  const { theme } = useSettings();
  const { t, language } = useLanguage();
  const [details, setDetails] = useState<LicenseDetails | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getLicense().then((res) => setDetails(res.data)).catch((err) => setError(apiErrorDetail(err) ?? t('license.loadFailed')));
  }, [t]);

  if (error) return <p className={cn(helpTextClass, 'text-ds-red-500')}>{error}</p>;
  if (!details) return <Loader2 className="w-4 h-4 animate-spin text-ds-zinc-500" />;

  const rows: Array<[string, string]> = [
    [t('license.field.customer'), details.customer ?? '–'],
    [t('license.field.kind'), details.kind ? t(`license.kind.${details.kind}`) : '–'],
    [t('license.field.validFrom'), formatLicenseDate(details.valid_from, language)],
    [t('license.field.validUntil'), details.valid_until ? formatLicenseDate(details.valid_until, language) : (details.kind ? t('license.unlimited') : '–')],
    [t('license.field.graceDays'), details.grace_days !== null ? String(details.grace_days) : '–'],
    [t('license.field.installedAt'), formatLicenseDate(details.installed_at, language)],
    [t('license.field.licenseId'), details.license_id ?? '–'],
  ];

  return (
    <div className={settingsRoot}>
      <div className={cn(cardClass(theme), 'p-4 space-y-3')}>
        <div className="flex items-center justify-between gap-3">
          <span className={sectionTitleClass(theme)}>{t('license.status')}</span>
          <span data-testid="license-state" className={cn('text-xs font-bold', STATE_TONE[details.state] ?? 'text-ds-red-500')}>
            {t(`license.state.${details.state}`)}
          </span>
        </div>
        {details.message && <p className={helpTextClass}>{details.message}</p>}
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-xs">
          {rows.map(([label, value]) => (
            <React.Fragment key={label}>
              <dt className="text-ds-zinc-500">{label}</dt>
              <dd className={cn(strongTextClass(theme), 'break-all')}>{value}</dd>
            </React.Fragment>
          ))}
        </dl>
      </div>
      <div className="space-y-2">
        <span className={sectionTitleClass(theme)}>{t('license.upload.title')}</span>
        <p className={helpTextClass}>{t('license.upload.help')}</p>
        <LicenseUpload onInstalled={setDetails} />
      </div>
    </div>
  );
}
