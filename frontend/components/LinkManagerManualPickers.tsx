"use client";
/** Bausteine des manuellen Verknüpfens im Link-Manager: Trefferzeilen, die auch in schmalen Panels lesbar bleiben,
 *  gewählte Objekte mit Öffnen-Icon und die Wahl der Stelle (Abschnitt, Zeile) statt nur des ganzen Dokuments. */
import { api, API_URL } from '@/app/services/api';
import { KnowledgeNodeIcon } from '@/components/KnowledgeNodeIcon';
import { formatDocLocation, type DocLocation } from '@/lib/docLocation';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import type { WorkspaceDocument } from '@/types/domain';
import { cn } from '@/lib/utils';
import { BookOpen, FileCode, X } from 'lucide-react';
import { useEffect, useState } from 'react';

export interface PickerDocument {
  chunk_id?: number;
  title: string;
  url?: string | null;
  source_type?: string | null;
  source_id?: number | null;
  path?: string | null;
  /** Erster Abschnitt des Dokuments aus der Suche; Ausgangspunkt der Abschnittsliste. */
  anchor_chunk_id?: number;
  /** Gewählter Abschnitt; null = ganzes Dokument (gespeichert wird dann der erste Abschnitt). */
  location?: DocLocation | null;
  line?: number | null;
}

export interface PickerEntity {
  id: string | number;
  name: string;
  file_path: string;
  type?: string;
  start_line?: number | null;
  end_line?: number | null;
  source_id?: number | null;
  line?: number | null;
}

interface DocSection { chunk_id: number; location: DocLocation | null; preview: string }

export type OpenCode = (filePath: string, line: number | null, sourceId: number | string | null) => void;
export type OpenDoc = (filePath: string, sourceId: number | string | null, locator?: Partial<WorkspaceDocument>) => void;

function codeLocation(entity: PickerEntity): string {
  if (!entity.start_line) return entity.file_path;
  const range = entity.end_line && entity.end_line !== entity.start_line ? `${entity.start_line}–${entity.end_line}` : `${entity.start_line}`;
  return `${entity.file_path}:${range}`;
}

/** Zeile der Trefferliste: Name über Pfad, beides umbrechend statt abgeschnitten; der Tooltip trägt alles. */
export function EntityResultRow({ entity, onPick, className }: { entity: PickerEntity; onPick: () => void; className?: string }) {
  const where = codeLocation(entity);
  return (
    <button type="button" onClick={onPick} title={[entity.type, entity.name, where].filter(Boolean).join(' · ')}
      data-testid="manual-entity-result" className={cn('w-full text-left px-3 py-2 text-xs border-b last:border-0', className)}>
      <span className="flex items-start gap-2 min-w-0">
        {entity.type && <span className="text-[0.625rem] px-1 py-0.5 rounded shrink-0 bg-ds-zinc-500/15">{entity.type}</span>}
        <span className="font-medium break-words min-w-0">{entity.name}</span>
      </span>
      <span className="mt-0.5 block font-mono text-[0.625rem] opacity-70 break-all">{where}</span>
    </button>
  );
}

export function DocResultRow({ doc, onPick, className, sourceBadge }: {
  doc: PickerDocument; onPick: () => void; className?: string; sourceBadge?: React.ReactNode;
}) {
  const path = doc.path && doc.path !== doc.title ? doc.path : null;
  return (
    <button type="button" onClick={onPick} title={[doc.source_type, doc.title, path].filter(Boolean).join(' · ')}
      data-testid="manual-doc-result" className={cn('w-full text-left px-3 py-2 text-xs border-b last:border-0', className)}>
      <span className="flex items-start gap-2 min-w-0">
        <KnowledgeNodeIcon node={{ type: 'document', source_type: doc.source_type, url: doc.url }} className="mt-0.5 w-3.5 h-3.5 shrink-0 text-ds-emerald-400" />
        {sourceBadge}
        <span className="font-medium break-words min-w-0">{doc.title}</span>
      </span>
      {path && <span className="mt-0.5 block pl-5 font-mono text-[0.625rem] opacity-70 break-all">{path}</span>}
    </button>
  );
}

