"use client";

import { api } from '@/app/services/api';
import type { LlmProfile } from '@/hooks/useAiSettings';
import { askEvalQuestion } from '@/lib/evalChat';
import type { EvalQuestion, EvalRun } from '@/lib/evalTypes';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { Loader2, Play, Square, Trash2 } from 'lucide-react';
import { useRef, useState } from 'react';

interface Props {
  dark: boolean;
  projectId: number;
  questions: EvalQuestion[];
  profiles: LlmProfile[];
  runs: EvalRun[];
  isAdmin: boolean;
  onOpen: (run: EvalRun) => void;
  onChanged: () => void;
}

const percent = (part: number, total: number) => (total ? `${Math.round((part / total) * 100)} %` : '–');

/** Auswahltest (M6): dieselben Prüffragen an mehrere KI-Profile, Ergebnisse nebeneinander. */
export function EvalRunsPanel({ dark, projectId, questions, profiles, runs, isAdmin, onOpen, onChanged }: Props) {
  const { t, language } = useLanguage();
  const [selected, setSelected] = useState<string[]>([]);
  const [progress, setProgress] = useState<{ profile: string; done: number; total: number } | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const start = async () => {
    const abort = new AbortController();
    abortRef.current = abort;
    const chosen = profiles.filter(profile => selected.includes(String(profile.id)));
    const total = chosen.length * questions.length;
    let done = 0;
    try {
      for (const profile of chosen) {
        if (abort.signal.aborted) break;
        const { data: run } = await api.createEvalRun(projectId, Number(profile.id));
        for (const question of questions) {
          if (abort.signal.aborted) break;
          setProgress({ profile: profile.name, done, total });
          const answer = await askEvalQuestion(question.question, projectId, Number(profile.id), abort.signal);
          if (abort.signal.aborted) break;
          await api.addEvalResult(run.id, { question_id: question.id, answer: answer.answer, sources: answer.sources, tool_calls: answer.toolCalls, seconds: answer.seconds, error: answer.error });
          done += 1;
        }
        await api.finishEvalRun(run.id);
        onChanged();
      }
    } finally {
      abortRef.current = null;
      setProgress(null);
      onChanged();
    }
  };

  const remove = async (run: EvalRun) => {
    if (!window.confirm(t('evalWorkbench.confirmDeleteRun', { name: run.profile_name }))) return;
    await api.deleteEvalRun(run.id).catch(() => undefined);
    onChanged();
  };

  const formatDate = (value: string | null) => (value ? new Date(value).toLocaleString(language === 'de' ? 'de-DE' : 'en-GB', { dateStyle: 'short', timeStyle: 'short' }) : '');
  const cell = 'px-2 py-1.5 text-left tabular-nums';
  return (
    <div className="space-y-3 text-xs">
      {isAdmin && (
        <div className={cn('space-y-2 rounded-md border p-2.5', dark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
          <p className="text-ds-zinc-500">{t('evalWorkbench.runHint', { count: questions.length })}</p>
          <div className="flex flex-wrap gap-1.5">
            {profiles.map(profile => {
              const on = selected.includes(String(profile.id));
              return (
                <button key={profile.id} type="button" aria-pressed={on} disabled={Boolean(progress)}
                  onClick={() => setSelected(on ? selected.filter(id => id !== String(profile.id)) : [...selected, String(profile.id)])}
                  className={cn('rounded-full border px-2 py-0.5', on ? 'border-ds-indigo-500 text-ds-indigo-400' : 'border-ds-zinc-600/50 text-ds-zinc-500')}>
                  {profile.name} <span className="font-mono opacity-70">{profile.model}</span>
                </button>
              );
            })}
          </div>
          <div className="flex items-center gap-2">
            {progress ? <>
              <Loader2 className="h-3.5 w-3.5 animate-spin text-ds-indigo-400" />
              <span role="status">{t('evalWorkbench.progress', { profile: progress.profile, done: progress.done, total: progress.total })}</span>
              <button type="button" onClick={() => abortRef.current?.abort()} className="ml-auto flex items-center gap-1 rounded-md border border-ds-zinc-500/40 px-2.5 py-1"><Square className="h-3 w-3" />{t('evalWorkbench.stop')}</button>
            </> : (
              <button type="button" onClick={() => void start()} disabled={!selected.length || !questions.length}
                className="flex items-center gap-1 rounded-md bg-ds-indigo-600 px-2.5 py-1.5 text-ds-white disabled:opacity-50">
                <Play className="h-3.5 w-3.5" />{t('evalWorkbench.startRun')}
              </button>
            )}
          </div>
        </div>
      )}
      {runs.length === 0 ? <p className="py-6 text-center text-ds-zinc-500">{t('evalWorkbench.noRuns')}</p> : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse" aria-label={t('evalWorkbench.comparison')}>
            <thead className="text-[0.625rem] uppercase tracking-wider text-ds-zinc-500">
              <tr>
                <th className={cell}>{t('evalWorkbench.col.profile')}</th>
                <th className={cell}>{t('evalWorkbench.col.passed')}</th>
                <th className={cell}>{t('evalWorkbench.col.checks')}</th>
                <th className={cell}>{t('evalWorkbench.col.expert')}</th>
                <th className={cell}>{t('evalWorkbench.col.seconds')}</th>
                <th className={cell}>{t('evalWorkbench.col.date')}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {runs.map(run => {
                const s = run.summary;
                return (
                  <tr key={run.id} className={cn('cursor-pointer border-t', dark ? 'border-ds-zinc-800 hover:bg-ds-zinc-800/50' : 'border-ds-zinc-200 hover:bg-ds-zinc-50')} onClick={() => onOpen(run)}>
                    <td className={cell}><span className="font-medium">{run.profile_name}</span> <span className="font-mono text-ds-zinc-500">{run.model}</span>{run.status === 'running' && <span className="ml-1 text-ds-amber-400">{t('evalWorkbench.running')}</span>}</td>
                    <td className={cell}>{s.passed}/{s.answered}{s.errors ? <span className="ml-1 text-ds-red-400">+{s.errors}!</span> : null}</td>
                    <td className={cell}>{percent(s.checks_ok, s.checks_total)}</td>
                    <td className={cell}>{s.rated ? t('evalWorkbench.expertSummary', { correct: s.correct, partial: s.partial, wrong: s.wrong }) : '–'}</td>
                    <td className={cell}>{s.avg_seconds ?? '–'}</td>
                    <td className={cell}>{formatDate(run.created_at)}</td>
                    <td className={cell}>{isAdmin && <button type="button" aria-label={t('evalWorkbench.deleteRun')} onClick={event => { event.stopPropagation(); void remove(run); }} className="rounded p-1 text-ds-zinc-500 hover:text-ds-red-500"><Trash2 className="h-3.5 w-3.5" /></button>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
