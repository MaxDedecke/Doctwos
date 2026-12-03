"use client";

import { api } from '@/app/services/api';
import type { EvalRating, EvalResult, EvalRun } from '@/lib/evalTypes';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { ArrowLeft, Check, X } from 'lucide-react';
import { useState } from 'react';

const RATINGS: EvalRating[] = ['correct', 'partial', 'wrong'];
const RATING_STYLE: Record<EvalRating, string> = {
  correct: 'border-ds-emerald-500 text-ds-emerald-400',
  partial: 'border-ds-amber-500 text-ds-amber-400',
  wrong: 'border-ds-red-500 text-ds-red-400',
};

interface Props { dark: boolean; run: EvalRun; onBack: () => void; onRated: (result: EvalResult) => void }

/** Antworten eines Prüflaufs mit maschinellen Prüfpunkten und fachlicher Bewertung (M10). */
export function EvalRunDetail({ dark, run, onBack, onRated }: Props) {
  const { t } = useLanguage();
  const [notes, setNotes] = useState<Record<number, string>>({});

  const rate = async (result: EvalResult, rating: EvalRating | null) => {
    const { data } = await api.rateEvalResult(run.id, result.question_id, rating, notes[result.question_id] ?? result.rating_note ?? undefined);
    onRated(data);
  };

  return (
    <div className="space-y-2 text-xs">
      <button type="button" onClick={onBack} className="flex items-center gap-1 text-ds-indigo-400"><ArrowLeft className="h-3.5 w-3.5" />{t('evalWorkbench.backToRuns')}</button>
      <p className="font-semibold">{run.profile_name} · <span className="font-mono font-normal">{run.model}</span></p>
      {(run.results ?? []).map(result => (
        <details key={result.question_id} className={cn('rounded-md border px-2.5 py-1.5', dark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
          <summary className="flex cursor-pointer items-center gap-2">
            {result.error ? <X className="h-3.5 w-3.5 text-ds-red-500" aria-label={t('evalWorkbench.error')} />
              : result.passed ? <Check className="h-3.5 w-3.5 text-ds-emerald-500" aria-label={t('evalWorkbench.passed')} />
              : <X className="h-3.5 w-3.5 text-ds-amber-500" aria-label={t('evalWorkbench.failed')} />}
            <span className="min-w-0 flex-1 truncate font-medium">{result.label}</span>
            {result.rating && <span className={cn('rounded border px-1', RATING_STYLE[result.rating])}>{t(`evalWorkbench.rating.${result.rating}`)}</span>}
            <span className="tabular-nums text-ds-zinc-500">{result.seconds} s</span>
          </summary>
          <div className="mt-2 space-y-2">
            <p className="text-ds-zinc-500">{result.question}</p>
            {result.error ? <p className="text-ds-red-500">{result.error}</p>
              : <pre className={cn('max-h-64 overflow-auto whitespace-pre-wrap rounded p-2 font-sans', dark ? 'bg-ds-zinc-950' : 'bg-ds-zinc-50')}>{result.answer}</pre>}
            <ul className="space-y-0.5">
              {result.items.map(item => (
                <li key={item.label} className="flex items-center gap-1.5">
                  {item.ok ? <Check className="h-3 w-3 text-ds-emerald-500" aria-hidden /> : <X className="h-3 w-3 text-ds-red-500" aria-hidden />}
                  <span className={item.ok ? '' : 'text-ds-red-400'}>{item.label}</span>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-ds-zinc-500">{t('evalWorkbench.expertRating')}</span>
              {RATINGS.map(rating => (
                <button key={rating} type="button" aria-pressed={result.rating === rating} onClick={() => void rate(result, result.rating === rating ? null : rating)}
                  className={cn('rounded-full border px-2 py-0.5', result.rating === rating ? RATING_STYLE[rating] : 'border-ds-zinc-600/50 text-ds-zinc-500')}>
                  {t(`evalWorkbench.rating.${rating}`)}
                </button>
              ))}
              <input aria-label={t('evalWorkbench.ratingNote')} placeholder={t('evalWorkbench.ratingNote')} maxLength={4000}
                value={notes[result.question_id] ?? result.rating_note ?? ''} onChange={event => setNotes({ ...notes, [result.question_id]: event.target.value })}
                onBlur={() => { if (result.rating && notes[result.question_id] !== undefined) void rate(result, result.rating); }}
                className={cn('min-w-0 flex-1 rounded border px-2 py-0.5 outline-none', dark ? 'border-ds-zinc-700 bg-ds-zinc-800' : 'border-ds-zinc-300')} />
              {result.rated_by && <span className="text-ds-zinc-500">{result.rated_by}</span>}
            </div>
          </div>
        </details>
      ))}
    </div>
  );
}
