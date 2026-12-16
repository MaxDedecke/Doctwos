"use client";

import { useEffect, useState } from 'react';
import { BarChart3 } from 'lucide-react';
import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import type { AnswerAnalyticsSettings } from '@/lib/answerAnalytics';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

type Editable = Omit<AnswerAnalyticsSettings, 'updated_at'>;
const LIMITS: Record<'retention_days' | 'min_group_size' | 'minutes_per_answer', [number, number]> = {
  retention_days: [7, 730],
  min_group_size: [5, 50],
  minutes_per_answer: [0, 240],
};

/** Opt-in und Grenzen der Auswertung (E-30); nur für Admins im Tab „Evaluation“. */
export function AnalyticsSettingsSection({ isDark, showToast }: { isDark: boolean; showToast: ShowToast }) {
  const { t } = useLanguage();
  const [settings, setSettings] = useState<Editable | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    api.getAnalyticsSettings()
      .then(response => { if (active) setSettings(response.data); })
      .catch(err => console.error('Failed to load analytics settings', err));
    return () => { active = false; };
  }, []);

  const save = async (next: Editable) => {
    setSaving(true);
    try {
      const response = await api.updateAnalyticsSettings(next);
      setSettings(response.data);
      showToast(t('answerAnalytics.settingsSaved'), 'success');
    } catch (err) {
      showToast(t('answerAnalytics.settingsSaveFailed'), 'error', err);
    } finally {
      setSaving(false);
    }
  };
  const deleteAll = async () => {
    if (!window.confirm(t('answerAnalytics.deleteConfirm'))) return;
    try {
      const response = await api.deleteAnalyticsSignals();
      showToast(t('answerAnalytics.deleted', { count: response.data.deleted }), 'success');
    } catch (err) {
      showToast(t('answerAnalytics.deleteFailed'), 'error', err);
    }
  };

  if (!settings) return null;
  const border = isDark ? 'border-ds-zinc-800' : 'border-ds-zinc-200';
  const surface = isDark ? 'bg-ds-zinc-950/30' : 'bg-ds-zinc-50';
  const numberField = (field: keyof typeof LIMITS) => {
    const [min, max] = LIMITS[field];
    return (
      <label key={field} className="block text-[0.625rem] text-ds-zinc-500">
        {t(`answerAnalytics.settings.${field}`)}
        <input type="number" min={min} max={max} value={settings[field]} disabled={saving}
          onChange={event => setSettings({ ...settings, [field]: Math.max(min, Math.min(max, Number(event.target.value) || min)) })}
          onBlur={() => void save(settings)}
          className={cn('ml-2 h-7 w-20 rounded border px-2 text-xs', isDark ? 'border-ds-zinc-700 bg-ds-zinc-900' : 'border-ds-zinc-300 bg-ds-white')} />
      </label>
    );
  };
  return (
    <section className={cn('space-y-3 rounded-lg border p-3 sm:p-4', border, surface)}>
      <div>
        <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-ds-zinc-500">
          <BarChart3 className="h-3.5 w-3.5" />{t('answerAnalytics.settingsTitle')}
        </h4>
        <p className="mt-0.5 max-w-3xl text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.settingsDescription')}</p>
      </div>
      <label className="flex cursor-pointer items-start gap-2 text-xs">
        <input type="checkbox" checked={settings.enabled} disabled={saving}
          onChange={event => void save({ ...settings, enabled: event.target.checked })} />
        <span>
          <span className="font-medium">{t('answerAnalytics.settingsEnable')}</span>
          <span className="block text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.settingsEnableHint')}</span>
        </span>
      </label>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        {numberField('retention_days')}
        {numberField('min_group_size')}
        {numberField('minutes_per_answer')}
      </div>
      <button type="button" onClick={() => void deleteAll()} className="text-[0.625rem] text-ds-red-500 hover:underline">
        {t('answerAnalytics.deleteAll')}
      </button>
    </section>
  );
}
