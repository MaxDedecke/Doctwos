"use client";

import { api } from '@/app/services/api';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { typeDelta, type RelationChange, type RelationDiff } from '@/lib/relationDiff';
import { cn } from '@/lib/utils';
import { ArrowRight, GitCompareArrows, Loader2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';

interface Props {
  sourceId: number;
  theme: string;
  onFileSelect: (path: string, sourceId: number) => void;
}

const KIND_STYLE: Record<RelationChange['kind'], string> = {
  added: 'text-ds-emerald-400',
  removed: 'text-ds-red-400',
  changed: 'text-ds-amber-400',
};

/**
 * S6: was sich an den Code-Beziehungen seit dem vorigen Import geändert hat. Eine Zeile unter der Sync-Zusammenfassung,
 * ein Klick öffnet die Liste (Datei → Datei, Anzahl und Arten vorher/nachher) samt älteren Vergleichen.
 */
export function RelationChanges({ sourceId, theme, onFileSelect }: Props) {
  const { t, language } = useLanguage();
  const [diffs, setDiffs] = useState<RelationDiff[]>([]);
  const [open, setOpen] = useState<RelationDiff | null>(null);
  const [loading, setLoading] = useState(false);
  const dark = theme === 'dark';

  useEffect(() => {
    let alive = true;
    // Über Promise.resolve: Ein fehlender oder werfender Abruf (z. B. in Tests mit Teil-Mocks) bleibt folgenlos.
    Promise.resolve().then(() => api.listRelationDiffs({ source_id: sourceId, limit: 10 })).then(response => { if (alive && Array.isArray(response?.data)) setDiffs(response.data); }).catch(() => undefined);
    return () => { alive = false; };
  }, [sourceId]);

  const latest = diffs.find(diff => !diff.summary.baseline);
  if (!latest) return null;
  const show = (diff: RelationDiff) => {
    setLoading(true);
    api.getRelationDiff(diff.id).then(response => setOpen(response.data)).catch(() => undefined).finally(() => setLoading(false));
  };
  const date = (value: string | null) => (value ? new Date(value).toLocaleString(language === 'de' ? 'de-DE' : 'en-GB', { dateStyle: 'short', timeStyle: 'short' }) : '');
  const counts = (diff: RelationDiff) => t('relationChanges.counts', { added: diff.summary.added, removed: diff.summary.removed, changed: diff.summary.changed });
  const file = (end: RelationChange['src']) => (
    <button type="button" title={end.file_path} disabled={end.source_id == null}
      onClick={() => { if (end.source_id != null) { onFileSelect(end.file_path, end.source_id); setOpen(null); } }}
      className="min-w-0 truncate font-mono hover:text-ds-indigo-400 hover:underline disabled:no-underline">
      {end.file_path.split('/').pop()}
    </button>
  );

  return (
    <>
      <button type="button" onClick={() => show(latest)} title={t('relationChanges.hint')}
        className={cn('mb-1 flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-left text-[0.6875rem]', dark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800' : 'text-ds-zinc-600 hover:bg-ds-zinc-100')}>
        {loading ? <Loader2 className="h-3 w-3 shrink-0 animate-spin" /> : <GitCompareArrows className="h-3 w-3 shrink-0" aria-hidden />}
        <span className="truncate">{t('relationChanges.summary', { counts: counts(latest) })}</span>
      </button>
      {open && createPortal(
        <div className="fixed inset-0 z-[120] flex items-center justify-center bg-ds-black/60 p-4 backdrop-blur-sm"
          onMouseDown={event => { if (event.target === event.currentTarget) setOpen(null); }}
          onKeyDown={event => { if (event.key === 'Escape') setOpen(null); }}>
          <section role="dialog" aria-modal="true" aria-labelledby="relation-changes-title"
            className={cn('flex max-h-[85vh] w-full max-w-3xl flex-col rounded-lg border text-xs shadow-2xl', dark ? 'border-ds-zinc-700 bg-ds-zinc-900 text-ds-zinc-100' : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-950')}>
            <header className="flex flex-wrap items-center gap-2 border-b border-ds-zinc-500/20 px-5 py-3">
              <h2 id="relation-changes-title" className="flex items-center gap-2 text-sm font-semibold"><GitCompareArrows className="h-4 w-4 text-ds-indigo-500" />{t('relationChanges.title')}</h2>
              <select aria-label={t('relationChanges.choose')} value={open.id} onChange={event => { const diff = diffs.find(item => item.id === Number(event.target.value)); if (diff) show(diff); }}
                className={cn('rounded-md border px-2 py-1', dark ? 'border-ds-zinc-700 bg-ds-zinc-800' : 'border-ds-zinc-300 bg-ds-white')}>
                {diffs.filter(diff => !diff.summary.baseline).map(diff => <option key={diff.id} value={diff.id}>{date(diff.created_at)} · {counts(diff)}</option>)}
              </select>
              <button type="button" onClick={() => setOpen(null)} aria-label={t('relationChanges.close')} className="ml-auto rounded-md p-1.5 text-ds-zinc-500 hover:text-ds-zinc-300"><X className="h-4 w-4" /></button>
            </header>
            <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-3">
              <p className="text-ds-zinc-500">{t('relationChanges.totals', { before: open.summary.pairs_before, after: open.summary.pairs_after })}</p>
              {(['added', 'removed', 'changed'] as const).map(kind => {
                const items = (open.changes ?? []).filter(change => change.kind === kind);
                if (!open.summary[kind]) return null;
                return (
                  <div key={kind}>
                    <p className={cn('mb-1 font-semibold', KIND_STYLE[kind])}>
                      {t(`relationChanges.kind.${kind}`, { count: open.summary[kind] })}
                      {open.summary[kind] > items.length && <span className="ml-1 font-normal text-ds-zinc-500">{t('relationChanges.listed', { count: items.length })}</span>}
                    </p>
                    <ul className="space-y-0.5">
                      {items.map(change => {
                        const delta = typeDelta(change);
                        return (
                          <li key={`${change.src.source_id}:${change.src.file_path}>${change.dst.source_id}:${change.dst.file_path}`} className="flex min-w-0 items-center gap-1.5">
                            {file(change.src)}<ArrowRight className="h-3 w-3 shrink-0 text-ds-zinc-500" aria-hidden />{file(change.dst)}
                            <span className="ml-auto shrink-0 tabular-nums text-ds-zinc-500">
                              {change.before && change.after ? `${change.before.count} → ${change.after.count}` : (change.after ?? change.before)?.count}
                              {' · '}
                              {kind === 'changed' && (delta.added.length || delta.removed.length)
                                ? [...delta.added.map(type => `+${type}`), ...delta.removed.map(type => `−${type}`)].join(' ')
                                : (change.after ?? change.before)?.types.join(', ')}
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                );
              })}
            </div>
          </section>
        </div>,
        document.body,
      )}
    </>
  );
}
