import { ExternalLink } from 'lucide-react';

import { InsightGraphDetails } from '@/components/InsightGraphDetails';
import { KnowledgeNodeIcon } from '@/components/KnowledgeNodeIcon';
import { SourceIcon } from '@/components/SourceIcon';
import { EDGE_DIRECTION_TAXONOMY, getEdgeTypeLabel, getEntityTypeLabel, getGraphEdgeColor } from '@/lib/graphTaxonomy';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { getNodeDisplayLabel, graphEdgeDirection, graphEdgeType } from '@/lib/knowledgeGraphRendering';
import type { GraphEdge, GraphNode } from '@/lib/knowledgeGraphTypes';
import { cn } from '@/lib/utils';
import type { GraphThemeTokens } from './graphThemeTokens';

type InspectorTarget = { nodeId: string | null; edgeId: string | null };
type FileSelect = (path: string, line?: number | null, sourceId?: number | string | null) => void;

/** Merkmale des gewählten Knotens im Inspektor (Typ, Sprache, Analysezustand, Datei, Gruppe, Quelle). */
export function GraphNodeFacts({ selectedNode, tokens }: { selectedNode: GraphNode; tokens: GraphThemeTokens }) {
  const { t, language } = useLanguage();
  const { textMain, textMuted, badge } = tokens;
  return (
      <div className="space-y-2">
        {selectedNode.entity_type && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.typeLabel')}</span>
            <span className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>
              {getEntityTypeLabel(selectedNode.entity_type, language)}
            </span>
          </div>
        )}
        <InsightGraphDetails node={selectedNode} />
        {selectedNode.language && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.languageLabel')}</span>
            <span className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>{selectedNode.language}</span>
          </div>
        )}
        {selectedNode.analysis_status && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('provenance.analysisStatusLabel')}</span>
            <span
              className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}
              title={selectedNode.analysis_reasons?.join('; ')}
            >
              {t(`analysisStatus.${selectedNode.analysis_status}`)}
            </span>
          </div>
        )}
        {selectedNode.file_path && (selectedNode.type === 'entity' || selectedNode.type === 'code_file') && (
          selectedNode.type === 'code_file' ? (
            <div className="flex min-w-0 items-baseline gap-2">
              <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.fileLabel')}</span>
              <span
                className={cn('min-w-0 flex-1 truncate text-[0.625rem] font-mono leading-snug', textMain)}
                title={selectedNode.file_path}
              >
                {selectedNode.file_path}
              </span>
            </div>
          ) : (
            <div className="flex items-baseline gap-2">
              <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.fileLabel')}</span>
              <span className={cn('text-[0.625rem] font-mono break-all leading-snug', textMain)}>
                {selectedNode.file_path}{selectedNode.start_line ? `:${selectedNode.start_line}` : ''}
              </span>
            </div>
          )
        )}
        {(selectedNode.member_group_label ?? selectedNode.group_parent_label) && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.memberGroupLabel')}</span>
            <span className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>
              {selectedNode.member_group_label ?? selectedNode.group_parent_label}
            </span>
          </div>
        )}
        {selectedNode.source_type && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.sourceLabel')}</span>
            <span className={cn('inline-flex items-center gap-1 text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>
              <SourceIcon type={String(selectedNode.source_type)} className="w-3 h-3" />
              {selectedNode.source_type}
            </span>
          </div>
        )}
        {selectedNode.resource_type && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.resourceLabel')}</span>
            <span className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>
              {t(`knowledgeGraphView.resourceTypes.${selectedNode.resource_type}`)}
            </span>
          </div>
        )}
        {selectedNode.type === 'external' && (
          <div className="flex items-baseline gap-2">
            <span className={cn('text-[0.625rem] w-14 shrink-0', textMuted)}>{t('knowledgeGraphView.statusLabel')}</span>
            <span className="text-[0.625rem] px-1.5 py-0.5 rounded bg-ds-zinc-500/15 text-ds-zinc-400 border border-ds-zinc-500/25">
              {t('knowledgeGraphView.notFoundInProject')}
            </span>
          </div>
        )}
      </div>
  );
}