function LineInput({ id, value, from, to, onChange, inputClass }: {
  id: string; value: number | null | undefined; from: number; to: number; onChange: (line: number | null) => void; inputClass: string;
}) {
  const { t } = useLanguage();
  const outside = value != null && (value < from || value > to);
  return (
    <div className="mt-2">
      <label htmlFor={id} className="block text-[0.625rem] mb-1 opacity-80">
        {t('linkManagerView.manualForm.lineLabel', { from, to })}
      </label>
      <input id={id} type="number" inputMode="numeric" min={from} max={to} value={value ?? ''}
        placeholder={t('linkManagerView.manualForm.linePlaceholder')}
        onChange={event => onChange(event.target.value ? Math.trunc(Number(event.target.value)) : null)}
        aria-invalid={outside}
        className={cn('w-full text-xs rounded-md px-2.5 py-1.5 border focus:outline-none', inputClass, outside && 'border-ds-red-500')} />
      {outside && <p className="mt-1 text-[0.625rem] text-ds-red-500">{t('linkManagerView.manualForm.lineOutside', { from, to })}</p>}
    </div>
  );
}

/** Eine eingegebene Zeile liegt im erlaubten Bereich (oder es ist keine angegeben). */
export function lineFits(line: number | null | undefined, from: number | null | undefined, to: number | null | undefined): boolean {
  if (line == null || !from) return true;
  return line >= from && line <= (to || from);
}

const removeClass = 'shrink-0 p-0.5 opacity-60 hover:opacity-100';

/** Gewählte Code-Einheit: Öffnen-Icon und optional eine Zeile darin. */
export function PickedEntity({ entity, onChange, onClear, onOpenCode, boxClass, inputClass }: {
  entity: PickerEntity; onChange: (entity: PickerEntity) => void; onClear: () => void; onOpenCode?: OpenCode;
  boxClass: string; inputClass: string;
}) {
  const { t } = useLanguage();
  return (
    <div className={cn('px-3 py-2 rounded-md border', boxClass)} data-testid="manual-picked-entity">
      <div className="flex items-start gap-2">
        <FileCode className="mt-0.5 w-3.5 h-3.5 shrink-0 opacity-70" />
        <div className="flex-1 min-w-0">
          <p className="text-xs font-medium break-words">{entity.name}</p>
          <p className="font-mono text-[0.625rem] opacity-70 break-all">{codeLocation(entity)}</p>
        </div>
        {onOpenCode && (
          <button type="button" onClick={() => onOpenCode(entity.file_path, entity.line ?? entity.start_line ?? null, entity.source_id ?? null)}
            title={t('linkManagerView.actions.openCode')} aria-label={t('linkManagerView.actions.openCode')} className={removeClass}>
            <FileCode className="w-3 h-3" />
          </button>
        )}
        <button type="button" onClick={onClear} aria-label={t('linkManagerView.manualForm.clearSelection')} className={removeClass}>
          <X className="w-3 h-3" />
        </button>
      </div>
      {entity.start_line ? (
        <LineInput id={`manual-entity-line-${entity.id}`} value={entity.line} from={entity.start_line} to={entity.end_line || entity.start_line}
          onChange={line => onChange({ ...entity, line })} inputClass={inputClass} />
      ) : null}
    </div>
  );
}

