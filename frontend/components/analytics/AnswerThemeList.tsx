"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowDownRight, ArrowRight, ArrowUpRight, FolderPlus, Tag, X } from 'lucide-react';
import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import { percent, type AnalyticsQuery, type AnswerTheme, type AnswerThemePage } from '@/lib/answerAnalytics';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

/** Entwicklung der letzten Tage gegen die Tage davor; erst ab ein paar Fragen, sonst ist jede Bewegung Zufall. */
function Trend({ theme, days }: { theme: AnswerTheme; days: number }) {
  const { t } = useLanguage();
  const { recent, previous } = theme;
  if (recent + previous < 4) return null;
  const rising = recent > previous * 1.25;
  const falling = recent < previous * 0.8;
  const Icon = rising ? ArrowUpRight : falling ? ArrowDownRight : ArrowRight;
  const label = t('answerAnalytics.themeTrend', { recent, previous, days });
  return (
    <span title={label} aria-label={label} className={cn('inline-flex items-center gap-0.5 text-[0.625rem]',
      rising ? 'text-ds-indigo-500' : 'text-ds-zinc-500')}>
      <Icon className="h-3 w-3" />{recent}
    </span>
  );
}

function ThemeRow({ theme, max, days, isDark, onTopic, showToast }: {
  theme: AnswerTheme; max: number; days: number; isDark: boolean;
  onTopic: (theme: AnswerTheme, topic: AnswerTheme['topic'], suggestion: string | null) => void; showToast: ShowToast;
}) {
  const { t } = useLanguage();
  const [busy, setBusy] = useState(false);
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try { await action(); } catch (err) { showToast(t('answerAnalytics.themeTopicFailed'), 'error', err); } finally { setBusy(false); }
  };
  const createTopic = () => run(async () => {
    const created = await api.createTopic(theme.project_id, theme.suggested_topic || theme.label || '');
    const linked = await api.setAnswerThemeTopic(theme.id, created.data.id);
    onTopic(theme, linked.data.topic, linked.data.suggested_topic);
    showToast(t('answerAnalytics.themeTopicCreated', { name: created.data.name }), 'success');
  });
  const unlink = () => run(async () => {
    const linked = await api.setAnswerThemeTopic(theme.id, null);
    onTopic(theme, linked.data.topic, linked.data.suggested_topic);
  });
  const width = max ? Math.max(3, (theme.questions / max) * 100) : 0;
  return (
    <li className={cn('rounded-lg border p-3', isDark ? 'border-ds-zinc-800 bg-ds-zinc-950/40' : 'border-ds-zinc-200 bg-ds-white')}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className={cn('min-w-0 flex-1 text-sm font-medium break-words', !theme.label && 'italic text-ds-zinc-500')}>
          {theme.label || t('answerAnalytics.themeUnnamed')}
        </p>
        <span className="flex items-center gap-3 text-xs tabular-nums">
          <Trend theme={theme} days={days} />
          <span title={t('answerAnalytics.colQuestions')}>{theme.questions}</span>
        </span>
      </div>
      <div className="mt-1.5 h-1.5 w-full rounded-full bg-ds-zinc-500/10" aria-hidden="true">
        <div className="h-1.5 rounded-full bg-ds-indigo-500" style={{ width: `${width}%` }} />
      </div>
      <p className="mt-1.5 text-[0.625rem] text-ds-zinc-500">
        {t('answerAnalytics.themeMeta', {
          askers: theme.askers, selfServed: percent(theme.self_served_rate), cited: percent(theme.cited_rate),
        })}
        {theme.project_name ? ` · ${theme.project_name}` : ''}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-[0.625rem]">
        {theme.topic ? (
          <span className="inline-flex items-center gap-1 rounded bg-ds-indigo-500/10 px-1.5 py-0.5 text-ds-indigo-500">
            <Tag className="h-3 w-3" />{theme.topic.name}
            <button type="button" disabled={busy} onClick={() => void unlink()} title={t('answerAnalytics.themeTopicUnlink')}
              aria-label={t('answerAnalytics.themeTopicUnlink')} className="hover:text-ds-red-500 disabled:opacity-50"><X className="h-3 w-3" /></button>
          </span>
        ) : (theme.suggested_topic || theme.label) && (
          <button type="button" disabled={busy} onClick={() => void createTopic()}
            className="inline-flex items-center gap-1 rounded border border-dashed border-ds-indigo-500/50 px-1.5 py-0.5 text-ds-indigo-500 hover:bg-ds-indigo-500/10 disabled:opacity-50">
            <FolderPlus className="h-3 w-3" />{t('answerAnalytics.themeTopicCreate', { name: theme.suggested_topic || theme.label || '' })}
          </button>
        )}
      </div>
      {theme.examples.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-[0.625rem] font-semibold text-ds-zinc-500">{t('answerAnalytics.gapExamples', { count: theme.examples.length })}</summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs">
            {theme.examples.map(example => <li key={example} className="break-words">{example}</li>)}
          </ul>
        </details>
      )}
    </li>
  );
}

/** Themen der Fragen (O-415): wonach gefragt wird, je Thema mit Menge, Entwicklung und Erfolg. */
export function AnswerThemeList({ query, isDark, showToast }: { query: AnalyticsQuery; isDark: boolean; showToast: ShowToast }) {
  const { t } = useLanguage();
  const [data, setData] = useState<AnswerThemePage | null>(null);
  const [error, setError] = useState(false);
  const generation = useRef(0);
  const { days, project_id: projectId, channel } = query;
  const load = useCallback(async () => {
    const request = ++generation.current;
    setError(false);
    try {
      const response = await api.getAnswerThemes({ days, project_id: projectId, channel });
      if (generation.current === request) setData(response.data);
    } catch {
      if (generation.current === request) setError(true);
    }
  }, [channel, days, projectId]);
  useEffect(() => {
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);
  const updateTopic = (theme: AnswerTheme, topic: AnswerTheme['topic'], suggestion: string | null) =>
    setData(previous => previous && ({
      ...previous,
      items: previous.items.map(item => item.id === theme.id ? { ...item, topic, suggested_topic: suggestion } : item),
    }));
  if (error) return <p className="text-xs text-ds-red-500">{t('answerAnalytics.loadFailed')}</p>;
  if (!data) return <p className="py-6 text-center text-xs text-ds-zinc-500">{t('answerAnalytics.loading')}</p>;
  const max = Math.max(0, ...data.items.map(item => item.questions));
  return (
    <div className="space-y-3">
      <p className="max-w-3xl text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.themesIntro', { min: data.min_group_size })}</p>
      {data.items.length === 0 ? (
        <p className="rounded-lg border border-dashed p-4 text-xs text-ds-zinc-500">{t('answerAnalytics.themesEmpty')}</p>
      ) : (
        <ul className="space-y-2">
          {data.items.map(theme => (
            <ThemeRow key={theme.id} theme={theme} max={max} days={data.trend_days} isDark={isDark} onTopic={updateTopic} showToast={showToast} />
          ))}
        </ul>
      )}
      {(data.hidden_questions > 0 || data.pending_questions > 0) && (
        <p className="text-[0.625rem] text-ds-zinc-500">
          {t('answerAnalytics.themesRest', { hidden: data.hidden_questions, pending: data.pending_questions })}
        </p>
      )}
    </div>
  );
}
