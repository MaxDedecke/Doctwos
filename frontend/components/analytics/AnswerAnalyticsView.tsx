"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Loader2, RefreshCw, ShieldCheck } from 'lucide-react';
import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import type { AnalyticsQuery, AnalyticsSummary } from '@/lib/answerAnalytics';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import type { Project, User } from '@/types/domain';
import { AnalyticsOverview } from './AnalyticsOverview';
import { AnswerGapList } from './AnswerGapList';
import { AnswerThemeList } from './AnswerThemeList';
import type { AskGapQuestion } from './GapCheckSection';

const PERIODS = [30, 90, 365];
const CHANNELS = ['web', 'teams'];

/** Auswertung der Antworten (E-30): Kennzahlen und Lücken-Arbeitsliste, zusammengefasst und ohne Personenbezug. */
export function AnswerAnalyticsView({ selectedProject, currentUser, theme, showToast, onAskGapQuestion }: {
  selectedProject: Project | null; currentUser: User | null; theme: string; showToast: ShowToast; onAskGapQuestion?: AskGapQuestion;
}) {
  const { t } = useLanguage();
  const isDark = theme === 'dark';
  const [tab, setTab] = useState<'overview' | 'themes' | 'gaps'>('overview');
  const [days, setDays] = useState(90);
  const [onlyProject, setOnlyProject] = useState(false);
  const [channel, setChannel] = useState('');
  const [data, setData] = useState<AnalyticsSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const generation = useRef(0);
  const projectId = onlyProject && selectedProject ? selectedProject.id : undefined;
  const query: AnalyticsQuery = { days, project_id: projectId, channel: channel || undefined };

  const load = useCallback(async () => {
    const request = ++generation.current;
    setLoading(true); setError(false);
    try {
      const response = await api.getAnalyticsSummary({ days, project_id: projectId, channel: channel || undefined });
      if (generation.current === request) setData(response.data);
    } catch {
      if (generation.current === request) setError(true);
    } finally {
      if (generation.current === request) setLoading(false);
    }
  }, [days, projectId, channel]);

  useEffect(() => {
    if (tab !== 'overview') return;
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load, tab]);

  if (currentUser?.can_view_analytics !== true) return null;

  const control = cn('h-7 rounded border px-2 text-xs', isDark ? 'border-ds-zinc-700 bg-ds-zinc-900 text-ds-zinc-200' : 'border-ds-zinc-300 bg-ds-white text-ds-zinc-800');
  return (
    <div className={cn('h-full overflow-y-auto p-4', isDark ? 'text-ds-zinc-200' : 'text-ds-zinc-800')}>
      <header className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">{t('answerAnalytics.title')}</h2>
          <p className="mt-0.5 flex items-center gap-1 text-[0.625rem] text-ds-zinc-500">
            <ShieldCheck className="h-3 w-3" />{t('answerAnalytics.privacy')}
          </p>
        </div>
        <div role="tablist" className="flex gap-1">
          {(['overview', 'themes', 'gaps'] as const).map(key => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
              className={cn('h-7 rounded px-3 text-xs font-medium', tab === key ? 'bg-ds-indigo-500 text-ds-white' : isDark ? 'hover:bg-ds-zinc-800' : 'hover:bg-ds-zinc-100')}>
              {t(`answerAnalytics.tabs.${key}`)}
            </button>
          ))}
        </div>
      </header>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        {tab !== 'gaps' && (
          <>
            <select value={days} onChange={event => setDays(Number(event.target.value))} aria-label={t('answerAnalytics.period')} className={control}>
              {PERIODS.map(value => <option key={value} value={value}>{t('answerAnalytics.lastDays', { days: value })}</option>)}
            </select>
            <select value={channel} onChange={event => setChannel(event.target.value)} aria-label={t('answerAnalytics.channelFilter')} className={control}>
              <option value="">{t('answerAnalytics.allChannels')}</option>
              {CHANNELS.map(value => <option key={value} value={value}>{t(`answerAnalytics.channel.${value}`)}</option>)}
            </select>
          </>
        )}
        <label className={cn('flex items-center gap-1.5 text-xs', !selectedProject && 'opacity-50')}>
          <input type="checkbox" checked={onlyProject && Boolean(selectedProject)} disabled={!selectedProject}
            onChange={event => setOnlyProject(event.target.checked)} />
          {selectedProject ? t('answerAnalytics.onlyProject', { name: selectedProject.name }) : t('answerAnalytics.noProject')}
        </label>
        {tab === 'overview' && (
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={() => void load()} disabled={loading} className={cn(control, 'flex items-center gap-1')}>
              {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}{t('answerAnalytics.refresh')}
            </button>
            <a href={api.analyticsCsvUrl(query)} download className={cn(control, 'flex items-center gap-1')}>
              <Download className="h-3 w-3" />{t('answerAnalytics.csv')}
            </a>
          </div>
        )}
      </div>

      {data && !data.enabled && (
        <p className="mb-3 rounded-lg border border-ds-amber-500/40 bg-ds-amber-500/10 p-3 text-xs">{t('answerAnalytics.disabled')}</p>
      )}
      {tab === 'themes' ? (
        <AnswerThemeList query={query} isDark={isDark} showToast={showToast} />
      ) : tab === 'overview' ? (
        error ? <p className="text-xs text-ds-red-500">{t('answerAnalytics.loadFailed')}</p>
          : data ? <AnalyticsOverview data={data} isDark={isDark} />
            : <p className="py-6 text-center text-xs text-ds-zinc-500">{t('answerAnalytics.loading')}</p>
      ) : (
        <AnswerGapList projectId={projectId} isDark={isDark} theme={theme} showToast={showToast} onAsk={onAskGapQuestion} />
      )}
    </div>
  );
}
