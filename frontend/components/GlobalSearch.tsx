"use client";
import type { KnowledgeSource, Project, SearchResult, User } from '@/types/domain';

import { api } from "@/app/services/api";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useFeatures } from '@/lib/FeaturesContext';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { getAvailablePanelViewTypes } from '@/lib/panelViewTypes';
import { cn } from "@/lib/utils";
import { ChevronDown, Database, FileCode, FileText, Filter, Folder, Loader2, Menu, Moon, Network, Plus, Save, Search, Settings, Share2, Sun, X } from 'lucide-react';
import React, { useEffect, useRef, useState } from 'react';
import { JobCenter } from './JobCenter';
import { InsightInbox } from './InsightInbox';
import { KnowledgeNodeIcon } from './KnowledgeNodeIcon';
import { CodenaMark } from './Logo';
import { SaveSessionDialog } from './SaveSessionDialog';



interface GlobalSearchProps {
  theme: string;
  setTheme: (theme: string) => void;
  projects: Project[];
  connectedSources: KnowledgeSource[];
  onSelectResult: (result: SearchResult) => void;
  /** Treffer im geöffneten Wissensgraph fokussieren; nur gesetzt, wenn die Seite das unterstützt. */
  onFocusInGraph?: (result: SearchResult) => void;
  isSidebarOpen: boolean;
  setIsSidebarOpen: (val: boolean) => void;
  setIsSettingsOpen: (val: boolean) => void;
  onOpenGraphView: () => void;
  panelConfigs: string[];
  onAddPanel: (type: string) => void;
  selectedProject: Project | null;
  onProjectSelect: (project: Project | null) => void;
  onShareChat: () => void | Promise<void>;
  // O-038: nur true, wenn der Chat noch leer ist UND eine zweite View offen ist --
  // sonst ist ein reiner Graph-/Code-View-Befund ohne Chat-Nutzung nicht teil-/
  // konservierbar, weil eine Sitzung sonst erst mit der ersten Nachricht entsteht.
  canSaveSessionWithoutChat: boolean;
  // Ist bereits eine chat-lose Sitzung aktiv (activeSessionId gesetzt, während
  // canSaveSessionWithoutChat true ist), öffnet der Button-Klick NICHT erneut
  // den Namens-Dialog -- sonst würde jede weitere Änderung eine neue Sitzung
  // statt eines Updates der bestehenden anlegen.
  hasActiveSessionWithoutChat: boolean;
  onSaveSessionWithoutChat: (title: string) => void | Promise<void>;
  onUpdateSessionSnapshot: () => void | Promise<void>;
  currentUser?: { is_admin?: boolean; can_view_analytics?: boolean } | null;
  /** Steht rechts neben der Projektauswahl. */
  focusIndicator?: React.ReactNode;
}

const GROUP_ORDER = ['entity', 'document', 'project', 'knowledge_source'];

// Treffer je Rubrik: initial und je Klick auf "weitere laden". Nachgeladen wird nur manuell,
// damit das Scrollen zur nächsten Rubrik nicht von einer wachsenden vorherigen ausgebremst wird.
export const SEARCH_PAGE_SIZE = 15;
const GROUP_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  entity: FileCode,
  document: FileText,
  project: Folder,
  knowledge_source: Database,
};

