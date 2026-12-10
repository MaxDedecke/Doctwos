import { useCallback } from 'react';

import type { ShowToast } from '@/components/Toast';
import type { Project, SearchResult } from '@/types/domain';
import type { useKnowledgeSources } from './useKnowledgeSources';
import type { usePanelNavigation } from './usePanelNavigation';
import type { useWorkspaceLayout } from './useWorkspaceLayout';

type Workspace = ReturnType<typeof useWorkspaceLayout>;
type Navigation = ReturnType<typeof usePanelNavigation>;

/** Suchtreffer öffnen: Projekt wechseln, dann Entität, Dokument oder Quelle fokussieren. */
export function useSearchResultNavigation({
  t,
  showToast,
  projects,
  selectedProject,
  handleProjectSelect,
  handleEntitySelect,
  handleFileSelect,
  pinFileFocus,
  setSelectedSource,
  panelConfigs,
  setPanelSelections,
  updatePanelEntitySelection,
}: {
  t: (key: string, vars?: Record<string, string | number>) => string;
  showToast: ShowToast;
  projects: Project[];
  selectedProject: Project | null;
  handleProjectSelect: (project: Project) => Promise<unknown> | unknown;
  handleEntitySelect: Navigation['handleEntitySelect'];
  handleFileSelect: (path: string | null, line?: number | null, sourceId?: string | number | null, projectOverride?: Project | null) => Promise<void>;
  pinFileFocus: Navigation['pinFileFocus'];
  setSelectedSource: ReturnType<typeof useKnowledgeSources>['setSelectedSource'];
  panelConfigs: string[];
  setPanelSelections: Workspace['setPanelSelections'];
  updatePanelEntitySelection: Workspace['handlePanelEntitySelect'];
}) {
  const handleSearchResultSelect = useCallback(async (result: SearchResult) => {
    const meta = result.node_meta || {};
    const targetProjectId = result.node_type === 'project' ? result.node_id : meta.project_id;

    let targetProject = selectedProject;
    if (targetProjectId && targetProjectId !== selectedProject?.id) {
      const found = projects.find((p) => p.id === targetProjectId);
      if (found) {
        await handleProjectSelect(found);
        targetProject = found;
      }
    }

    if (result.node_type === 'entity') {
      await handleEntitySelect({
        id: result.node_id,
        file_path: meta.file_path || result.node_label,
        start_line: meta.start_line ?? 1,
        name: result.node_label,
        type: meta.type,
        source_id: meta.source_id,
      }, targetProject);
    } else if (result.node_type === 'document') {
      const filePath = meta.file_path || result.node_label;
      pinFileFocus(filePath, null, meta.source_id ?? null);
      await handleFileSelect(filePath, meta.start_line ?? null, meta.source_id, targetProject);
    } else if (result.node_type === 'knowledge_source') {
      setSelectedSource({ id: result.node_id, name: result.node_label, project_id: meta.project_id, type: meta.type });
      showToast(t('page.toast.sourceFocused', { name: result.node_label }), "success");
    }
  }, [handleEntitySelect, handleFileSelect, handleProjectSelect, pinFileFocus, projects, selectedProject, setSelectedSource, showToast, t]);

  // Suchtreffer im bereits geöffneten Wissensgraph fokussieren (nur wenn eine Graph-Ansicht offen ist).
  const handleSearchResultFocusInGraph = useCallback(async (result: SearchResult) => {
    const graphIndex = panelConfigs.indexOf('graph');
    if (graphIndex === -1) return;
    const meta = result.node_meta || {};
    const targetProjectId = meta.project_id;
    if (targetProjectId && targetProjectId !== selectedProject?.id) {
      const found = projects.find((p) => p.id === targetProjectId);
      if (found) await handleProjectSelect(found);
    }
    if (result.node_type === 'entity') {
      updatePanelEntitySelection(graphIndex, {
        id: result.node_id,
        file_path: meta.file_path || result.node_label,
        start_line: meta.start_line ?? 1,
        name: result.node_label,
        type: meta.type,
        source_id: meta.source_id,
      });
    } else if (result.node_type === 'document') {
      setPanelSelections(prev => {
        const next = [...prev];
        next[graphIndex] = {
          ...next[graphIndex],
          selectedEntity: null,
          selectedFile: null,
          selectedDoc: { id: meta.source_id ?? result.node_id, name: result.node_label, url: meta.file_path },
        };
        return next;
      });
    }
  }, [handleProjectSelect, panelConfigs, projects, selectedProject, setPanelSelections, updatePanelEntitySelection]);

  return { handleSearchResultSelect, handleSearchResultFocusInGraph };
}
