"use client";

import { api } from '@/app/services/api';
import { checksFromText, checksToText, type EvalQuestion } from '@/lib/evalTypes';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { Download, Loader2, Pencil, Plus, Trash2, Upload } from 'lucide-react';
import { useRef, useState } from 'react';

interface Draft { id: number | null; label: string; question: string; reference: string; all: string; any: string; noClaim: string; cites: string }

interface Props {
  dark: boolean;
  projectId: number;
  questions: EvalQuestion[];
  isAdmin: boolean;
  onChanged: () => void;
}

const field = (dark: boolean) => cn('w-full rounded-md border px-2.5 py-1.5 text-xs outline-none', dark ? 'border-ds-zinc-700 bg-ds-zinc-800' : 'border-ds-zinc-300 bg-ds-white');

/** Prüffragen eines Projekts: anlegen, bearbeiten, löschen, als JSON importieren und exportieren. */
export function EvalQuestionList({ dark, projectId, questions, isAdmin, onChanged }: Props) {
  const { t } = useLanguage();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement | null>(null);

  const edit = (question?: EvalQuestion) => setDraft(question
    ? { id: question.id, label: question.label, question: question.question, reference: question.reference_answer ?? '', ...checksToText(question.checks) }
    : { id: null, label: '', question: '', reference: '', all: '', any: '', noClaim: '', cites: '' });

  const save = async () => {
    if (!draft) return;
    setBusy(true);
    setError(null);
    const body = { label: draft.label.trim(), question: draft.question.trim(), reference_answer: draft.reference.trim() || null, checks: checksFromText(draft) };
    try {
      if (draft.id) await api.updateEvalQuestion(draft.id, body);
      else await api.createEvalQuestion({ ...body, project_id: projectId });
      setDraft(null);
      onChanged();
    } catch (cause) {
      const detail = (cause as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(Array.isArray(detail) ? String(detail[0]?.msg ?? detail[0]) : t('evalWorkbench.saveFailed'));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (question: EvalQuestion) => {
    if (!window.confirm(t('evalWorkbench.confirmDeleteQuestion', { label: question.label }))) return;
    await api.deleteEvalQuestion(question.id).catch(() => setError(t('evalWorkbench.saveFailed')));
    onChanged();
  };

  const importFile = async (file: File) => {
    setError(null);
    try {
      const parsed = JSON.parse(await file.text()) as { cases?: unknown[] } | unknown[];
      const cases = Array.isArray(parsed) ? parsed : parsed.cases ?? [];
      const { data } = await api.importEvalQuestions(projectId, cases);
      setError(t('evalWorkbench.imported', { created: data.created, updated: data.updated }));
      onChanged();
    } catch {
      setError(t('evalWorkbench.importFailed'));
    }
  };

  const exportFile = async () => {
    const { data } = await api.exportEvalQuestions(projectId);
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `pruefragen-projekt-${projectId}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  if (draft) {
    const input = field(dark);
    const set = (key: keyof Draft) => (event: { target: { value: string } }) => setDraft({ ...draft, [key]: event.target.value });
    return (
      <div className="space-y-2 text-xs">
        {error && <p role="alert" className="text-ds-red-500">{error}</p>}
        <input aria-label={t('evalWorkbench.label')} placeholder={t('evalWorkbench.label')} value={draft.label} maxLength={200} onChange={set('label')} className={input} />
        <textarea aria-label={t('evalWorkbench.question')} placeholder={t('evalWorkbench.question')} value={draft.question} rows={3} onChange={set('question')} className={input} />
        <textarea aria-label={t('evalWorkbench.reference')} placeholder={t('evalWorkbench.reference')} value={draft.reference} rows={2} onChange={set('reference')} className={input} />
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="text-[0.625rem] text-ds-zinc-500">{t('evalWorkbench.answerAll')}<textarea value={draft.all} rows={3} onChange={set('all')} className={cn(input, 'mt-1 font-mono')} /></label>
          <label className="text-[0.625rem] text-ds-zinc-500">{t('evalWorkbench.answerAny')}<textarea value={draft.any} rows={3} onChange={set('any')} className={cn(input, 'mt-1 font-mono')} /></label>
          <label className="text-[0.625rem] text-ds-zinc-500">{t('evalWorkbench.noClaim')}<input value={draft.noClaim} onChange={set('noClaim')} className={cn(input, 'mt-1 font-mono')} /></label>
          <label className="text-[0.625rem] text-ds-zinc-500">{t('evalWorkbench.cites')}<textarea value={draft.cites} rows={2} placeholder="src/RENTE.cbl:120-140" onChange={set('cites')} className={cn(input, 'mt-1 font-mono')} /></label>
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => setDraft(null)} className="rounded-md px-2.5 py-1.5 text-ds-zinc-500">{t('evalWorkbench.cancel')}</button>
          <button type="button" onClick={() => void save()} disabled={busy || !draft.label.trim() || !draft.question.trim()}
            className="flex items-center gap-1 rounded-md bg-ds-indigo-600 px-2.5 py-1.5 text-ds-white disabled:opacity-50">
            {busy && <Loader2 className="h-3 w-3 animate-spin" />}{t('evalWorkbench.save')}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <p className="flex-1 text-ds-zinc-500">{t('evalWorkbench.questionsHint')}</p>
        {isAdmin && <>
          <button type="button" onClick={() => edit()} className="flex items-center gap-1 rounded-md bg-ds-indigo-600 px-2.5 py-1.5 text-ds-white"><Plus className="h-3.5 w-3.5" />{t('evalWorkbench.newQuestion')}</button>
          <button type="button" onClick={() => fileInput.current?.click()} className="flex items-center gap-1 rounded-md border border-ds-zinc-500/40 px-2.5 py-1.5"><Upload className="h-3.5 w-3.5" />{t('evalWorkbench.import')}</button>
          <input ref={fileInput} type="file" accept="application/json,.json" hidden aria-label={t('evalWorkbench.import')}
            onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void importFile(file); }} />
        </>}
        {questions.length > 0 && <button type="button" onClick={() => void exportFile()} className="flex items-center gap-1 rounded-md border border-ds-zinc-500/40 px-2.5 py-1.5"><Download className="h-3.5 w-3.5" />{t('evalWorkbench.export')}</button>}
      </div>
      {error && <p role="status" className="text-ds-zinc-500">{error}</p>}
      {questions.length === 0 ? <p className="py-6 text-center text-ds-zinc-500">{t('evalWorkbench.noQuestions')}</p> : (
        <ul className="space-y-1">
          {questions.map(question => (
            <li key={question.id} className={cn('flex items-start gap-2 rounded-md border px-2.5 py-1.5', dark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{question.label}</p>
                <p className="line-clamp-2 text-[0.6875rem] text-ds-zinc-500">{question.question}</p>
              </div>
              {isAdmin && <>
                <button type="button" onClick={() => edit(question)} aria-label={t('evalWorkbench.edit')} className="rounded p-1 text-ds-zinc-500 hover:text-ds-zinc-300"><Pencil className="h-3.5 w-3.5" /></button>
                <button type="button" onClick={() => void remove(question)} aria-label={t('evalWorkbench.delete')} className="rounded p-1 text-ds-zinc-500 hover:text-ds-red-500"><Trash2 className="h-3.5 w-3.5" /></button>
              </>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
