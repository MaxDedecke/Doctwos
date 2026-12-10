"use client";
import type { ChatSource } from '@/types/domain';

import { ChatReviewedSource } from '@/components/ChatReviewedSource';
import { CitedLinesPreview } from '@/components/CitedLinesPreview';
import { PathHoverCard } from '@/components/PathHoverCard';
import { ProvenanceDisclosure } from '@/components/ProvenanceDisclosure';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { FileCode2, FileText } from 'lucide-react';
import { useState } from 'react';

/** So viele Dateiquellen stehen zugeklappt in der Reihe; der Rest kommt hinter „+N“. */
export const VISIBLE_SOURCES = 6;

/** "43" für eine Zeile, "43-50" für einen Bereich. */
export function formatLineRange(lines?: Array<number | null> | null): string {
  const [start, end] = lines ?? [];
  if (start == null) return '';
  if (end == null || end === start) return String(start);
  return `${start}-${end}`;
}

interface ChatSourceListProps {
  sources: ChatSource[];
  theme: string;
  /** Im Evidenzmodus trägt jede Dateiquelle ihre Herkunft. */
  evidence: boolean;
  onOpenFile: (path: string, line?: number, sourceId?: string) => void;
}

/**
 * Quellen einer Antwort als eine kompakte Reihe: Anzahl, die ersten Dateien als Chips, der Rest
 * aufklappbar. Beim Überfahren zeigt ein Chip den vollen Pfad und die zitierten Zeilen.
 */
export function ChatSourceList({ sources, theme, evidence, onOpenFile }: ChatSourceListProps) {
  const { t } = useLanguage();
  const [expanded, setExpanded] = useState(false);
  const isDark = theme === 'dark';
  const reviewed = sources.filter(src => src.kind === 'insight' || src.kind === 'ci_build');
  const files = sources.map((src, index) => ({ src, index })).filter(({ src }) => !src.kind);
  const hidden = Math.max(0, files.length - VISIBLE_SOURCES);
  const shown = expanded ? files : files.slice(0, VISIBLE_SOURCES);
  const toggle = cn(
    'inline-flex h-6 items-center rounded-md px-2 text-[0.6875rem] font-medium transition-colors',
    isDark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800 hover:text-ds-zinc-200' : 'text-ds-zinc-500 hover:bg-ds-zinc-100 hover:text-ds-zinc-800'
  );

  return (
    <div data-testid="chat-sources" className="mt-3 flex flex-wrap items-center gap-1">
      <span className="mr-1 text-[0.6875rem] font-medium text-ds-zinc-500">
        {t('chatView.sourcesCount', { count: sources.length })}
      </span>
      {reviewed.map(src => (
        <ChatReviewedSource key={`${src.kind}-${src.insight_id ?? src.ci_build_id}`} source={src}
          onOpenFile={(path, line, sourceId) => onOpenFile(path, line ?? undefined, sourceId == null ? undefined : String(sourceId))} />
      ))}
      {shown.map(({ src, index }) => {
        const line = src.lines?.[0] ?? undefined;
        const sourceId = src.source_id != null ? String(src.source_id) : undefined;
        const open = () => onOpenFile(src.file, line, sourceId);
        const range = formatLineRange(src.lines);
        return (
          <span key={index} className="inline-flex max-w-full items-center">
            <PathHoverCard path={src.file} theme={theme} onView={open}
              preview={line && src.source_id != null ? <CitedLinesPreview sourceId={src.source_id} path={src.file} line={line} /> : undefined}>
              {trigger => (
                <button type="button" id={`chat-source-link-${index}`} onClick={open} {...trigger}
                  aria-label={t('chatView.sourceFileTitle', { file: src.file, lines: range })}
                  className={cn(
                    'inline-flex h-6 max-w-full items-center gap-1 rounded-md px-2 font-mono text-[0.6875rem] transition-colors',
                    isDark ? 'bg-ds-zinc-800/60 text-ds-zinc-300 hover:bg-ds-zinc-800 hover:text-ds-zinc-100' : 'bg-ds-zinc-100 text-ds-zinc-700 hover:bg-ds-zinc-200 hover:text-ds-zinc-900'
                  )}>
                  {src.title
                    ? <FileText aria-hidden="true" className="h-3 w-3 shrink-0 text-ds-emerald-400" />
                    : <FileCode2 aria-hidden="true" className="h-3 w-3 shrink-0 text-ds-indigo-400" />}
                  {/* Dokumentquellen (Confluence, Tickets) tragen ihren Titel; ihr Schlüssel ist oft nur eine ID. */}
                  <span className={cn('min-w-0 truncate', src.title && 'max-w-[18rem] font-sans')}>{src.title || src.file.split('/').pop()}</span>
                  {range && <span className="shrink-0 text-ds-zinc-500">L{range}</span>}
                </button>
              )}
            </PathHoverCard>
            {evidence && (
              <ProvenanceDisclosure theme={theme} variant="dialog" provenance={src.provenance ?? {
                kind: 'unknown',
                verification_status: 'unavailable',
                verification_note: t('provenance.historicalSourceNote'),
                locator: { file: src.file, lines: src.lines },
              }} />
            )}
          </span>
        );
      })}
      {hidden > 0 && (
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded(value => !value)} className={toggle}>
          {expanded ? t('chatView.fewerSources') : t('chatView.moreSources', { count: hidden })}
        </button>
      )}
    </div>
  );
}