/** Inspektor der gewählten Kante: Art, Richtung, Endpunkte, Kontext und Sprünge zu Code- bzw. Dokumentstelle. */
export function GraphEdgeDetails({ selectedEdge, edgeSrc, edgeTgt, isDark, tokens, navigateInspector, onFileSelect }: {
  selectedEdge: GraphEdge;
  edgeSrc: GraphNode | undefined;
  edgeTgt: GraphNode | undefined;
  isDark: boolean;
  tokens: GraphThemeTokens;
  navigateInspector: (target: InspectorTarget) => void;
  onFileSelect?: FileSelect;
}) {
  const { t } = useLanguage();
  const { textMain, textMuted, badge, connRow } = tokens;
  const selectedEdgeLocation = selectedEdge.document_section
      || (selectedEdge.document_page != null ? t('knowledgeGraphView.pageValue', { page: selectedEdge.document_page }) : null)
      || (selectedEdge.document_start_line != null
        ? t('knowledgeGraphView.lineValue', {
            start: selectedEdge.document_start_line,
            end: selectedEdge.document_end_line ?? selectedEdge.document_start_line,
          })
        : null)
      || selectedEdge.document_url_anchor;
  return (
    <div className="px-3 py-3 space-y-4 flex-1">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="w-5 shrink-0" style={{ height: 2, background: getGraphEdgeColor(graphEdgeType(selectedEdge)), display: 'inline-block', borderRadius: 1 }} />
        <span className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>
          {getEdgeTypeLabel(graphEdgeType(selectedEdge), t)}
        </span>
        {graphEdgeDirection(selectedEdge) !== 'directed' && (
          <span className={cn('text-[0.625rem] px-1.5 py-0.5 rounded', badge)}>
            {t(EDGE_DIRECTION_TAXONOMY[graphEdgeDirection(selectedEdge)].labelKey)}
          </span>
        )}
        {selectedEdge.score !== null && (
          <span className="text-[0.625rem] font-mono text-ds-emerald-500">
            {Math.round((selectedEdge.score ?? 0) * 100)}%
          </span>
        )}
      </div>

      {edgeSrc && (
        <div>
          <p className={cn('text-[0.625rem] mb-1', textMuted)}>{t('knowledgeGraphView.fromLabel')}</p>
          <button onClick={() => navigateInspector({ nodeId: edgeSrc.id, edgeId: null })}
            className={cn('w-full text-left flex items-center gap-2 px-1.5 py-1 rounded text-xs transition-colors', connRow)}>
            <KnowledgeNodeIcon node={edgeSrc} className="w-3 h-3 shrink-0 text-ds-indigo-400" />
            <span className={cn('min-w-0 font-medium truncate', textMain)}>{getNodeDisplayLabel(edgeSrc)}</span>
          </button>
        </div>
      )}

      {edgeTgt && (
        <div>
          <p className={cn('text-[0.625rem] mb-1', textMuted)}>{t('knowledgeGraphView.toLabel')}</p>
          <button onClick={() => navigateInspector({ nodeId: edgeTgt.id, edgeId: null })}
            className={cn('w-full text-left flex items-center gap-2 px-1.5 py-1 rounded text-xs transition-colors', connRow)}>
            <KnowledgeNodeIcon node={edgeTgt} className="w-3 h-3 shrink-0 text-ds-indigo-400" />
            <span className={cn('min-w-0 font-medium truncate', textMain)}>{getNodeDisplayLabel(edgeTgt)}</span>
          </button>
        </div>
      )}

      {selectedEdge.context && (
        <div className={cn('box-border min-w-0 w-full max-w-full whitespace-pre-wrap break-words [overflow-wrap:anywhere] p-2 rounded text-[0.625rem] leading-relaxed', isDark ? 'bg-ds-zinc-800 text-ds-zinc-300' : 'bg-ds-zinc-50 text-ds-zinc-600')}>
          {selectedEdge.context}
        </div>
      )}

      {selectedEdgeLocation && (
        <div className="space-y-1">
          <p className={cn('text-[0.625rem]', textMuted)}>{t('knowledgeGraphView.documentLocationLabel')}</p>
          <p className={cn('text-[0.625rem] font-mono break-words', textMain)}>{selectedEdgeLocation}</p>
        </div>
      )}

      {selectedEdge.code_file_path && edgeTgt && onFileSelect && (
        <button
          onClick={() => onFileSelect(
            selectedEdge.code_file_path!,
            selectedEdge.code_start_line ?? null,
            edgeTgt.source_id ?? null,
          )}
          className="flex items-center gap-1.5 text-[0.6875rem] text-ds-indigo-400 hover:text-ds-indigo-300 transition-colors">
          <ExternalLink className="w-3 h-3" />
          {t('knowledgeGraphView.openCodeEvidence')}
        </button>
      )}

      {selectedEdge.relation_type === 'documented' && edgeTgt && onFileSelect && (
        <button
          onClick={() => {
            let path = selectedEdge.document_file_path || selectedEdge.document_url || edgeTgt.url || edgeTgt.label;
            if (selectedEdge.document_url_anchor && !path.includes('#')) {
              path = `${path}#${selectedEdge.document_url_anchor}`;
            }
            onFileSelect(path, selectedEdge.document_start_line ?? null, selectedEdge.document_source_id ?? edgeTgt.source_id ?? null);
          }}
          className="flex items-center gap-1.5 text-[0.6875rem] text-ds-indigo-400 hover:text-ds-indigo-300 transition-colors">
          <ExternalLink className="w-3 h-3" />
          {t('knowledgeGraphView.openDocumentLocation')}
        </button>
      )}
    </div>
  );
}
