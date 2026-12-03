"use client";

import { api } from '@/app/services/api';
import type { LlmProfile } from '@/hooks/useAiSettings';
import type { EvalQuestion, EvalRun } from '@/lib/evalTypes';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import type { Project } from '@/types/domain';
import { FlaskConical, X } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { EvalQuestionList } from './EvalQuestionList';
import { EvalRunDetail } from './EvalRunDetail';
import { EvalRunsPanel } from './EvalRunsPanel';

interface Props {
  theme: string;
  profiles: LlmProfile[];
  isAdmin: boolean;
  onClose: () => void;
}

/**
 * Prüffragen und Auswahltest (DRV M6, M10): Fachfragen mit Erwartung pflegen, an mehrere KI-Profile stellen,
 * Ergebnisse vergleichen und Antworten fachlich bewerten.
 */
export function EvalWorkbenchDialog({ theme, profiles, isAdmin, onClose }: Props) {
  const { t } = useLanguage();
  const dark = theme === 'dark';
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<number | null>(null);
  const [tab, setTab] = useState<'questions' | 'runs'>('questions');
  const [questions, setQuestions] = useState<EvalQuestion[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [openRun, setOpenRun] = useState<EvalRun | null>(null);

  useEffect(() => {
    api.getProjects().then(response => {
      setProjects(response.data);
      setProjectId(current => current ?? response.data[0]?.id ?? null);
    }).catch(() => setProjects([]));
  }, []);

  const load = useCallback(() => {
    if (projectId == null) return;
    api.listEvalQuestions(projectId).then(response => setQuestions(response.data)).catch(() => setQuestions([]));
    api.listEvalRuns(projectId).then(response => setRuns(response.data)).catch(() => setRuns([]));
  }, [projectId]);
  useEffect(load, [load]);

  const open = (run: EvalRun) => {
    api.getEvalRun(run.id).then(response => setOpenRun(response.data)).catch(() => undefined);
  };

  const tabClass = (active: boolean) => cn('rounded-md px-2.5 py-1 text-xs', active ? 'bg-ds-indigo-500/15 text-ds-indigo-400' : 'text-ds-zinc-500 hover:text-ds-zinc-300');
  return createPortal(
    <div className="fixed inset-0 z-[130] flex items-center justify-center bg-ds-black/60 p-4 backdrop-blur-sm"
      onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}
      onKeyDown={event => { if (event.key === 'Escape') onClose(); }}>
      <section role="dialog" aria-modal="true" aria-labelledby="eval-workbench-title"
        className={cn('flex max-h-[90vh] w-full max-w-4xl flex-col rounded-lg border shadow-2xl', dark ? 'border-ds-zinc-700 bg-ds-zinc-900 text-ds-zinc-100' : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-950')}>
        <header className="flex flex-wrap items-center gap-3 border-b border-ds-zinc-500/20 px-5 py-3">
          <h2 id="eval-workbench-title" className="flex items-center gap-2 text-sm font-semibold"><FlaskConical className="h-4 w-4 text-ds-indigo-500" />{t('evalWorkbench.title')}</h2>
          <select aria-label={t('evalWorkbench.project')} value={projectId ?? ''} onChange={event => { setProjectId(Number(event.target.value)); setOpenRun(null); }}
            className={cn('rounded-md border px-2 py-1 text-xs', dark ? 'border-ds-zinc-700 bg-ds-zinc-800' : 'border-ds-zinc-300 bg-ds-white')}>
            {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
          <nav className="flex gap-1" aria-label={t('evalWorkbench.title')}>
            <button type="button" aria-pressed={tab === 'questions'} onClick={() => { setTab('questions'); setOpenRun(null); }} className={tabClass(tab === 'questions')}>{t('evalWorkbench.tabQuestions', { count: questions.length })}</button>
            <button type="button" aria-pressed={tab === 'runs'} onClick={() => setTab('runs')} className={tabClass(tab === 'runs')}>{t('evalWorkbench.tabRuns', { count: runs.length })}</button>
          </nav>
          <button type="button" onClick={onClose} aria-label={t('evalWorkbench.close')} className="ml-auto rounded-md p-1.5 text-ds-zinc-500 hover:text-ds-zinc-300"><X className="h-4 w-4" /></button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3">
          {projectId == null ? <p className="py-6 text-center text-xs text-ds-zinc-500">{t('evalWorkbench.noProject')}</p>
            : tab === 'questions' ? <EvalQuestionList dark={dark} projectId={projectId} questions={questions} isAdmin={isAdmin} onChanged={load} />
            : openRun ? <EvalRunDetail dark={dark} run={openRun} onBack={() => { setOpenRun(null); load(); }}
                onRated={result => setOpenRun({ ...openRun, results: (openRun.results ?? []).map(item => item.question_id === result.question_id ? result : item) })} />
            : <EvalRunsPanel dark={dark} projectId={projectId} questions={questions} profiles={profiles} runs={runs} isAdmin={isAdmin} onOpen={open} onChanged={load} />}
        </div>
      </section>
    </div>,
    document.body,
  );
}
