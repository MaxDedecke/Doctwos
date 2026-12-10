import type { CodeEntity, FileReference, Project, WorkspaceDocument } from '@/types/domain';
import { ExternalLink, Layers, Link2, Loader2, X } from 'lucide-react';
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import { api } from '@/app/services/api';
import { KnowledgeNodeIcon } from '@/components/KnowledgeNodeIcon';
import type { useEntityNeighbors } from '@/hooks/useEntityNeighbors';
import { REFERENCE_PAGE_SIZE, usePagedReferenceList } from '@/hooks/usePagedReferenceList';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { isWebSourceType } from '@/lib/webSources';

type PagedReferenceList = ReturnType<typeof usePagedReferenceList>;

/**
 * Lage und Inhalt des Referenzen-Menüs: als Klappmenü am Knopf oder als Dialog, dazu der angeklickte
 * Eintrag mit seinen eigenen Referenzen.
 */
export function useReferencesMenu(isReferencesDropdownOpen: boolean, selectedProject: Project | null) {
  const [isReferencesModalMode, setIsReferencesModalMode] = useState<boolean>(false);
  const referencesButtonRef = useRef<HTMLButtonElement | null>(null);
  const referencesPanelRef = useRef<HTMLDivElement | null>(null);
  const [referencesMenuPosition, setReferencesMenuPosition] = useState<React.CSSProperties>({});
  const updateReferencesMenuPosition = React.useCallback((modal = false) => {
    if (typeof window === 'undefined') return;
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const button = referencesButtonRef.current?.getBoundingClientRect();
    const panel = referencesPanelRef.current?.getBoundingClientRect();
    if (!button || !panel) return;
    if (!window.matchMedia('(min-width: 640px)').matches) {
      setReferencesMenuPosition({ position: 'fixed', zIndex: 1000, left: '5vw', top: '10vh', width: '90vw', height: '80vh' });
      return;
    }
    if (modal) {
      const width = Math.min(viewportWidth - 32, viewportWidth * 0.7);
      const height = Math.min(viewportHeight - 32, viewportHeight * 0.85);
      setReferencesMenuPosition({ position: 'fixed', zIndex: 1000, left: (viewportWidth - width) / 2, top: (viewportHeight - height) / 2, width, height });
      return;
    }
    const width = Math.max(180, Math.min(384, panel.width - 16, viewportWidth - 32));
    const left = Math.max(16, Math.min(button.right - width, viewportWidth - width - 16));
    const below = viewportHeight - button.bottom - 16;
    const above = button.top - 16;
    const openAbove = below < 260 && above > below;
    const height = Math.max(120, Math.min(450, (openAbove ? above : below) - 8));
    const top = openAbove ? Math.max(8, button.top - height - 8) : button.bottom + 8;
    setReferencesMenuPosition({ position: 'fixed', zIndex: 1000, left, top, width, height });
  }, []);
  const [focusedRefNode, setFocusedRefNode] = useState<FileReference | null>(null);
  // Referenzen des angeklickten Eintrags (Dialog) und der Datei (Dokument-Tab): seitenweise, nie automatisch nachgeladen.
  const focusRefs = usePagedReferenceList();
  const focusedRefReferences = focusRefs.items;
  const isLoadingFocusedRefRefs = focusRefs.isLoading;
  useEffect(() => {
    if (!isReferencesDropdownOpen) return;
    const reposition = () => updateReferencesMenuPosition(isReferencesModalMode);
    window.addEventListener('resize', reposition);
    window.addEventListener('scroll', reposition, true);
    return () => {
      window.removeEventListener('resize', reposition);
      window.removeEventListener('scroll', reposition, true);
    };
  }, [isReferencesDropdownOpen, isReferencesModalMode, updateReferencesMenuPosition]);

  const handleReferenceItemClick = async (refItem: FileReference) => {
    setFocusedRefNode(refItem);
    if (!selectedProject) return;
    const projectId = selectedProject.id;
    await focusRefs.load(async (offset, limit) => (await api.getProjectReferencesPage(projectId, refItem.file_path, { offset, limit })).data);
  };

  return {
    isReferencesModalMode,
    setIsReferencesModalMode,
    referencesButtonRef,
    referencesPanelRef,
    referencesMenuPosition,
    updateReferencesMenuPosition,
    focusedRefNode,
    setFocusedRefNode,
    focusRefs,
    focusedRefReferences,
    isLoadingFocusedRefRefs,
    handleReferenceItemClick,
  };
}

