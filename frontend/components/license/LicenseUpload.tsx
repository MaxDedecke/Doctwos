"use client";

import { FileKey, Loader2 } from 'lucide-react';
import React, { useRef, useState } from 'react';

import { api } from '@/app/services/api';
import { apiErrorDetail } from '@/lib/apiError';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import type { LicenseDetails } from '@/lib/license';
import { cn } from '@/lib/utils';

const MAX_FILE_BYTES = 8 * 1024;

/** Lizenzdatei wählen und sofort einspielen; Fehlermeldung des Backends direkt darunter. */
export function LicenseUpload({ onInstalled, className }: { onInstalled: (details: LicenseDetails) => void; className?: string }) {
  const { t } = useLanguage();
  const input = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const upload = async (file: File) => {
    setError(null);
    if (file.size > MAX_FILE_BYTES) {
      setError(t('license.upload.tooLarge'));
      return;
    }
    setBusy(true);
    try {
      const res = await api.putLicense(await file.text());
      onInstalled(res.data);
    } catch (err) {
      setError(apiErrorDetail(err) ?? t('license.upload.failed'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={cn('space-y-2', className)}>
      <input
        ref={input}
        type="file"
        accept=".lic,.json,text/plain,application/json"
        className="hidden"
        data-testid="license-file-input"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void upload(file);
          e.target.value = '';
        }}
      />
      <button
        type="button"
        disabled={busy}
        onClick={() => input.current?.click()}
        className="bg-transparent border border-ds-zinc-300 dark:border-ds-zinc-700 text-ds-zinc-800 dark:text-ds-zinc-100 hover:bg-ds-zinc-500/10 rounded-lg px-3.5 h-9 text-xs font-bold flex items-center gap-1.5 transition-all disabled:opacity-60"
      >
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileKey className="w-3.5 h-3.5" />}
        {t('license.upload.button')}
      </button>
      {error && <p role="alert" className="text-[0.6875rem] font-semibold text-ds-red-500">{error}</p>}
    </div>
  );
}
