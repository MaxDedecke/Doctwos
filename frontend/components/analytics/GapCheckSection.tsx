"use client";

import { useEffect, useState } from 'react';
import { CheckCircle2, Circle, Link2, MessageSquare, RefreshCw, Unlink, XCircle } from 'lucide-react';
import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import type { AnswerGapItem } from '@/lib/answerAnalytics';
import type { InsightSummary } from '@/lib/insights';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

export type AskGapQuestion = (projectId: number | null, question: string, gapId: number) => Promise<boolean>;

const STATE_ICON = {
  pending: <Circle className="h-3 w-3 text-ds-zinc-500" />,
  passed: <CheckCircle2 className="h-3 w-3 text-ds-emerald-500" />,
  failed: <XCircle className="h-3 w-3 text-ds-red-500" />,
};

/** Prüffragen einer laufenden Nachprüfung mit Stand je Frage; „Im Chat fragen“ stellt sie im Projekt der Lücke. */
export function GapCheckList({ gap, onAsk, onReload, showToast }: {
  gap: AnswerGapItem; onAsk?: AskGapQuestion; onReload: () => void; showToast: ShowToast;
}) {
  const { t } = useLanguage();
  if (!gap.check) return null;
  const ask = async (question: string) => {
    if (!onAsk || !(await onAsk(gap.project_id, question, gap.id))) showToast(t('answerAnalytics.askInChatFailed'), 'error');
  };
  return (
    <section className="mt-2 rounded border border-ds-indigo-500/30 p-2" aria-label={t('answerAnalytics.gapCheckTitle')}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-[0.625rem] font-semibold text-ds-indigo-500">{t(gap.status === 'checking' ? 'answerAnalytics.gapCheckTitle' : 'answerAnalytics.gapCheckLast')}</p>
        <button type="button" onClick={onReload} title={t('answerAnalytics.gapCheckRefresh')} aria-label={t('answerAnalytics.gapCheckRefresh')}
          className="text-ds-zinc-500 hover:text-ds-indigo-500"><RefreshCw className="h-3 w-3" /></button>
      </div>
      <ul className="mt-1 space-y-1">
        {gap.check.questions.map(item => (
          <li key={item.question} className="flex items-start gap-1.5 text-xs">
            <span className="mt-0.5 shrink-0" title={t(`answerAnalytics.checkState.${item.state}`)} aria-label={t(`answerAnalytics.checkState.${item.state}`)}>
              {STATE_ICON[item.state]}
            </span>
            <span className="min-w-0 flex-1 break-words">{item.question}</span>
            {item.state !== 'passed' && gap.status === 'checking' && (
              <button type="button" onClick={() => void ask(item.question)}
                className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[0.625rem] font-medium text-ds-indigo-500 hover:bg-ds-indigo-500/10">
                <MessageSquare className="h-3 w-3" />{t('answerAnalytics.askInChat')}
              </button>
            )}
          </li>
        ))}
      </ul>
      {gap.status === 'checking' && <p className="mt-1 text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.gapCheckHint')}</p>}
    </section>
  );
}

/** Verknüpfte Erkenntnis anzeigen, suchen und lösen (nur im Projekt der Lücke). */
export function GapInsightLink({ gap, isDark, disabled, onSave }: {
  gap: AnswerGapItem; isDark: boolean; disabled: boolean; onSave: (insightId: number | null) => void;
}) {
  const { t } = useLanguage();
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<InsightSummary[] | null>(null);
  const projectId = gap.project_id;
  useEffect(() => {
    if (!searching || projectId == null) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api.getInsightWorklist(projectId, { q: query.trim() || undefined, limit: 6 })
        .then(response => { if (current) setResults(response.data.items); })
        .catch(() => { if (current) setResults([]); });
    }, 250);
    return () => { current = false; window.clearTimeout(timer); };
  }, [projectId, query, searching]);
  if (projectId == null) return null;
  if (gap.insight) {
    return (
      <p className="mt-2 flex items-center gap-1.5 text-xs">
        <Link2 className="h-3 w-3 shrink-0 text-ds-indigo-500" />
        <span className="text-ds-zinc-500">{t('answerAnalytics.insightLinked')}:</span>
        <span className="min-w-0 truncate font-medium" title={gap.insight.title}>{gap.insight.title}</span>
        <button type="button" disabled={disabled} onClick={() => onSave(null)} title={t('answerAnalytics.insightUnlink')} aria-label={t('answerAnalytics.insightUnlink')}
          className="shrink-0 text-ds-zinc-500 hover:text-ds-red-500 disabled:opacity-50"><Unlink className="h-3 w-3" /></button>
      </p>
    );
  }
  if (!searching) {
    return (
      <button type="button" onClick={() => setSearching(true)}
        className="mt-2 inline-flex items-center gap-1 text-[0.625rem] font-medium text-ds-indigo-500 hover:underline">
        <Link2 className="h-3 w-3" />{t('answerAnalytics.insightLink')}
      </button>
    );
  }
  return (
    <div className="mt-2">
      <input autoFocus value={query} onChange={event => setQuery(event.target.value)} placeholder={t('answerAnalytics.insightSearch')}
        aria-label={t('answerAnalytics.insightSearch')}
        onKeyDown={event => { if (event.key === 'Escape') setSearching(false); }}
        className={cn('h-7 w-full rounded border px-2 text-xs', isDark ? 'border-ds-zinc-700 bg-ds-zinc-900' : 'border-ds-zinc-300 bg-ds-white')} />
      {results && (
        <ul className="mt-1 space-y-0.5">
          {results.length === 0 && <li className="text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.insightNone')}</li>}
          {results.map(insight => (
            <li key={insight.id}>
              <button type="button" disabled={disabled} onClick={() => { setSearching(false); onSave(insight.id); }}
                className={cn('w-full truncate rounded px-1.5 py-0.5 text-left text-xs disabled:opacity-50', isDark ? 'hover:bg-ds-zinc-800' : 'hover:bg-ds-zinc-100')}>
                {insight.title} <span className="text-[0.625rem] text-ds-zinc-500">· {t(`insightReview.status.${insight.status}`)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
