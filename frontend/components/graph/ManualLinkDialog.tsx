import { Check, Search, X } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { createPortal } from 'react-dom';

import { api, API_URL } from '@/app/services/api';
import { KnowledgeNodeIcon } from '@/components/KnowledgeNodeIcon';
import { EDGE_DIRECTION_TAXONOMY, type GraphEdgeDirection } from '@/lib/graphTaxonomy';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import type { GraphEdge, GraphNode } from '@/lib/knowledgeGraphTypes';
import { cn } from '@/lib/utils';
import type { GraphThemeTokens } from './graphThemeTokens';

/** Zustand des Dialogs „Verknüpfung anlegen“: den gewählten Knoten mit einem anderen geladenen Knoten verbinden. */
export function useManualLinkPicker(
  selectedNodeId: string | null,
  setRawEdges: Dispatch<SetStateAction<GraphEdge[]>>,
) {
  const { t } = useLanguage();
  const [isLinkPickerOpen, setIsLinkPickerOpen] = useState(false);
  const [linkPickerQuery, setLinkPickerQuery] = useState('');
  const [linkPickerTargetId, setLinkPickerTargetId] = useState<string | null>(null);
  const [linkDescription, setLinkDescription] = useState('');
  const [manualLinkDirection, setManualLinkDirection] = useState<GraphEdgeDirection>('undirected');
  const [isCreatingLink, setIsCreatingLink] = useState(false);
  const [linkCreateError, setLinkCreateError] = useState<string | null>(null);

  const closeLinkPicker = useCallback(() => {
    setIsLinkPickerOpen(false);
    setLinkPickerTargetId(null);
    setLinkDescription('');
    setLinkCreateError(null);
  }, []);

  useEffect(() => {
    if (!isLinkPickerOpen) return;
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') closeLinkPicker(); };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isLinkPickerOpen, closeLinkPicker]);

  const createManualLink = useCallback(async (sourceNode: GraphNode, targetNode: GraphNode) => {
    /** Connects two currently-loaded nodes via a manual KnowledgeLink (see backend/api/knowledge_links.py). */
    if (!sourceNode || !targetNode || sourceNode.id === targetNode.id) return;
    const sideFromNode = (n: GraphNode) => {
      if (n.type === 'entity' || n.type === 'code_file') {
        const numId = n.type === 'entity'
          ? parseInt(n.id.slice('entity:'.length), 10)
          : n.entity_ids?.[0];
        return { type: 'entity', entity_id: Number.isNaN(numId) ? null : numId, title: n.label, url: n.url ?? null, source_type: n.entity_type ?? null };
      }
      return { type: 'document', entity_id: null, title: n.label, url: n.url ?? null, source_type: n.source_type ?? null };
    };
    const a = sideFromNode(sourceNode);
    const b = sideFromNode(targetNode);
    setIsCreatingLink(true);
    setLinkCreateError(null);
    try {
      const res = await api.fetch(`${API_URL}/knowledge-links`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_a_type: a.type, source_a_entity_id: a.entity_id, source_a_title: a.title, source_a_url: a.url, source_a_source_type: a.source_type,
          source_b_type: b.type, source_b_entity_id: b.entity_id, source_b_title: b.title, source_b_url: b.url, source_b_source_type: b.source_type,
          link_type: 'manual', direction: manualLinkDirection, status: 'approved',
          context: linkDescription.trim() || null,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setRawEdges(prev => [...prev, {
        id: `kl:${data.id}`,
        source: sourceNode.id,
        target: targetNode.id,
        link_type: 'manual',
        direction: manualLinkDirection,
        score: null,
        context: linkDescription.trim() || null,
      }]);
      setIsLinkPickerOpen(false);
      setLinkPickerQuery('');
      setLinkPickerTargetId(null);
      setLinkDescription('');
      setManualLinkDirection('undirected');
    } catch (e) {
      console.error('[KnowledgeGraph] manual link creation failed', e);
      setLinkCreateError(t('knowledgeGraphView.createLinkError'));
    } finally {
      setIsCreatingLink(false);
    }
  }, [t, manualLinkDirection, linkDescription, setRawEdges]);

  // Reset the link-creation picker whenever the selection changes so it doesn't
  // linger open/stale against a now-different node. Done during render
  // (guarded by a state comparison) rather than in an effect, since these are
  // otherwise user-controlled (see the picker's own buttons below).
  const [prevSelectedNodeIdForPicker, setPrevSelectedNodeIdForPicker] = useState(selectedNodeId);
  if (selectedNodeId !== prevSelectedNodeIdForPicker) {
    setPrevSelectedNodeIdForPicker(selectedNodeId);
    setIsLinkPickerOpen(false);
    setLinkPickerQuery('');
    setLinkPickerTargetId(null);
    setLinkDescription('');
    setLinkCreateError(null);
  }

  return {
    isLinkPickerOpen, setIsLinkPickerOpen,
    linkPickerQuery, setLinkPickerQuery,
    linkPickerTargetId, setLinkPickerTargetId,
    linkDescription, setLinkDescription,
    manualLinkDirection, setManualLinkDirection,
    isCreatingLink,
    linkCreateError, setLinkCreateError,
    closeLinkPicker,
    createManualLink,
  };
}

export function ManualLinkDialog({ picker, selectedNode, rawNodes, isDark, tokens }: {
  picker: ReturnType<typeof useManualLinkPicker>;
  selectedNode: GraphNode;
  rawNodes: GraphNode[];
  isDark: boolean;
  tokens: GraphThemeTokens;
}) {
  const { t } = useLanguage();
  const { border, textMain, textMuted, chipBase, connRow } = tokens;
  const {
    isLinkPickerOpen,
    linkPickerQuery, setLinkPickerQuery,
    linkPickerTargetId, setLinkPickerTargetId,
    linkDescription, setLinkDescription,
    manualLinkDirection, setManualLinkDirection,
    isCreatingLink,
    linkCreateError,
    closeLinkPicker,
    createManualLink,
  } = picker;
  const linkPickerCandidates = useMemo(() => {
    if (!selectedNode) return [];
    const q = linkPickerQuery.trim().toLowerCase();
    return rawNodes
      .filter(n => n.id !== selectedNode.id)
      .filter(n => !q || n.label.toLowerCase().includes(q))
      .slice(0, 30);
  }, [rawNodes, selectedNode, linkPickerQuery]);

  return (
    <>
      {isLinkPickerOpen && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[110] flex items-center justify-center bg-ds-black/70 p-4 backdrop-blur-sm"
          onMouseDown={(event) => { if (event.target === event.currentTarget) closeLinkPicker(); }}
        >
        <div
          role="dialog"
          aria-modal="true"
          aria-label={t('knowledgeGraphView.createLink')}
          className={cn('flex max-h-[85vh] w-full max-w-lg flex-col gap-3 rounded-lg border p-5 shadow-2xl', border, isDark ? 'bg-ds-zinc-900 text-ds-zinc-200' : 'bg-ds-white text-ds-zinc-800')}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-sm font-semibold">{t('knowledgeGraphView.createLink')}</div>
              <div className={cn('truncate text-xs', textMuted)}>{selectedNode.label}</div>
            </div>
            <button onClick={closeLinkPicker} aria-label={t('knowledgeGraphView.createLinkCancel')} className={cn('shrink-0 rounded p-1 transition-colors', textMuted, 'hover:text-ds-zinc-400')}>
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className={cn('flex items-center gap-2 rounded border px-2.5 py-2', border, isDark ? 'bg-ds-zinc-950' : 'bg-ds-zinc-50')}>
            <Search className="w-3.5 h-3.5 shrink-0 text-ds-zinc-500" />
            <input
              autoFocus
              value={linkPickerQuery}
              onChange={e => { setLinkPickerQuery(e.target.value); setLinkPickerTargetId(null); }}
              placeholder={t('knowledgeGraphView.createLinkTargetPlaceholder')}
              className={cn('w-full bg-transparent text-xs outline-none', textMain)}
            />
          </div>
          <div className="min-h-32 max-h-72 flex-1 overflow-y-auto space-y-0.5">
            {linkPickerCandidates.map(n => (
              <button key={n.id}
                onClick={() => setLinkPickerTargetId(n.id)}
                className={cn('w-full text-left flex items-center gap-2 px-2 py-1.5 rounded text-xs transition-colors',
                  linkPickerTargetId === n.id ? (isDark ? 'bg-ds-indigo-500/20' : 'bg-ds-indigo-100') : connRow)}>
                <KnowledgeNodeIcon node={n} className="w-3 h-3 shrink-0 text-ds-indigo-400" />
                <span className={cn('truncate', textMain)}>{n.label}</span>
                {linkPickerTargetId === n.id && <Check className="w-3 h-3 shrink-0 text-ds-indigo-400 ml-auto" />}
              </button>
            ))}
            {linkPickerCandidates.length === 0 && (
              <p className={cn('text-xs px-2 py-1.5', textMuted)}>{t('knowledgeGraphView.createLinkNoMatches')}</p>
            )}
          </div>
          <div className="flex items-center gap-2">
            <label htmlFor="manual-link-direction" className={cn('text-[0.625rem] shrink-0', textMuted)}>
              {t('knowledgeGraphView.createLinkDirectionLabel')}
            </label>
            <select
              id="manual-link-direction"
              value={manualLinkDirection}
              onChange={event => setManualLinkDirection(event.target.value as GraphEdgeDirection)}
              className={cn('min-w-0 flex-1 rounded border px-1.5 py-1 text-[0.625rem]', chipBase, isDark ? 'bg-ds-zinc-900 text-ds-zinc-200' : 'bg-ds-white text-ds-zinc-700')}>
              <option value="undirected">{t(EDGE_DIRECTION_TAXONOMY.undirected.labelKey)}</option>
              <option value="directed">{t(EDGE_DIRECTION_TAXONOMY.directed.labelKey)}</option>
              <option value="bidirectional">{t(EDGE_DIRECTION_TAXONOMY.bidirectional.labelKey)}</option>
            </select>
          </div>
          <div className="space-y-1">
            <label htmlFor="manual-link-description" className={cn('text-xs', textMuted)}>
              {t('knowledgeGraphView.createLinkDescriptionLabel')}
            </label>
            <textarea
              id="manual-link-description"
              value={linkDescription}
              onChange={event => setLinkDescription(event.target.value)}
              rows={3}
              maxLength={1000}
              placeholder={t('knowledgeGraphView.createLinkDescriptionPlaceholder')}
              className={cn('w-full resize-y rounded border px-2.5 py-2 text-xs outline-none', chipBase, isDark ? 'bg-ds-zinc-950 text-ds-zinc-200 placeholder:text-ds-zinc-500' : 'bg-ds-white text-ds-zinc-700 placeholder:text-ds-zinc-400')}
            />
          </div>
          {linkCreateError && <p className="text-xs text-ds-red-400">{linkCreateError}</p>}
          <div className="flex items-center gap-2 justify-end">
            <button onClick={closeLinkPicker}
              className={cn('text-xs px-3 py-1.5 rounded transition-colors', textMuted, 'hover:text-ds-zinc-400')}>
              {t('knowledgeGraphView.createLinkCancel')}
            </button>
            <button
              disabled={!linkPickerTargetId || isCreatingLink}
              onClick={() => {
                const target = rawNodes.find(n => n.id === linkPickerTargetId);
                if (target) createManualLink(selectedNode, target);
              }}
              className={cn('text-xs px-3 py-1.5 rounded font-medium transition-colors',
                !linkPickerTargetId || isCreatingLink ? 'opacity-40 cursor-not-allowed bg-ds-indigo-500/40 text-ds-white' : 'bg-ds-indigo-500 hover:bg-ds-indigo-400 text-ds-white')}>
              {isCreatingLink ? t('knowledgeGraphView.createLinkSaving') : t('knowledgeGraphView.createLinkConfirm')}
            </button>
          </div>
        </div>
        </div>,
        document.body
      )}
    </>
  );
}