export function GlobalSearch({
  theme,
  setTheme,
  projects,
  connectedSources,
  onSelectResult,
  onFocusInGraph,
  isSidebarOpen,
  setIsSidebarOpen,
  setIsSettingsOpen,
  onOpenGraphView,
  panelConfigs,
  onAddPanel,
  selectedProject,
  onProjectSelect,
  onShareChat,
  canSaveSessionWithoutChat,
  hasActiveSessionWithoutChat,
  onSaveSessionWithoutChat,
  onUpdateSessionSnapshot,
  currentUser,
  focusIndicator,
}: GlobalSearchProps) {
  const { t } = useLanguage();
  const features = useFeatures();
  const [isAddViewOpen, setIsAddViewOpen] = useState(false);
  const [isSaveSessionOpen, setIsSaveSessionOpen] = useState(false);

  const toggleTheme = () => {
    const newTheme = theme === 'dark' ? 'light' : 'dark';
    setTheme(newTheme);
  };

  const [query, setQuery] = useState('');
  const [scope, setScope] = useState(selectedProject ? 'current' : 'all');
  const [isOpen, setIsOpen] = useState(false);
  // Die Suchleiste ist standardmäßig hinter einem Such-Icon eingeklappt und klappt per
  // Klick, Strg/Cmd+K auf. Solange eine Eingabe steht, bleibt sie offen.
  const [isSearchExpanded, setIsSearchExpanded] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [results, setResults] = useState<SearchResult[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [activeIndex, setActiveIndex] = useState(-1);
  const [loadingType, setLoadingType] = useState<string | null>(null);

  const filteredSources = React.useMemo(() => {
    return connectedSources.filter(src => {
      return !selectedProject || !src.project_id || src.project_id === selectedProject.id;
    });
  }, [connectedSources, selectedProject]);

  // Switching the current project resets the search scope back to the
  // project-appropriate default ("nur dieses Projekt" / "alle Projekte" in
  // Allgemein-Modus) instead of silently keeping a stale scope from before
  // the switch — mirrors how chat re-scopes retrieval on project change.
  const prevProjectIdRef = useRef<number | null>(selectedProject?.id ?? null);
  useEffect(() => {
    const currId = selectedProject?.id ?? null;
    if (prevProjectIdRef.current !== currId) {
      prevProjectIdRef.current = currId;
      setScope(selectedProject ? 'current' : 'all');
    }
  }, [selectedProject]);

  // A source-scoped search becomes invalid if that source disappears from
  // the (project-filtered) source list, e.g. after a project switch. Done
  // during render (guarded by a state comparison, not a ref — refs can't be
  // read/written during render) rather than in an effect, same
  // "adjusting state" idiom as prevProjectIdRef above but state-based.
  const [prevFilteredSources, setPrevFilteredSources] = useState(filteredSources);
  if (prevFilteredSources !== filteredSources) {
    setPrevFilteredSources(filteredSources);
    const [scopeKind, scopeIdRaw] = scope.split(':');
    if (scopeKind === 'source') {
      const scopeId = scopeIdRaw ? parseInt(scopeIdRaw, 10) : null;
      const stillValid = filteredSources.some(src => src.id === scopeId);
      if (!stillValid) {
        setScope(selectedProject ? 'current' : 'all');
      }
    }
  }

  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  // Kennzeichnet die aktuelle Suche; Nachladeantworten einer älteren Suche werden verworfen.
  const searchTokenRef = useRef(0);

  // Beim Aufklappen (Klick oder Strg/Cmd+K) direkt in das Eingabefeld springen.
  useEffect(() => {
    if (isSearchExpanded) {
      inputRef.current?.focus();
      inputRef.current?.select();
    }
  }, [isSearchExpanded]);

  // --- Keyboard Shortcuts ---
  // Ctrl/Cmd+K öffnet die Suche von überall aus (Spotlight-Stil)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setIsSearchExpanded(true);
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // Das Filter-Menü wird in ein Portal gerendert und liegt damit außerhalb des Containers.
  // Klicks darauf (Auswahl, erneuter Klick auf das Icon, Overlay) dürfen die Leiste nicht
  // einklappen; nach dem Schließen gilt noch kurz eine Schonfrist, weil das Schließen vor dem
  // zugehörigen mousedown ausgelöst werden kann.
  const filterOpenRef = useRef(false);
  const filterClosedAtRef = useRef(0);
  const handleFilterOpenChange = (open: boolean) => {
    filterOpenRef.current = open;
    if (!open) filterClosedAtRef.current = Date.now();
  };

  // Trefferliste schließen bei Klick außerhalb; eine leere Suchleiste klappt dabei wieder ein.
  useEffect(() => {
    const onClickOutside = (e: MouseEvent) => {
      if (filterOpenRef.current || Date.now() - filterClosedAtRef.current < 300) return;
      if (e.target instanceof Element && e.target.closest('[data-radix-popper-content-wrapper], [role="listbox"]')) return;
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
        if (!query.trim()) setIsSearchExpanded(false);
      }
    };
    document.addEventListener('mousedown', onClickOutside);
    return () => document.removeEventListener('mousedown', onClickOutside);
  }, [query]);

  // --- Search Logic with Debouncing; more hits per category are loaded on demand ---
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);

    if (!query.trim()) {
      (() => {
        setResults([]);
        setCounts({});
        setIsLoading(false);
      })();
      return;
    }

    const performCall = () => {
      // Abort previous request if one is still running
      abortRef.current?.abort();
      searchTokenRef.current += 1;
      setLoadingType(null);
      const controller = new AbortController();
      abortRef.current = controller;
      setIsLoading(true);

      const [scopeKind, scopeIdRaw] = scope.split(':');
      const scopeId = scopeIdRaw ? parseInt(scopeIdRaw, 10) : undefined;

      api.searchGlobal(query.trim(), {
        projectId: scopeKind === 'current' ? selectedProject?.id : undefined,
        sourceId: scopeKind === 'source' ? scopeId : undefined,
        types: scopeKind === 'source' ? 'document' : undefined,
        limit: SEARCH_PAGE_SIZE,
        signal: controller.signal,
      })
        .then(res => {
          setResults(res.data.results || []);
          setCounts(res.data.counts || {});
          setActiveIndex(-1);
        })
        .catch(err => {
          if (err.name !== 'CanceledError' && err.name !== 'AbortError') {
            console.error('Search failed', err);
          }
        })
        .finally(() => setIsLoading(false));
    };

    debounceRef.current = setTimeout(performCall, 300);

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, scope, selectedProject]);

  /** Holt für genau eine Rubrik die nächsten Treffer; die übrigen Rubriken bleiben unverändert. */
  const loadMoreForType = (type: string) => {
    if (loadingType) return;
    const token = searchTokenRef.current;
    const [scopeKind, scopeIdRaw] = scope.split(':');
    const scopeId = scopeIdRaw ? parseInt(scopeIdRaw, 10) : undefined;
    const currentCount = results.filter(r => r.node_type === type).length;
    setLoadingType(type);
    api.searchGlobal(query.trim(), {
      projectId: scopeKind === 'current' ? selectedProject?.id : undefined,
      sourceId: scopeKind === 'source' ? scopeId : undefined,
      types: type,
      limit: currentCount + SEARCH_PAGE_SIZE,
    })
      .then(res => {
        if (token !== searchTokenRef.current) return;
        const fresh = res.data.results || [];
        setResults(previous => [...previous.filter(r => r.node_type !== type), ...fresh]);
        setCounts(previous => ({ ...previous, ...(res.data.counts || {}) }));
      })
      .catch(err => {
        if (err.name !== 'CanceledError' && err.name !== 'AbortError') {
          console.error('Loading more search results failed', err);
        }
      })
      .finally(() => {
        if (token === searchTokenRef.current) setLoadingType(null);
      });
  };

  const grouped = GROUP_ORDER
    .map(type => ({ type, items: results.filter(r => r.node_type === type) }))
    .filter(g => g.items.length > 0);
  const flatForKeyboard = grouped.flatMap(g => g.items);

  const hasGraphView = panelConfigs.includes('graph');
  const canFocusInGraph = (result: SearchResult) =>
    Boolean(onFocusInGraph) && hasGraphView && (result.node_type === 'entity' || result.node_type === 'document');

  const handleFocusInGraph = (result: SearchResult) => {
    onFocusInGraph?.(result);
    setIsOpen(false);
    setQuery('');
    setResults([]);
    inputRef.current?.blur();
    setIsSearchExpanded(false);
  };

  const handleSelect = (result: SearchResult) => {
    onSelectResult(result);
    setIsOpen(false);
    setQuery('');
    setResults([]);
    inputRef.current?.blur();
    setIsSearchExpanded(false);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape') {
      setIsOpen(false);
      inputRef.current?.blur();
      if (!query.trim()) setIsSearchExpanded(false);
      return;
    }
    if (!isOpen || flatForKeyboard.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex(prev => Math.min(prev + 1, flatForKeyboard.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex(prev => Math.max(prev - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const target = flatForKeyboard[activeIndex >= 0 ? activeIndex : 0];
      if (target) handleSelect(target);
    }
  };

  const toggleSearch = () => {
    if (isSearchExpanded) {
      setIsSearchExpanded(false);
      setIsOpen(false);
      setQuery('');
      setResults([]);
      inputRef.current?.blur();
    } else {
      setIsSearchExpanded(true);
    }
  };

  // Alle Icon-Aktionen der Kopfzeile teilen sich denselben ruhigen Stil (ohne Rahmen,
  // gleiche Höhe wie Projektauswahl und Suche); nur Auswahl-/Primärelemente behalten ihre Kontur.
  const headerIconButton = cn(
    "h-9 w-9 rounded-lg transition-colors duration-150 shrink-0",
    theme === 'dark'
      ? "text-ds-zinc-400 hover:text-ds-zinc-100 hover:bg-ds-zinc-800"
      : "text-ds-zinc-600 hover:text-ds-zinc-900 hover:bg-ds-zinc-200/70"
  );

  return (
    <div
      ref={containerRef}
      className={cn(
        // Transparent und ohne Kante: die Header-Bar geht optisch im Canvas
        // dahinter (codena-canvas) auf, in Dark- wie Light-Mode.
        "h-14 shrink-0 w-full flex items-center gap-3 px-4 relative z-40 bg-transparent"
      )}
    >
      <Button
        variant="ghost"
        size="icon"
        aria-label={t('page.toggleSidebarLabel')}
        onClick={() => setIsSidebarOpen(!isSidebarOpen)}
        className={cn(
          "codena-mark-button relative h-9 w-9 rounded-md border transition-all duration-150 shrink-0",
          theme === 'dark'
            ? "bg-ds-zinc-950 border-ds-zinc-700 text-ds-zinc-300 hover:text-ds-indigo-400 hover:border-ds-indigo-500"
            : "bg-ds-zinc-50 border-ds-zinc-300 text-ds-zinc-700 hover:text-ds-indigo-700 hover:border-ds-indigo-500"
        )}
      >
        <CodenaMark gradient className="codena-mark-icon h-5 w-5 block" />
        <Menu className="codena-menu-icon absolute inset-0 m-auto w-4 h-4" />
      </Button>

      {/* Project Selector */}
      <div className="flex items-center gap-3 select-none shrink-0">
        <Select
          value={selectedProject ? String(selectedProject.id) : "general"}
          onValueChange={(val) => {
            if (val === "general") {
              onProjectSelect(null);
            } else {
              const proj = projects.find(p => String(p.id) === val);
              if (proj) onProjectSelect(proj);
            }
          }}
        >
          <SelectTrigger id="project-selector" aria-label={t('page.projectSelectorLabel') || "Projekt auswählen"} className={cn(
            "h-9 text-[0.6875rem] border rounded-md w-auto min-w-[155px] max-w-[220px] font-mono font-semibold uppercase tracking-wide px-2.5 gap-2",
            theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800"
          )}>
            <SelectValue placeholder={t('page.generalContext') || "Allgemein"} />
          </SelectTrigger>
          <SelectContent className={theme === 'dark' ? "bg-ds-zinc-950 border-ds-zinc-900 text-ds-zinc-200" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-850"}>
            <SelectItem value="general" className="text-xs">
              {t('page.generalContext') || "Allgemein"}
            </SelectItem>
            {projects.filter(p => !p.is_archived).map(p => (
              <SelectItem key={p.id} value={String(p.id)} className="text-xs">
                {p.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="flex min-w-0 flex-1 items-center px-2">{focusIndicator}</div>

      {/* Global header actions — add view, knowledge graph, link manager, theme & settings */}
      <div className="flex items-center gap-1 shrink-0 ml-auto pl-1">
        {features.views.globalSearch && (
          <div className="relative shrink-0">
            {/* Die Suchleiste wächst aus dem Lupen-Icon nach links heraus und schrumpft per Klick auf
                die Lupe (oder Escape / Klick daneben bei leerer Eingabe) wieder in das Icon zurück. */}
            <div className={cn(
              "flex h-9 items-center overflow-hidden rounded-lg border transition-[width,background-color,border-color] duration-200 ease-out motion-reduce:transition-none",
              isSearchExpanded ? "w-[min(28rem,45vw)]" : "w-9",
              !isSearchExpanded
                ? "border-transparent bg-transparent"
                : (theme === 'dark'
                    ? "bg-ds-zinc-900 border-ds-zinc-800 focus-within:border-ds-indigo-700"
                    : "bg-ds-white border-ds-zinc-200 focus-within:border-ds-indigo-300")
            )}>
              <Button
                variant="ghost"
                size="icon"
                id="global-search-toggle"
                aria-label={isSearchExpanded ? t('globalSearch.closeSearch') : t('globalSearch.openSearch')}
                aria-expanded={isSearchExpanded}
                title={isSearchExpanded ? t('globalSearch.closeSearch') : `${t('globalSearch.openSearch')} (Strg/Cmd+K)`}
                onClick={toggleSearch}
                className={headerIconButton}
              >
                <Search className="w-4 h-4" />
              </Button>
              <input
                ref={inputRef}
                id="global-search-input"
                type="text"
                value={query}
                onChange={(e) => { setQuery(e.target.value); setIsOpen(true); }}
                onFocus={() => setIsOpen(true)}
                onKeyDown={handleKeyDown}
                placeholder={t('globalSearch.placeholder')}
                tabIndex={isSearchExpanded ? 0 : -1}
                aria-hidden={!isSearchExpanded}
                className={cn(
                  "h-full min-w-0 flex-1 bg-transparent pr-1 text-xs font-sans outline-none transition-opacity duration-150 motion-reduce:transition-none",
                  theme === 'dark' ? "text-ds-zinc-200 placeholder-zinc-600" : "text-ds-zinc-800 placeholder-zinc-400",
                  isSearchExpanded ? "opacity-100 delay-100" : "pointer-events-none opacity-0"
                )}
              />
              {isSearchExpanded && (isLoading ? (
                <Loader2 className="mx-1.5 h-3.5 w-3.5 shrink-0 animate-spin text-ds-zinc-500" />
              ) : query && (
                <button
                  type="button"
                  aria-label={t('globalSearch.clearSearch')}
                  onClick={() => { setQuery(''); setResults([]); inputRef.current?.focus(); }}
                  className="mx-1.5 shrink-0 text-ds-zinc-500 hover:text-ds-zinc-300"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              ))}
              {isSearchExpanded && (
                <Select value={scope} onValueChange={setScope} onOpenChange={handleFilterOpenChange}>
                  <SelectTrigger className={cn(
                    "h-9 w-9 shrink-0 rounded-none border-0 border-l bg-transparent p-0 flex items-center justify-center [&>svg:last-child]:hidden",
                    theme === 'dark' ? "border-ds-zinc-800 text-ds-zinc-300" : "border-ds-zinc-200 text-ds-zinc-700"
                  )} title={t('globalSearch.filterTitle')}>
                    <Filter className="h-3.5 w-3.5" />
                  </SelectTrigger>
                  <SelectContent className={theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800"}>
                    {selectedProject && (
                      <SelectItem value="current" className="text-xs">{t('globalSearch.currentProjectScope')}</SelectItem>
                    )}
                    <SelectItem value="all" className="text-xs">{t('globalSearch.allScope')}</SelectItem>
                    {filteredSources.length > 0 && (
                      <>
                        <div className="text-[0.5625rem] font-bold px-2 py-1 uppercase tracking-wider text-ds-zinc-500 mt-1">{t('globalSearch.groups.knowledge_source')}</div>
                        {filteredSources.map(s => (
                          <SelectItem key={`source-${s.id}`} value={`source:${s.id}`} className="text-xs">{s.name}</SelectItem>
                        ))}
                      </>
                    )}
                  </SelectContent>
                </Select>
              )}
            </div>
          {isSearchExpanded && isOpen && query.trim() && (
            <div className={cn(
              "absolute left-0 right-0 top-full mt-1.5 rounded-lg border shadow-2xl overflow-hidden",
              theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800" : "bg-ds-white border-ds-zinc-200"
            )}>
              <div
                className="max-h-96 overflow-y-auto pr-1 select-none scrollbar-thin scrollbar-thumb-zinc-200 dark:scrollbar-thumb-zinc-800 scrollbar-track-transparent"
              >
                {grouped.length === 0 && !isLoading && (
                  <div className="px-3 py-4 text-xs text-ds-zinc-500 text-center">{t('globalSearch.noResultsFor', { query })}</div>
                )}
                {grouped.map(group => {
                  const Icon = GROUP_ICONS[group.type];
                  return (
                    <div key={group.type} className="py-1">
                      <div className={cn(
                        "px-3 py-1 text-[0.5625rem] font-bold uppercase tracking-wider",
                        theme === 'dark' ? "text-ds-zinc-500" : "text-ds-zinc-400"
                      )}>
                        {t(`globalSearch.groups.${group.type}`)}
                      </div>
                      {group.items.map(item => {
                        const flatIdx = flatForKeyboard.indexOf(item);
                        const active = flatIdx === activeIndex;
                        const graphEnabled = canFocusInGraph(item);
                        return (
                          <div key={`${item.node_type}-${item.node_id}`} className="group/row relative">
                          <button
                            id={`global-search-result-${item.node_type}-${item.node_id}`}
                            onClick={() => handleSelect(item)}
                            onMouseEnter={() => setActiveIndex(flatIdx)}
                            className={cn(
                              "w-full flex items-center gap-2 px-3 py-1.5 text-xs text-left transition-colors",
                              graphEnabled && "pr-10",
                              active
                                ? (theme === 'dark' ? "bg-ds-indigo-500/15 text-ds-indigo-300" : "bg-ds-indigo-50 text-ds-indigo-700")
                                : (theme === 'dark' ? "text-ds-zinc-300 hover:bg-ds-zinc-800/60" : "text-ds-zinc-700 hover:bg-ds-zinc-50")
                            )}
                          >
                            {item.node_type === 'entity' || item.node_type === 'document' || item.node_type === 'knowledge_source' ? (
                              <KnowledgeNodeIcon
                                node={{
                                  node_type: item.node_type,
                                  node_url: item.node_url,
                                  node_meta: item.node_meta,
                                }}
                                className="h-3.5 w-3.5 shrink-0 text-ds-indigo-400"
                              />
                            ) : (
                              <Icon className="h-3.5 w-3.5 shrink-0 text-ds-zinc-500" />
                            )}
                            <span className="flex flex-col min-w-0 flex-1">
                              <span className="truncate">{item.node_label}</span>
                              {item.node_type === 'entity' && item.node_meta?.file_path && (
                                <span className="text-[0.625rem] text-ds-zinc-500 truncate">{item.node_meta.file_path}</span>
                              )}
                            </span>
                          </button>
                          {graphEnabled && (
                            <button
                              type="button"
                              data-testid={`global-search-graph-${item.node_type}-${item.node_id}`}
                              title={t('globalSearch.focusInGraph')}
                              aria-label={t('globalSearch.focusInGraph')}
                              onClick={(event) => { event.stopPropagation(); handleFocusInGraph(item); }}
                              className={cn(
                                "absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 opacity-0 transition-opacity focus-visible:opacity-100 group-hover/row:opacity-100",
                                active && "opacity-100",
                                theme === 'dark' ? "text-ds-indigo-300 hover:bg-ds-zinc-700/60" : "text-ds-indigo-700 hover:bg-ds-indigo-100"
                              )}
                            >
                              <Network className="h-3.5 w-3.5" />
                            </button>
                          )}
                          </div>
                        );
                      })}
                      {(counts[group.type] || 0) > group.items.length && (
                        <button
                          type="button"
                          data-testid={`global-search-more-${group.type}`}
                          disabled={loadingType !== null}
                          onClick={() => loadMoreForType(group.type)}
                          className={cn(
                            "w-full flex items-center gap-1.5 px-3 py-1.5 text-[0.6875rem] font-medium text-left transition-colors disabled:opacity-60",
                            theme === 'dark' ? "text-ds-indigo-300 hover:bg-ds-zinc-800/60" : "text-ds-indigo-700 hover:bg-ds-zinc-50"
                          )}
                        >
                          {loadingType === group.type && <Loader2 className="h-3 w-3 animate-spin" />}
                          {t('globalSearch.loadMore', { count: Math.min(SEARCH_PAGE_SIZE, counts[group.type] - group.items.length), remaining: counts[group.type] - group.items.length })}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
          </div>
        )}

        {/* Add view dropdown — pick which view to open */}
        <div className="relative">
          <Button
            size="sm"
            variant="outline"
            disabled={panelConfigs.length >= 4}
            onClick={() => setIsAddViewOpen(o => !o)}
            title={panelConfigs.length >= 4 ? t('page.workspace.maxViewsReached') : t('page.workspace.addView')}
            className={cn(
              "text-[0.625rem] h-9 px-3 rounded-lg font-bold gap-1.5 transition-all cursor-pointer border",
              panelConfigs.length >= 4
                ? (theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-600" : "bg-ds-zinc-100 border-ds-zinc-200 text-ds-zinc-400")
                : (theme === 'dark'
                    ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-100 hover:bg-ds-zinc-800 hover:text-ds-white"
                    : "bg-ds-white border-ds-zinc-200 text-ds-zinc-950 hover:bg-ds-zinc-50 hover:text-ds-black")
            )}
          >
            <Plus className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">{t('page.workspace.addView')}</span>
            <ChevronDown className={cn("w-3.5 h-3.5 transition-transform", isAddViewOpen && "rotate-180")} />
          </Button>

          {isAddViewOpen && panelConfigs.length < 4 && (
            <>
              <div className="fixed inset-0 z-[90]" onClick={() => setIsAddViewOpen(false)} />
              <div className={cn(
                "absolute right-0 mt-2 w-52 z-[100] rounded-lg border shadow-2xl overflow-hidden py-1.5",
                theme === 'dark' ? "bg-ds-zinc-950 border-ds-zinc-800 shadow-ds-black/60" : "bg-ds-white border-ds-zinc-200 shadow-ds-zinc-200"
              )}>
                <div className={cn(
                  "px-3 py-1.5 text-[0.5625rem] font-bold uppercase tracking-wider",
                  theme === 'dark' ? "text-ds-zinc-500" : "text-ds-zinc-400"
                )}>
                  {t('page.workspace.addViewMenuTitle')}
                </div>
                {/* Unlike code/doc/graph, a 'chat' panel isn't backed by per-panel
                    state (see page.tsx's renderPanel — chatMessages/activeSessionId
                    are global, not indexed by panel), so a second one would just
                    mirror the first and can never be closed. Hide it once one exists. */}
                {getAvailablePanelViewTypes({
                  linkManagerEnabled: features.views.linkManager && currentUser?.is_admin === true,
                  analyticsEnabled: currentUser?.can_view_analytics === true,
                }).filter(type => type !== 'chat' || !panelConfigs.includes('chat')).map((type) => (
                  <button
                    key={type}
                    onClick={() => { onAddPanel(type); setIsAddViewOpen(false); }}
                    className={cn(
                      "w-full text-left px-3 py-2 text-xs font-medium flex items-center gap-2 transition-colors cursor-pointer",
                      theme === 'dark' ? "text-ds-zinc-200 hover:bg-ds-zinc-900" : "text-ds-zinc-800 hover:bg-ds-zinc-50"
                    )}
                  >
                    {t(`page.viewTypes.${type}`)}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>

        {selectedProject && currentUser && (
          <InsightInbox
            key={`${selectedProject.id}:${(currentUser as Partial<User>).id}`}
            projectId={selectedProject.id}
            currentUser={currentUser as Partial<User>}
            theme={theme}
            onOpenFile={(path, line, sourceId) => onSelectResult({
              node_type: 'document', node_id: 0, node_label: path, node_url: null,
              node_meta: { file_path: path, start_line: line ?? undefined, source_id: sourceId, project_id: selectedProject.id },
            })}
          />
        )}
        <JobCenter theme={theme} currentUser={currentUser} projectId={selectedProject?.id ?? null} />

        {canSaveSessionWithoutChat && (
          <Button
            variant="ghost"
            size="icon"
            id="header-action-save-session-btn"
            aria-label={hasActiveSessionWithoutChat ? t('page.workspace.updateSessionTitle') : t('page.workspace.saveSessionTitle')}
            title={hasActiveSessionWithoutChat ? t('page.workspace.updateSessionTitle') : t('page.workspace.saveSessionTitle')}
            onClick={() => {
              if (hasActiveSessionWithoutChat) {
                onUpdateSessionSnapshot();
              } else {
                setIsSaveSessionOpen(true);
              }
            }}
            className={headerIconButton}
          >
            <Save className="w-4 h-4" />
          </Button>
        )}

        <Button
          variant="ghost"
          size="icon"
          id="header-action-share-btn"
          aria-label={t('chatView.shareChatTitle')}
          title={t('chatView.shareChatTitle')}
          onClick={onShareChat}
          className={headerIconButton}
        >
          <Share2 className="w-4 h-4" />
        </Button>

        {features.views.knowledgeGraph && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onOpenGraphView}
            className={headerIconButton}
            title={t('sidebar.knowledgeGraphTitle')}
          >
            <Network className="w-4 h-4" />
          </Button>
        )}

        <Button
          variant="ghost"
          size="icon"
          onClick={toggleTheme}
          className={headerIconButton}
          title={theme === 'dark' ? t('globalSearch.toLightModeTitle') : t('globalSearch.toDarkModeTitle')}
        >
          {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </Button>

        <Button
          variant="ghost"
          size="icon"
          id="settings-btn"
          onClick={() => setIsSettingsOpen(true)}
          className={headerIconButton}
          title={t('sidebar.settingsTitle')}
        >
          <Settings className="w-4 h-4" />
        </Button>
      </div>

      <SaveSessionDialog
        isOpen={isSaveSessionOpen}
        theme={theme}
        onClose={() => setIsSaveSessionOpen(false)}
        onSave={onSaveSessionWithoutChat}
      />
    </div>
  );
}