/** Knopf „Referenzen“ mit Zähler und das zugehörige Menü (Nachbarn im Code-Tab, Dateireferenzen im Dokument-Tab). */
export function ReferencesDropdown({
  theme,
  activeRightTab,
  selectedEntity,
  isReferencesDropdownOpen,
  setIsReferencesDropdownOpen,
  menu,
  neighbors,
  fileReferences,
  isLoadingReferences,
  docRefs,
  handleFileSelect,
  handleEntitySelectAndOpen,
  onDocFocus,
}: {
  theme: string;
  activeRightTab: 'code' | 'doc' | 'weborigin' | 'graph';
  selectedEntity: CodeEntity | null;
  isReferencesDropdownOpen: boolean;
  setIsReferencesDropdownOpen: (open: boolean) => void;
  menu: ReturnType<typeof useReferencesMenu>;
  neighbors: ReturnType<typeof useEntityNeighbors>;
  /** Vom Elternbauteil gelieferte, vollständige Liste; sonst gilt die seitenweise geladene `docRefs`. */
  fileReferences?: FileReference[];
  isLoadingReferences?: boolean;
  docRefs: PagedReferenceList;
  handleFileSelect: (path: string, line?: number | null, sourceId?: number | string | null, openIfMissing?: boolean, focusedEntity?: CodeEntity | null) => Promise<void>;
  handleEntitySelectAndOpen?: (ent: CodeEntity) => Promise<void> | void;
  onDocFocus?: (filePath: string, sourceId: number | string | null, locator?: Partial<WorkspaceDocument>) => void;
}) {
  const { t } = useLanguage();
  const {
    isReferencesModalMode,
    setIsReferencesModalMode,
    referencesButtonRef,
    referencesMenuPosition,
    updateReferencesMenuPosition,
    focusedRefNode,
    setFocusedRefNode,
    focusRefs,
    focusedRefReferences,
    isLoadingFocusedRefRefs,
    handleReferenceItemClick,
  } = menu;
  const { entityNeighborGroups, entityNeighborPage, loadingNeighborGroup, isLoadingEntityNeighbors, loadMoreNeighbors } = neighbors;
    const referencesToUse = fileReferences !== undefined ? fileReferences : docRefs.items;
    const isLoadingRefsToUse = isLoadingReferences !== undefined ? isLoadingReferences : docRefs.isLoading;
    // Nur die selbst geladene Liste ist seitenweise; eine vom Elternbauteil gelieferte Liste ist vollständig.
    const docRefsHaveMore = fileReferences === undefined && docRefs.hasMore;
    const docRefsTotal = fileReferences !== undefined ? fileReferences.length : docRefs.total;
    // Die Dropdown-Liste zeigt im Code-Tab entityNeighborGroups (pro Fokusobjekt),
    // nicht referencesToUse (das ist nur der Inhalt des Doc-Tabs) — das Badge muss
    // dieselbe Quelle zählen, sonst bleibt die Ziffer beim Wechsel des im Code
    // angeklickten Objekts auf dem Dateistand stehen.
    // Bei seitenweise geladenen Listen zählt die Gesamtzahl vom Server; ist sie unbekannt (Dokument-Gruppe)
    // und es folgen weitere Einträge, wird die geladene Zahl mit "+" gekennzeichnet.
    const neighborBadge = Object.entries(entityNeighborGroups).reduce(
      (acc, [group, items]) => {
        const info = entityNeighborPage[group];
        return {
          count: acc.count + Math.max(items.length, info?.total ?? 0),
          approximate: acc.approximate || Boolean(info?.has_more && info.total === null),
        };
      },
      { count: 0, approximate: false },
    );
    const referenceBadgeCount = activeRightTab === 'code' ? neighborBadge.count : Math.max(referencesToUse.length, docRefsTotal);
    const referenceBadgeApproximate = activeRightTab === 'code' && neighborBadge.approximate;
    const referenceBadgeText = `${referenceBadgeCount}${referenceBadgeApproximate ? '+' : ''}`;

    const neighborGroupLabels: Record<string, string> = {
      'CALL:in': t('splitPane.neighborGroupLabels.callIn'),
      'CALL:out': t('splitPane.neighborGroupLabels.callOut'),
      'COPY:out': t('splitPane.neighborGroupLabels.copyOut'),
      'COPY:in': t('splitPane.neighborGroupLabels.copyIn'),
      'READS:out': t('splitPane.neighborGroupLabels.readsOut'),
      'WRITES:out': t('splitPane.neighborGroupLabels.writesOut'),
      'PERFORM:out': t('splitPane.neighborGroupLabels.performOut'),
      'PERFORM:in': t('splitPane.neighborGroupLabels.performIn'),
      'GOTO:out': t('splitPane.neighborGroupLabels.gotoOut'),
      'USES:out': t('splitPane.neighborGroupLabels.usesOut'),
      'USES:in': t('splitPane.neighborGroupLabels.usesIn'),
      'DOC:out': t('splitPane.neighborGroupLabels.docOut'),
      'CALLS:in': t('splitPane.neighborGroupLabels.callsIn'),
      'CALLS:out': t('splitPane.neighborGroupLabels.callsOut'),
      'INSTANTIATES:in': t('splitPane.neighborGroupLabels.instantiatesIn'),
      'INSTANTIATES:out': t('splitPane.neighborGroupLabels.instantiatesOut'),
      'EXTENDS:in': t('splitPane.neighborGroupLabels.extendsIn'),
      'EXTENDS:out': t('splitPane.neighborGroupLabels.extendsOut'),
      'IMPLEMENTS:in': t('splitPane.neighborGroupLabels.implementsIn'),
      'IMPLEMENTS:out': t('splitPane.neighborGroupLabels.implementsOut'),
      'USES_TYPE:in': t('splitPane.neighborGroupLabels.usesTypeIn'),
      'USES_TYPE:out': t('splitPane.neighborGroupLabels.usesTypeOut'),
      'CONTAINS:in': t('splitPane.neighborGroupLabels.containsIn'),
      'DOCUMENTS:in': t('splitPane.neighborGroupLabels.documentsIn'),
      'DOCUMENTS:out': t('splitPane.neighborGroupLabels.documentsOut'),
      'INCLUDES:in': t('splitPane.neighborGroupLabels.includesIn'),
      'INCLUDES:out': t('splitPane.neighborGroupLabels.includesOut'),
    };

  return (
        <div className="relative shrink-0">
          {(activeRightTab === 'code' || activeRightTab === 'doc') && (
            <button
              ref={referencesButtonRef}
              type="button"
              onClick={() => {
                if (!isReferencesDropdownOpen) {
                  setIsReferencesModalMode(false);
                  updateReferencesMenuPosition(false);
                }
                setIsReferencesDropdownOpen(!isReferencesDropdownOpen);
              }}
              className={cn(
                "inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-md border px-1.5 transition-colors duration-150 cursor-pointer",
                isReferencesDropdownOpen
                  ? "bg-ds-indigo-500/10 border-ds-indigo-500/30 text-ds-indigo-400 hover:bg-ds-indigo-500/20"
                  : (theme === 'dark'
                      ? "bg-transparent border-ds-zinc-800 text-ds-zinc-500 hover:text-ds-zinc-300 hover:border-ds-zinc-700"
                      : "bg-transparent border-ds-zinc-200 text-ds-zinc-405 hover:text-ds-zinc-700 hover:border-ds-zinc-300")
              )}
              title={t('splitPane.referencesPanelTitle')}
              aria-label={referenceBadgeCount > 0 ? `${t('splitPane.references')} (${referenceBadgeText})` : t('splitPane.references')}
              aria-expanded={isReferencesDropdownOpen}
            >
              <Link2 className="h-3.5 w-3.5 text-ds-indigo-400" />
              {referenceBadgeCount > 0 && (
                <span
                  data-testid="references-count"
                  className={cn(
                    "px-1 py-0.5 text-[0.5625rem] font-bold rounded-sm leading-none",
                    theme === 'dark' ? "bg-ds-indigo-500/20 text-ds-indigo-300" : "bg-ds-indigo-100 text-ds-indigo-700"
                  )}
                >
                  {referenceBadgeText}
                </span>
              )}
            </button>
          )}

          {isReferencesDropdownOpen && (
            <>
              {/* Mobile Backdrop/Overlay & Desktop Modal Backdrop */}
              {typeof document !== 'undefined' && createPortal(
                <div
                  className={cn("fixed inset-0 bg-ds-black/60 backdrop-blur-sm z-[999]", !isReferencesModalMode && "sm:hidden")}
                  onClick={() => {
                    setIsReferencesDropdownOpen(false);
                    setIsReferencesModalMode(false);
                  }}
                />,
                document.body,
              )}

              {typeof document !== 'undefined' && createPortal(
              <div
                style={referencesMenuPosition}
                className={cn(
                  "min-h-0 max-w-[calc(100vw-2rem)] overflow-hidden rounded-lg border shadow-2xl flex flex-col",
                  theme === 'dark'
                    ? "bg-ds-zinc-950 border-ds-zinc-800 text-ds-zinc-300 shadow-ds-black/80"
                    : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800 shadow-ds-zinc-200"
              )}>
              {/* Header */}
              <div className={cn(
                "px-4 py-3 border-b text-[0.625rem] font-bold uppercase tracking-wider shrink-0 flex items-center justify-between",
                theme === 'dark' ? "border-ds-zinc-800 text-ds-zinc-400" : "border-ds-zinc-200 text-ds-zinc-550"
              )}>
                <div className="flex items-center gap-1.5">
                  <Layers className="w-3.5 h-3.5 text-ds-indigo-500" />
                  <span>{t('splitPane.docCodeReferencesHeading')}</span>
                </div>
                <div className="flex items-center gap-2">
                  {!isReferencesModalMode && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        setIsReferencesModalMode(true);
                        updateReferencesMenuPosition(true);
                      }}
                      className="hover:text-ds-indigo-400 transition-colors hidden sm:block"
                      title={t('splitPane.openAsDialogTitle')}
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                    </button>
                  )}
                  <button
                    onClick={() => {
                      setIsReferencesDropdownOpen(false);
                      setIsReferencesModalMode(false);
                    }}
                    className="hover:text-ds-red-400 transition-colors"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {/* Unified References List */}
              <div className={cn(
                "min-h-0 flex-1 overflow-y-auto"
              )}>
                {activeRightTab === 'code' && !selectedEntity ? (
                  <div className="p-8 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                    <Layers className="w-8 h-8 text-ds-zinc-650 opacity-50" />
                    <span>{t('splitPane.noParsedFocusObject')}</span>
                  </div>
                ) : activeRightTab === 'code' && isLoadingEntityNeighbors ? (
                  <div className="p-8 flex flex-col items-center justify-center gap-2.5 text-xs text-ds-zinc-500">
                    <Loader2 className="w-5 h-5 animate-spin text-ds-indigo-500" />
                    <span>{t('splitPane.loadingReferences')}</span>
                  </div>
                ) : activeRightTab === 'code' ? (
                  Object.keys(entityNeighborGroups).length === 0 ? (
                    <div className="p-8 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                      <Layers className="w-8 h-8 text-ds-zinc-650 opacity-50" />
                      <span>{t('splitPane.noDirectReferencesFor', { name: selectedEntity?.name || '' })}</span>
                    </div>
                  ) : (
                    <div className="py-2">
                      {Object.entries(entityNeighborGroups).map(([group, neighbors]) => (
                        <section key={group} aria-labelledby={`neighbor-group-${group}`}>
                          <h3
                            id={`neighbor-group-${group}`}
                            className="px-4 pt-3 pb-1 text-[0.625rem] font-bold uppercase tracking-wider text-ds-zinc-500"
                          >
                            {neighborGroupLabels[group] || group.replace(':', ' · ')}
                          </h3>
                          {neighbors.map((neighbor) => {
                            const entity = neighbor.entity;
                            const document = neighbor.document;
                            const reference = neighbor.reference;
                            const externalMeta = neighbor.meta?.external;
                            const externalCategory = externalMeta && typeof externalMeta === 'object' ? String((externalMeta as { category?: unknown }).category ?? '') : '';
                            const canOpenTarget = !!entity || !!document?.file_path || !!document?.url;
                            const openNeighbor = () => {
                              if (entity) {
                                if (handleEntitySelectAndOpen) {
                                  handleEntitySelectAndOpen(entity);
                                } else {
                                  handleFileSelect(entity.file_path, entity.start_line, entity.source_id);
                                }
                              } else if (document?.file_path || document?.url) {
                                // This panel is pinned to the code/doc view (activeRightTab is a fixed
                                // prop here, see page.tsx renderPanel) — routing a document through the
                                // generic handleFileSelect would also null out the global selectedEntity,
                                // which every open callgraph panel unconditionally mirrors (see page.tsx's
                                // unfrozen-panel sync) and would blank to "Bitte zuerst fokussieren".
                                // onDocFocus opens/targets a 'doc' panel without touching it. This is the
                                // last caller of that path -- the Graph View decides its target view once,
                                // inside handlePanelFileSelect (O-091), and no longer routes here.
                                if (onDocFocus && document.source_id) {
                                  const sourceType = document.source_type?.toLowerCase();
                                  const isWebOrigin = isWebSourceType(sourceType);
                                  const documentPath = document.file_path || document.url || '';
                                  const viewerPath = isWebOrigin && document.url
                                    ? document.url
                                    : documentPath;
                                  onDocFocus(viewerPath, document.source_id, {
                                    chunkId: document.chunk_id ?? undefined,
                                    excerpt: document.excerpt || undefined,
                                    page: document.page,
                                    section: document.section,
                                    startLine: document.start_line,
                                    endLine: document.end_line,
                                    url: document.url,
                                    urlAnchor: document.url_anchor,
                                    sourceRevision: document.source_revision,
                                    locatorPrecision: document.locator_precision,
                                    type: document.source_type,
                                    isWebOrigin,
                                  });
                                } else {
                                  handleFileSelect(document.file_path || document.url || '', null, document.source_id || selectedEntity?.source_id);
                                }
                              }
                              setIsReferencesDropdownOpen(false);
                            };
                            return (
                              <div
                                key={neighbor.edge_id}
                                className="w-full flex items-stretch"
                              >
                                <button
                                  className={cn(
                                    "min-w-0 flex-1 px-4 py-2.5 text-left flex items-center gap-2 transition-colors",
                                    theme === 'dark' ? "hover:bg-ds-zinc-900/60" : "hover:bg-ds-zinc-50"
                                  )}
                                  disabled={!canOpenTarget}
                                  onClick={openNeighbor}
                                >
                                <KnowledgeNodeIcon
                                  node={document
                                    ? { type: 'document', source_type: document.source_type }
                                    : { type: 'entity' }}
                                  className={cn('w-4 h-4 shrink-0', document ? 'text-ds-emerald-400' : 'text-ds-indigo-400')}
                                />
                                <span className="min-w-0 flex-1">
                                  <span className="block truncate text-xs font-semibold font-mono">
                                    {entity?.name || document?.title || neighbor.dst_name}
                                  </span>
                                  <span className="block truncate text-[0.625rem] text-ds-zinc-500 font-mono">
                                    {entity?.file_path || document?.file_path || document?.url || document?.source_type || (externalCategory ? t('splitPane.externalLabel', { category: externalCategory }) : t('splitPane.unresolvedLabel'))}
                                  </span>
                                </span>
                                {document?.section && (
                                  <span className="max-w-28 truncate text-[0.5625rem] text-ds-zinc-500 font-mono" title={document.section}>
                                    {document.section}
                                  </span>
                                )}
                                {document?.page != null && (
                                  <span className="text-[0.5625rem] text-ds-zinc-500 font-mono">S.{document.page}</span>
                                )}
                                {entity?.start_line && (
                                  <span className="text-[0.5625rem] text-ds-zinc-500 font-mono">L{entity.start_line}</span>
                                )}
                                </button>
                                {reference?.file_path && reference.start_line != null && (
                                  <button
                                    type="button"
                                    className={cn(
                                      "shrink-0 px-2 text-[0.5625rem] font-mono transition-colors",
                                      theme === 'dark'
                                        ? "text-ds-zinc-500 hover:bg-ds-zinc-900/80 hover:text-ds-indigo-300"
                                        : "text-ds-zinc-500 hover:bg-ds-zinc-100 hover:text-ds-indigo-600"
                                    )}
                                    title={t('splitPane.openReferenceAtLine', {
                                      file: reference.file_path,
                                      line: reference.start_line,
                                    })}
                                    aria-label={t('splitPane.openReferenceAtLine', {
                                      file: reference.file_path,
                                      line: reference.start_line,
                                    })}
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      handleFileSelect(
                                        reference.file_path!,
                                        reference.start_line,
                                        reference.source_id,
                                      );
                                      setIsReferencesDropdownOpen(false);
                                    }}
                                  >
                                    ↗ L{reference.start_line}
                                  </button>
                                )}
                              </div>
                            );
                          })}
                          {entityNeighborPage[group]?.has_more && (
                            <LoadMoreButton
                              testId={`neighbors-more-${group}`}
                              theme={theme}
                              loading={loadingNeighborGroup === group}
                              disabled={loadingNeighborGroup !== null}
                              remaining={entityNeighborPage[group].total === null ? null : Math.max(0, (entityNeighborPage[group].total as number) - neighbors.length)}
                              onClick={() => { void loadMoreNeighbors(group); }}
                            />
                          )}
                        </section>
                      ))}
                    </div>
                  )
                ) : isLoadingRefsToUse ? (
                  <div className="p-8 flex flex-col items-center justify-center gap-2.5 text-xs text-ds-zinc-500">
                    <Loader2 className="w-5 h-5 animate-spin text-ds-indigo-500" />
                    <span>{t('splitPane.searchingCodeReferences') || "Suche Referenzen..."}</span>
                  </div>
                ) : referencesToUse.length === 0 ? (
                  <div className="p-8 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                    <Layers className="w-8 h-8 text-ds-zinc-650 opacity-50" />
                    <span>{t('splitPane.noCodeReferences') || "Keine Referenzen vorhanden"}</span>
                  </div>
                ) : (
                  <div className={cn("divide-y", theme === 'dark' ? "divide-zinc-900 border-ds-zinc-900" : "divide-zinc-200")}>
                    {referencesToUse.map((ref, idx) => {
                      const isEntity = ref.node_type === 'entity';
                      const parts = (ref.file_path || "").split('/');
                      const filename = parts.pop();
                      const folderPath = parts.join('/');

                      return (
                        <button
                          key={idx}
                          id={`ref-item-${idx}`}
                          className={cn(
                            "w-full text-left px-4 py-3 text-xs flex flex-col gap-2 transition-colors cursor-pointer block",
                            theme === 'dark'
                              ? "hover:bg-ds-zinc-900/50 text-ds-zinc-300"
                              : "hover:bg-ds-zinc-50 text-ds-zinc-800"
                          )}
                          onClick={() => handleReferenceItemClick(ref)}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="flex items-center gap-2 overflow-hidden">
                              <KnowledgeNodeIcon
                                node={isEntity ? { type: 'entity' } : ref}
                                className={cn('w-4 h-4 shrink-0', isEntity ? 'text-ds-indigo-400' : 'text-ds-emerald-400')}
                              />
                              <div className="flex flex-col truncate">
                                <span className={cn(
                                  "font-semibold font-mono",
                                  theme === 'dark' ? "text-ds-zinc-200" : "text-ds-zinc-800"
                                )}>
                                  {ref.name || ref.title}
                                </span>
                                {folderPath && (
                                  <span className="text-[0.625rem] text-ds-zinc-500 font-mono truncate">
                                    {folderPath}/
                                  </span>
                                )}
                              </div>
                            </div>
                            <span className={cn(
                              "px-2 py-0.5 text-[0.5625rem] font-bold rounded font-mono shrink-0 border uppercase tracking-wider",
                              ref.line
                                ? (theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-400" : "bg-ds-zinc-100 border-ds-zinc-200 text-ds-zinc-605")
                                : (theme === 'dark' ? "bg-ds-emerald-500/10 border-ds-emerald-500/20 text-ds-emerald-400" : "bg-ds-emerald-50 border-ds-emerald-200 text-ds-emerald-700")
                            )}>
                              {ref.line ? t('splitPane.lineLabel', { line: ref.line }) : (ref.source || "Document")}
                            </span>
                          </div>

                          {ref.preview && (
                            <div className={cn(
                              "p-2 rounded-lg font-mono text-[0.625rem] border-l-2 transition-colors overflow-x-auto w-full",
                              theme === 'dark'
                                ? "bg-ds-zinc-900/80 border-ds-indigo-500 text-ds-zinc-350"
                                : "bg-ds-zinc-50 border-ds-indigo-600 text-ds-zinc-600"
                            )}>
                              <pre className="whitespace-pre overflow-x-auto select-none">
                                {ref.preview}
                              </pre>
                            </div>
                          )}
                        </button>
                      );
                    })}
                    {docRefsHaveMore && (
                      <LoadMoreButton
                        testId="references-more"
                        theme={theme}
                        loading={docRefs.isLoadingMore}
                        disabled={docRefs.isLoadingMore}
                        remaining={Math.max(0, docRefs.total - referencesToUse.length)}
                        onClick={() => { void docRefs.loadMore(); }}
                      />
                    )}
                  </div>
                )}
              </div>

              {/* Detailed Drilldown Dialog for Clicked Reference Item */}
              {focusedRefNode && (
                <div className="fixed inset-0 bg-ds-black/70 backdrop-blur-sm z-[2000] flex items-center justify-center p-4 animate-in fade-in duration-200">
                  <div className={cn(
                    "w-full max-w-3xl max-h-[80vh] rounded-lg border shadow-2xl flex flex-col overflow-hidden animate-in zoom-in-95 duration-200",
                    theme === 'dark' ? "bg-ds-zinc-950 border-ds-zinc-800 text-ds-zinc-300 shadow-ds-black" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800 shadow-ds-zinc-300"
                  )}>
                    {/* Header */}
                    <div className={cn(
                      "px-4 py-3 border-b flex items-center justify-between font-semibold shrink-0 text-sm",
                      theme === 'dark' ? "border-ds-zinc-800" : "border-ds-zinc-200"
                    )}>
                      <div className="flex items-center gap-2">
                        <Layers className="w-4 h-4 text-ds-indigo-500 animate-pulse" />
                        <span>{t('splitPane.referencesForPrefix')} <strong className="font-mono text-ds-indigo-400">{focusedRefNode.name || focusedRefNode.title}</strong></span>
                      </div>
                      <button
                        onClick={() => setFocusedRefNode(null)}
                        className="p-1 rounded-lg hover:bg-ds-zinc-800/20 text-ds-zinc-550 hover:text-ds-zinc-300 transition-colors"
                      >
                        <X className="w-4.5 h-4.5" />
                      </button>
                    </div>

                    {/* Body */}
                    <div className="flex-1 overflow-y-auto p-4 space-y-3">
                      {isLoadingFocusedRefRefs ? (
                        <div className="p-12 flex flex-col items-center justify-center gap-3 text-xs text-ds-zinc-500">
                          <Loader2 className="w-6 h-6 animate-spin text-ds-indigo-500" />
                          <span>{t('splitPane.loadingLinkedReferences')}</span>
                        </div>
                      ) : focusedRefReferences.length === 0 ? (
                        <div className="p-12 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                          <Layers className="w-8 h-8 text-ds-zinc-650 opacity-40" />
                          <span>{t('splitPane.noDirectLinksInGraph')}</span>
                        </div>
                      ) : (
                        <div className="space-y-3">
                          {focusedRefReferences.map((ref, idx) => {
                            const isEntity = ref.node_type === 'entity';

                            return (
                              <div
                                key={idx}
                                onClick={() => {
                                  if (ref.url && ref.url !== "#") {
                                    window.open(ref.url, '_blank', 'noopener,noreferrer');
                                  } else {
                                    handleFileSelect(ref.file_path, ref.line, ref.source_id);
                                  }
                                  setFocusedRefNode(null);
                                  setIsReferencesDropdownOpen(false);
                                  setIsReferencesModalMode(false);
                                }}
                                className={cn(
                                  "p-4 rounded-lg border text-xs flex flex-col gap-2 transition-all cursor-pointer hover:scale-[1.01] duration-150",
                                  theme === 'dark'
                                    ? "bg-ds-zinc-900/60 border-ds-zinc-805 hover:bg-ds-zinc-900 hover:border-ds-indigo-500/40"
                                    : "bg-ds-zinc-50 border-ds-zinc-200 hover:bg-ds-zinc-100 hover:border-ds-indigo-650/40"
                                )}
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <div className="flex items-center gap-2.5 overflow-hidden">
                                    <KnowledgeNodeIcon
                                      node={isEntity ? { type: 'entity' } : ref}
                                      className={cn('w-4 h-4 shrink-0', isEntity ? 'text-ds-indigo-400' : 'text-ds-emerald-400')}
                                    />
                                    <div className="flex flex-col truncate">
                                      <span className={cn(
                                        "font-semibold font-mono",
                                        theme === 'dark' ? "text-ds-zinc-200" : "text-ds-zinc-805"
                                      )}>
                                        {ref.name || ref.title}
                                      </span>
                                      {ref.file_path && (
                                        <span className="text-[0.625rem] text-ds-zinc-500 font-mono truncate">
                                          {ref.file_path}
                                        </span>
                                      )}
                                    </div>
                                  </div>

                                  <div className="flex items-center gap-1.5 shrink-0">
                                    {ref.line ? (
                                      <span className={cn(
                                        "px-2 py-0.5 text-[0.5625rem] font-bold rounded font-mono border uppercase tracking-wider",
                                        theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-400" : "bg-ds-zinc-100 border-ds-zinc-200 text-ds-zinc-600"
                                      )}>
                                        {t('splitPane.lineLabel', { line: ref.line })}
                                      </span>
                                    ) : (
                                      <span className={cn(
                                        "px-2 py-0.5 text-[0.5625rem] font-bold rounded border uppercase tracking-wider",
                                        theme === 'dark' ? "bg-ds-emerald-500/10 border-ds-emerald-500/20 text-ds-emerald-400" : "bg-ds-emerald-50 border-ds-emerald-200 text-ds-emerald-700"
                                      )}>
                                        {ref.source || t('splitPane.localSourceBadge')}
                                      </span>
                                    )}
                                  </div>
                                </div>

                                {ref.preview && (
                                  <div className={cn(
                                    "p-3 rounded-lg font-mono text-[0.625rem] border-l-2 overflow-x-auto w-full",
                                    theme === 'dark'
                                      ? "bg-ds-zinc-950/80 border-ds-indigo-500 text-ds-zinc-350"
                                      : "bg-ds-white border-ds-indigo-650 text-ds-zinc-600"
                                  )}>
                                    {ref.preview}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                          {focusRefs.hasMore && (
                            <LoadMoreButton
                              testId="focused-references-more"
                              theme={theme}
                              loading={focusRefs.isLoadingMore}
                              disabled={focusRefs.isLoadingMore}
                              remaining={Math.max(0, focusRefs.total - focusedRefReferences.length)}
                              onClick={() => { void focusRefs.loadMore(); }}
                            />
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>,
              document.body,
              )}
          </>
          )}
        </div>
  );
}

/** Schaltfläche "Weitere laden": Nachladen geschieht nur auf Klick, nie automatisch beim Scrollen. */
function LoadMoreButton({ theme, loading, disabled, remaining, onClick, testId }: {
  theme: string;
  loading: boolean;
  disabled: boolean;
  /** Anzahl noch nicht geladener Einträge; null = unbekannt. */
  remaining: number | null;
  onClick: () => void;
  testId: string;
}) {
  const { t } = useLanguage();
  return (
    <button
      type="button"
      data-testid={testId}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "flex w-full items-center gap-1.5 px-4 py-2 text-left text-[0.6875rem] font-medium transition-colors disabled:opacity-60",
        theme === 'dark' ? "text-ds-indigo-300 hover:bg-ds-zinc-900/60" : "text-ds-indigo-700 hover:bg-ds-zinc-50"
      )}
    >
      {loading && <Loader2 className="h-3 w-3 animate-spin" />}
      {remaining === null
        ? t('splitPane.loadMore')
        : t('splitPane.loadMoreCount', { count: Math.min(REFERENCE_PAGE_SIZE, remaining), remaining })}
    </button>
  );
}
