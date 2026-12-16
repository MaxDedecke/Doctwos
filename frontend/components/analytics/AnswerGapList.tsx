"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import { ClipboardCheck, Copy, Loader2 } from 'lucide-react';
import { api } from '@/app/services/api';
import { ListPager } from '@/components/settings/ListPager';
import type { ShowToast } from '@/components/Toast';
import { sortedKinds, type AnswerGapItem, type AnswerGapPage, type GapStatus } from '@/lib/answerAnalytics';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { GapCheckList, GapInsightLink, type AskGapQuestion } from './GapCheckSection';
import { cn } from '@/lib/utils';

const PAGE_SIZE = 10;
const FILTERS: Record<string, GapStatus[]> = {
  active: ['open', 'in_progress', 'checking'],
  done: ['done'],
  dismissed: ['dismissed'],
};

type ManualStatus = 'open' | 'in_progress' | 'dismissed';

function GapCard({ gap, isDark, onChange, onAsk, onReload, showToast }: {
  gap: AnswerGapItem; isDark: boolean; onChange: (gap: AnswerGapItem) => void; onAsk?: AskGapQuestion; onReload: () => void; showToast: ShowToast;
}) {
  const { t } = useLanguage();
  const [note, setNote] = useState(gap.note || '');
  const [saving, setSaving] = useState(false);
  const save = async (data: { status?: ManualStatus; note?: string | null; insight_id?: number | null } | 'check') => {
    setSaving(true);
    try {
      const response = data === 'check' ? await api.startAnswerGapCheck(gap.id) : await api.updateAnswerGap(gap.id, data);
      onChange(response.data);
    } catch (err) {
      showToast(t('answerAnalytics.gapSaveFailed'), 'error', err);
    } finally {
      setSaving(false);
    }
  };
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      showToast(t('answerAnalytics.copied'), 'success');
    } catch { /* Zwischenablage ohne Berechtigung: still */ }
  };
  // Erledigt wird eine Lücke nur über die Nachprüfung; sie startet, sobald jemand eine Quelle ergänzt hat.
  const actions: Array<[ManualStatus, string]> = gap.status === 'open'
    ? [['in_progress', 'gapStart'], ['dismissed', 'gapDismiss']]
    : gap.status === 'in_progress'
      ? [['dismissed', 'gapDismiss'], ['open', 'gapReopen']]
      : gap.status === 'checking'
        ? [['in_progress', 'gapCheckCancel'], ['dismissed', 'gapDismiss']]
        : [['open', 'gapReopen']];
  const canCheck = (gap.status === 'open' || gap.status === 'in_progress') && gap.examples.length > 0;
  return (
    <article className={cn('rounded-lg border p-3', isDark ? 'border-ds-zinc-800 bg-ds-zinc-950/40' : 'border-ds-zinc-200 bg-ds-white')}>
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium break-words">{gap.title || t('answerAnalytics.gapUntitled')}</p>
          <p className="mt-0.5 text-[0.625rem] text-ds-zinc-500">
            {t('answerAnalytics.gapMeta', { questions: gap.questions, askers: gap.askers })}
            {gap.project_name ? ` · ${gap.project_name}` : ''}
            {gap.last_seen_at ? ` · ${t('answerAnalytics.gapLastSeen', { date: new Date(gap.last_seen_at).toLocaleDateString() })}` : ''}
          </p>
        </div>
        <span className={cn('rounded-full px-2 py-0.5 text-[0.625rem] font-semibold',
          gap.status === 'open' ? 'bg-ds-amber-500/15 text-ds-amber-600' : gap.status === 'in_progress' || gap.status === 'checking' ? 'bg-ds-indigo-500/15 text-ds-indigo-500' : 'bg-ds-zinc-500/15 text-ds-zinc-500')}>
          {t(`answerAnalytics.status.${gap.status}`)}
        </span>
      </header>
      <div className="mt-2 flex flex-wrap gap-1">
        {sortedKinds(gap.kinds).map(([kind, count]) => (
          <span key={kind} className={cn('rounded border px-1.5 py-0.5 text-[0.625rem]', isDark ? 'border-ds-zinc-700' : 'border-ds-zinc-300')}>
            {t(`answerAnalytics.kind.${kind}`)} · {count}
          </span>
        ))}
        {gap.topics.slice(0, 3).map(topic => (
          <span key={topic.id} className="rounded bg-ds-indigo-500/10 px-1.5 py-0.5 text-[0.625rem] text-ds-indigo-500">{topic.name}</span>
        ))}
      </div>
      {gap.examples.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-[0.625rem] font-semibold text-ds-zinc-500">{t('answerAnalytics.gapExamples', { count: gap.examples.length })}</summary>
          <ul className="mt-1 space-y-1">
            {gap.examples.map(example => (
              <li key={example} className="flex items-start gap-1.5 text-xs">
                <button type="button" onClick={() => void copy(example)} title={t('answerAnalytics.copyQuestion')} aria-label={t('answerAnalytics.copyQuestion')}
                  className="mt-0.5 shrink-0 text-ds-zinc-500 hover:text-ds-indigo-500"><Copy className="h-3 w-3" /></button>
                <span className="break-words">{example}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      <GapCheckList gap={gap} onAsk={onAsk} onReload={onReload} showToast={showToast} />
      <GapInsightLink gap={gap} isDark={isDark} disabled={saving} onSave={insightId => void save({ insight_id: insightId })} />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input value={note} onChange={event => setNote(event.target.value)} maxLength={2000}
          onBlur={() => { if ((gap.note || '') !== note.trim()) void save({ note }); }}
          placeholder={t('answerAnalytics.gapNote')} aria-label={t('answerAnalytics.gapNote')}
          className={cn('h-7 min-w-0 flex-1 rounded border px-2 text-xs', isDark ? 'border-ds-zinc-700 bg-ds-zinc-900' : 'border-ds-zinc-300 bg-ds-white')} />
        {canCheck && (
          <button type="button" disabled={saving} onClick={() => void save('check')} title={t('answerAnalytics.gapCheckStart')}
            className="inline-flex h-7 items-center gap-1 rounded bg-ds-indigo-500 px-2 text-[0.625rem] font-medium text-ds-white hover:bg-ds-indigo-600 disabled:opacity-50">
            <ClipboardCheck className="h-3 w-3" />{t('answerAnalytics.gapCheck')}
          </button>
        )}
        {actions.map(([status, label]) => (
          <button key={status} type="button" disabled={saving} onClick={() => void save({ status })}
            className={cn('h-7 rounded border px-2 text-[0.625rem] font-medium disabled:opacity-50', isDark ? 'border-ds-zinc-700 hover:bg-ds-zinc-800' : 'border-ds-zinc-300 hover:bg-ds-zinc-100')}>
            {t(`answerAnalytics.${label}`)}
          </button>
        ))}
        {saving && <Loader2 className="h-3 w-3 animate-spin" />}
      </div>
    </article>
  );
}

export function AnswerGapList({ projectId, isDark, theme, showToast, onAsk }: {
  projectId?: number; isDark: boolean; theme: string; showToast: ShowToast; onAsk?: AskGapQuestion;
}) {
  const { t } = useLanguage();
  const [filter, setFilter] = useState<keyof typeof FILTERS>('active');
  const [page, setPage] = useState(0);
  const [data, setData] = useState<AnswerGapPage | null>(null);
  const [loading, setLoading] = useState(false);
  const generation = useRef(0);
  const load = useCallback(async () => {
    const request = ++generation.current;
    setLoading(true);
    try {
      const response = await api.getAnswerGaps({ status: FILTERS[filter], project_id: projectId, limit: PAGE_SIZE, offset: page * PAGE_SIZE });
      if (generation.current === request) setData(response.data);
    } catch (err) {
      if (generation.current === request) showToast(t('answerAnalytics.loadFailed'), 'error', err);
    } finally {
      if (generation.current === request) setLoading(false);
    }
  }, [filter, page, projectId, showToast, t]);
  useEffect(() => {
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);
  const replace = (next: AnswerGapItem) => {
    const stillListed = FILTERS[filter].includes(next.status);
    setData(previous => previous && ({
      ...previous,
      total: stillListed ? previous.total : previous.total - 1,
      items: stillListed ? previous.items.map(item => item.id === next.id ? next : item) : previous.items.filter(item => item.id !== next.id),
    }));
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-3xl text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.gapsIntro', { min: data?.min_group_size ?? 5 })}</p>
        <div role="group" aria-label={t('answerAnalytics.gapFilter')} className="flex gap-1">
          {Object.keys(FILTERS).map(key => (
            <button key={key} type="button" aria-pressed={filter === key} onClick={() => { setFilter(key as keyof typeof FILTERS); setPage(0); }}
              className={cn('h-7 rounded px-2 text-[0.625rem] font-medium', filter === key ? 'bg-ds-indigo-500 text-ds-white' : isDark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800' : 'text-ds-zinc-600 hover:bg-ds-zinc-100')}>
              {t(`answerAnalytics.gapFilters.${key}`)}
            </button>
          ))}
        </div>
      </div>
      {loading && !data ? (
        <p className="py-6 text-center text-xs text-ds-zinc-500">{t('answerAnalytics.loading')}</p>
      ) : !data || data.items.length === 0 ? (
        <p className="rounded-lg border border-dashed p-4 text-xs text-ds-zinc-500">{t('answerAnalytics.gapsEmpty')}</p>
      ) : (
        data.items.map(gap => <GapCard key={gap.id} gap={gap} isDark={isDark} onChange={replace} onAsk={onAsk} onReload={() => void load()} showToast={showToast} />)
      )}
      {data && <ListPager page={page} pageSize={PAGE_SIZE} shown={data.items.length} total={data.total} loading={loading} theme={theme} onPageChange={setPage} />}
    </div>
  );
}
