"use client";

import { api } from '@/app/services/api';
import { getChatTopics, setChatTopics } from '@/lib/chatTopicFilter';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree, topicPath } from '@/lib/topicTree';
import { cn } from '@/lib/utils';
import type { SavedQuery, TopicTreeEntry } from '@/types/domain';
import { Bookmark, Loader2, Pencil, Play, Plus, Trash2, Users, X } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTopicTree } from './ChatTopicFilter';

type ProjectKey = number | string | null | undefined;

interface Draft { id: number | null; title: string; question: string; topicId: number | null; topicFilter: number[]; shared: boolean }

interface Props {
  theme: string;
  projectId: ProjectKey;
  /** Aktuelle Eingabe; „Speichern“ übernimmt sie als Frage. */
  currentMessage: string;
  /** Führt eine Abfrage aus: Topic-Filter ist gesetzt, die Frage wird gesendet. */
  onRun: (question: string) => void;
  onClose: () => void;
}

const emptyDraft = (question: string, topicFilter: number[]): Draft =>
  ({ id: null, title: question.slice(0, 80), question, topicId: null, topicFilter, shared: false });

/** Gespeicherte Abfragen (DRV M4/A3): nach Paket gruppiert anlegen, bearbeiten, löschen und ausführen. */
export function SavedQueriesDialog({ theme, projectId, currentMessage, onRun, onClose }: Props) {
  const { t } = useLanguage();
  const topics = useTopicTree(projectId);
  const [queries, setQueries] = useState<SavedQuery[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const dark = theme === 'dark';
  const field = cn('w-full rounded-md border px-2.5 py-1.5 text-xs outline-none', dark ? 'border-ds-zinc-700 bg-ds-zinc-800' : 'border-ds-zinc-300 bg-ds-white');

  const load = useCallback(() => {
    api.listSavedQueries(projectId ?? null)
      .then(response => setQueries(response.data))
      .catch(() => { setQueries([]); setError(t('savedQueries.loadFailed')); });
  }, [projectId, t]);
  useEffect(load, [load]);

  const save = async () => {
    if (!draft || !draft.title.trim() || !draft.question.trim()) return;
    setSaving(true);
    setError(null);
    const body = {
      title: draft.title.trim(), question: draft.question.trim(), topic_id: draft.topicId,
      filters: draft.topicFilter.length ? { topic_ids: draft.topicFilter } : {}, is_shared: draft.shared,
    };
    try {
      if (draft.id) await api.updateSavedQuery(draft.id, body);
      else await api.createSavedQuery({ ...body, project_id: projectId ?? null });
      setDraft(null);
      load();
    } catch {
      setError(t('savedQueries.saveFailed'));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (query: SavedQuery) => {
    if (!window.confirm(t('savedQueries.confirmDelete', { title: query.title }))) return;
    try { await api.deleteSavedQuery(query.id); load(); } catch { setError(t('savedQueries.saveFailed')); }
  };

  const run = (query: SavedQuery) => {
    const ids = query.filters.topic_ids ?? [];
    setChatTopics(projectId, ids.filter(id => topics.some(topic => topic.id === id)).map(id => ({ id, path: topicPath(topics, id) })));
    onRun(query.question);
    onClose();
  };

  // Gruppiert nach Paket in Baumreihenfolge; Abfragen ohne Paket zuletzt.
  const groups: Array<{ topic: TopicTreeEntry | null; items: SavedQuery[] }> = [
    ...orderTopicTree(topics).map(({ topic }) => ({ topic, items: (queries ?? []).filter(query => query.topic_id === topic.id) })),
    { topic: null, items: (queries ?? []).filter(query => !query.topic_id || !topics.some(topic => topic.id === query.topic_id)) },
  ].filter(group => group.items.length);

  return createPortal(
    <div className="fixed inset-0 z-[120] flex items-center justify-center bg-ds-black/60 p-4 backdrop-blur-sm"
      onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}
      onKeyDown={event => { if (event.key === 'Escape') onClose(); }}>
      <section role="dialog" aria-modal="true" aria-labelledby="saved-queries-title"
        className={cn('flex max-h-[85vh] w-full max-w-2xl flex-col rounded-lg border shadow-2xl', dark ? 'border-ds-zinc-700 bg-ds-zinc-900 text-ds-zinc-100' : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-950')}>
        <header className="flex items-center justify-between gap-3 border-b border-ds-zinc-500/20 px-5 py-3">
          <h2 id="saved-queries-title" className="flex items-center gap-2 text-sm font-semibold"><Bookmark className="h-4 w-4 text-ds-indigo-500" />{t('savedQueries.title')}</h2>
          <div className="flex items-center gap-1">
            {!draft && (
              <button type="button" onClick={() => setDraft(emptyDraft(currentMessage.trim(), getChatTopics(projectId).map(topic => topic.id)))}
                className="flex items-center gap-1 rounded-md bg-ds-indigo-600 px-2.5 py-1.5 text-xs text-ds-white hover:bg-ds-indigo-500">
                <Plus className="h-3.5 w-3.5" />{t('savedQueries.new')}
              </button>
            )}
            <button type="button" onClick={onClose} aria-label={t('savedQueries.close')} className="rounded-md p-1.5 text-ds-zinc-500 hover:text-ds-zinc-300"><X className="h-4 w-4" /></button>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3 text-xs">
          {error && <p role="alert" className="mb-2 text-ds-red-500">{error}</p>}
          {draft ? (
            <div className="space-y-2">
              <input aria-label={t('savedQueries.titleLabel')} placeholder={t('savedQueries.titleLabel')} value={draft.title} maxLength={200}
                onChange={event => setDraft({ ...draft, title: event.target.value })} className={field} />
              <textarea aria-label={t('savedQueries.questionLabel')} placeholder={t('savedQueries.questionLabel')} value={draft.question} rows={4}
                onChange={event => setDraft({ ...draft, question: event.target.value })} className={field} />
              <label className="block text-[0.625rem] text-ds-zinc-500">{t('savedQueries.packageLabel')}
                <select value={draft.topicId ?? ''} onChange={event => setDraft({ ...draft, topicId: event.target.value ? Number(event.target.value) : null })} className={cn(field, 'mt-1')}>
                  <option value="">{t('savedQueries.noPackage')}</option>
                  {orderTopicTree(topics).map(({ topic, depth }) => <option key={topic.id} value={topic.id}>{`${' '.repeat(depth)}${topic.name}`}</option>)}
                </select>
              </label>
              {topics.length > 0 && (
                <fieldset className="text-[0.625rem] text-ds-zinc-500">
                  <legend>{t('savedQueries.topicFilterLabel')}</legend>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {orderTopicTree(topics).map(({ topic }) => {
                      const on = draft.topicFilter.includes(topic.id);
                      return (
                        <button key={topic.id} type="button" aria-pressed={on}
                          onClick={() => setDraft({ ...draft, topicFilter: on ? draft.topicFilter.filter(id => id !== topic.id) : [...draft.topicFilter, topic.id] })}
                          className={cn('rounded-sm border px-1.5 py-0.5', on ? 'border-ds-violet-500/40 bg-ds-violet-500/10 text-ds-violet-400' : 'border-ds-zinc-500/30')}>
                          {topic.path}
                        </button>
                      );
                    })}
                  </div>
                </fieldset>
              )}
              <label className="flex items-center gap-2 text-[0.6875rem]">
                <input type="checkbox" checked={draft.shared} onChange={event => setDraft({ ...draft, shared: event.target.checked })} />
                {t('savedQueries.sharedLabel')}
              </label>
              <div className="flex justify-end gap-2 pt-1">
                <button type="button" onClick={() => setDraft(null)} className="rounded-md px-2.5 py-1.5 text-ds-zinc-500">{t('savedQueries.cancel')}</button>
                <button type="button" onClick={() => void save()} disabled={saving || !draft.title.trim() || !draft.question.trim()}
                  className="flex items-center gap-1 rounded-md bg-ds-indigo-600 px-2.5 py-1.5 text-ds-white disabled:opacity-50">
                  {saving && <Loader2 className="h-3 w-3 animate-spin" />}{t('savedQueries.save')}
                </button>
              </div>
            </div>
          ) : queries === null ? (
            <Loader2 className="mx-auto my-6 h-4 w-4 animate-spin text-ds-zinc-500" />
          ) : groups.length === 0 ? (
            <p className="py-6 text-center text-ds-zinc-500">{t('savedQueries.empty')}</p>
          ) : groups.map(group => (
            <div key={group.topic?.id ?? 'none'} className="mb-3">
              <p className="mb-1 text-[0.625rem] font-semibold uppercase tracking-wider text-ds-zinc-500">{group.topic ? group.topic.path : t('savedQueries.noPackage')}</p>
              <ul className="space-y-1">
                {group.items.map(query => (
                  <li key={query.id} className={cn('group flex items-start gap-2 rounded-md border px-2.5 py-1.5', dark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-1 truncate font-medium">{query.title}{query.is_shared && <Users className="h-3 w-3 shrink-0 text-ds-zinc-500" aria-label={t('savedQueries.sharedLabel')} />}</p>
                      <p className="line-clamp-2 text-[0.6875rem] text-ds-zinc-500">{query.question}</p>
                    </div>
                    <button type="button" onClick={() => run(query)} title={t('savedQueries.run')} aria-label={t('savedQueries.run')} className="rounded p-1 text-ds-emerald-500 hover:bg-ds-emerald-500/10"><Play className="h-3.5 w-3.5" /></button>
                    {query.is_own && (
                      <>
                        <button type="button" title={t('savedQueries.edit')} aria-label={t('savedQueries.edit')}
                          onClick={() => setDraft({ id: query.id, title: query.title, question: query.question, topicId: query.topic_id, topicFilter: query.filters.topic_ids ?? [], shared: query.is_shared })}
                          className="rounded p-1 text-ds-zinc-500 hover:text-ds-zinc-300"><Pencil className="h-3.5 w-3.5" /></button>
                        <button type="button" title={t('savedQueries.delete')} aria-label={t('savedQueries.delete')} onClick={() => void remove(query)}
                          className="rounded p-1 text-ds-zinc-500 hover:text-ds-red-500"><Trash2 className="h-3.5 w-3.5" /></button>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>,
    document.body,
  );
}
