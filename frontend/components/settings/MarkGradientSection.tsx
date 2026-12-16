"use client";

import React from 'react';
import { RotateCcw } from 'lucide-react';
import { CodenaMark } from '@/components/Logo';
import { cardClass, helpTextClass, inputClass, secondaryButtonClass, sectionTitleClass } from '@/components/settings/settingsStyles';
import { CODENA_MARK, deriveMarkTokens, PREVIEW_SURFACES } from '@/lib/brandingTheme';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

const HEX = /^#[0-9a-f]{6}$/i;
const DEFAULT_START = CODENA_MARK.start;
const DEFAULT_END = CODENA_MARK.end;
const DEFAULT_TOKENS = CODENA_MARK.tokens;

/** Verlauf des Codena-Zeichens im Menü (Kundenbranding): zwei Farben oder der Markenverlauf. */
export function MarkGradientSection({ theme, start, end, onChange }: {
  theme: string; start: string; end: string; onChange: (start: string, end: string) => void;
}) {
  const { t } = useLanguage();
  const custom = HEX.test(start) && HEX.test(end);
  const tokens = custom ? deriveMarkTokens(start, end) : null;
  const field = (value: string, fallback: string, update: (value: string) => void, labelKey: string) => (
    <label className="flex items-center gap-2">
      <input type="color" aria-label={t(labelKey)} value={HEX.test(value) ? value : fallback}
        onChange={(e) => update(e.target.value)}
        className="h-9 w-12 rounded-lg border border-ds-zinc-500/30 bg-transparent cursor-pointer" />
      <input className={cn(inputClass(theme), 'w-28 font-mono')} placeholder={fallback} maxLength={7} value={value}
        aria-label={t(labelKey)} onChange={(e) => update(e.target.value)} />
    </label>
  );
  return (
    <section className={cn(cardClass(theme), 'p-4 space-y-4')}>
      <h4 className={sectionTitleClass(theme)}>{t('settings.corporateTab.mark.title')}</h4>
      <div className="flex flex-wrap items-center gap-3">
        {field(start, DEFAULT_START, (value) => onChange(value, end || DEFAULT_END), 'settings.corporateTab.mark.start')}
        {field(end, DEFAULT_END, (value) => onChange(start || DEFAULT_START, value), 'settings.corporateTab.mark.end')}
        {(start || end) && (
          <button type="button" onClick={() => onChange('', '')} className={cn(secondaryButtonClass(theme), 'border')}>
            <RotateCcw className="w-3 h-3" />
            {t('settings.corporateTab.mark.reset')}
          </button>
        )}
      </div>
      <div className="grid grid-cols-2 gap-2">
        {(['light', 'dark'] as const).map((key) => (
          <div key={key} className="flex items-center gap-3 rounded-lg border border-ds-zinc-500/20 p-3"
            style={{ background: PREVIEW_SURFACES[key].bg, color: PREVIEW_SURFACES[key].text, ...((tokens ?? DEFAULT_TOKENS)[key] as React.CSSProperties) }}
            data-testid={`mark-preview-${key}`}>
            <CodenaMark gradient className="!h-8 !w-8" />
            <span className="codena-kicker opacity-70">{t(`settings.corporateTab.preview.${key}`)}</span>
          </div>
        ))}
      </div>
      <p className={helpTextClass}>{t('settings.corporateTab.mark.help')}</p>
    </section>
  );
}