/** Gewähltes Dokument: Öffnen-Icon, Abschnitt („ganzes Dokument“ oder eine Stelle) und optional eine Zeile darin. */
export function PickedDocument({ projectId, doc, onChange, onClear, onOpenDoc, boxClass, inputClass, sourceBadge }: {
  projectId: number; doc: PickerDocument; onChange: (doc: PickerDocument) => void; onClear: () => void; onOpenDoc?: OpenDoc;
  boxClass: string; inputClass: string; sourceBadge?: React.ReactNode;
}) {
  const { t } = useLanguage();
  const anchor = doc.anchor_chunk_id ?? doc.chunk_id;
  const [sections, setSections] = useState<DocSection[] | null>(null);

  useEffect(() => {
    if (!anchor) return;
    let current = true;
    api.fetch(`${API_URL}/projects/${projectId}/doc-chunks/${anchor}/sections`)
      .then(response => (response.ok ? response.json() : { sections: [] }))
      .then((body: { sections: DocSection[] }) => { if (current) setSections(body.sections); })
      .catch(() => { if (current) setSections([]); });
    return () => { current = false; };
  }, [projectId, anchor]);

  const chosen = doc.location ? sections?.find(section => section.chunk_id === doc.chunk_id) ?? null : null;
  const lines = chosen?.location?.start_line ? { from: chosen.location.start_line, to: chosen.location.end_line || chosen.location.start_line } : null;
  const selectId = `manual-doc-section-${anchor}`;
  // Wie die Prüfliste: der Titel benennt das Dokument, Quelle und Fundstelle finden es.
  const open = () => onOpenDoc?.(doc.title, doc.source_id ?? null, {
    url: doc.url ?? undefined, section: doc.location?.section ?? undefined, page: doc.location?.page ?? undefined,
    startLine: doc.line ?? doc.location?.start_line ?? undefined, endLine: doc.line ?? doc.location?.end_line ?? undefined,
  });

  return (
    <div className={cn('px-3 py-2 rounded-md border', boxClass)} data-testid="manual-picked-doc">
      <div className="flex items-start gap-2">
        <KnowledgeNodeIcon node={{ type: 'document', source_type: doc.source_type, url: doc.url }} className="mt-0.5 w-3.5 h-3.5 shrink-0 text-ds-emerald-400" />
        {sourceBadge}
        <div className="flex-1 min-w-0">
          <p className="text-xs font-medium break-words">{doc.title}</p>
          {doc.path && doc.path !== doc.title && <p className="font-mono text-[0.625rem] opacity-70 break-all">{doc.path}</p>}
        </div>
        {onOpenDoc && doc.source_id != null && (
          <button type="button" onClick={open} title={t('linkManagerView.actions.openDoc')} aria-label={t('linkManagerView.actions.openDoc')} className={removeClass}>
            <BookOpen className="w-3 h-3" />
          </button>
        )}
        <button type="button" onClick={onClear} aria-label={t('linkManagerView.manualForm.clearSelection')} className={removeClass}>
          <X className="w-3 h-3" />
        </button>
      </div>
      {sections && sections.length > 0 && (
        <div className="mt-2">
          <label htmlFor={selectId} className="block text-[0.625rem] mb-1 opacity-80">{t('linkManagerView.manualForm.sectionLabel')}</label>
          <select id={selectId} value={doc.location ? String(doc.chunk_id) : ''}
            onChange={event => {
              const section = sections.find(entry => String(entry.chunk_id) === event.target.value);
              onChange(section
                ? { ...doc, chunk_id: section.chunk_id, location: section.location ?? { section: null, page: null, start_line: null, end_line: null }, line: null }
                : { ...doc, chunk_id: anchor, location: null, line: null });
            }}
            className={cn('w-full text-xs rounded-md px-2 py-1.5 border focus:outline-none', inputClass)}>
            <option value="">{t('linkManagerView.manualForm.wholeDocument')}</option>
            {sections.map((section, index) => (
              <option key={section.chunk_id} value={String(section.chunk_id)}>
                {formatDocLocation(section.location, t) || t('linkManagerView.manualForm.sectionNumber', { number: index + 1 })}
                {section.preview ? ` – ${section.preview.slice(0, 60)}` : ''}
              </option>
            ))}
          </select>
        </div>
      )}
      {lines && (
        <LineInput id={`manual-doc-line-${doc.chunk_id}`} value={doc.line} from={lines.from} to={lines.to}
          onChange={line => onChange({ ...doc, line })} inputClass={inputClass} />
      )}
    </div>
  );
}
