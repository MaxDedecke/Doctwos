import { useEffect, useRef } from 'react';

import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import type { Project } from '@/types/domain';
import type { useWorkspaceLayout } from './useWorkspaceLayout';

type Workspace = ReturnType<typeof useWorkspaceLayout>;

type SearchParamsLike = { get: (name: string) => string | null };

/** Öffnet einen Link aus der IDE (`?ide_project=…&ide_source=…&ide_path=…&ide_line=…`) als Wissensgraph der Datei. */
export function useIdeLink({
  searchParams,
  isLoggedIn,
  projects,
  showToast,
  selectProject,
  setSelectedFile,
  setSelectedLine,
  setSelectedEntity,
  setPanelConfigs,
  setPanelSelections,
  setActiveRightTab,
  setActiveMobileTab,
}: {
  searchParams: SearchParamsLike;
  isLoggedIn: boolean;
  projects: Project[];
  showToast: ShowToast;
  selectProject: (project: Project) => Promise<void>;
  setSelectedFile: Workspace['setSelectedFile'];
  setSelectedLine: Workspace['setSelectedLine'];
  setSelectedEntity: Workspace['setSelectedEntity'];
  setPanelConfigs: Workspace['setPanelConfigs'];
  setPanelSelections: Workspace['setPanelSelections'];
  setActiveRightTab: Workspace['setActiveRightTab'];
  setActiveMobileTab: Workspace['setActiveMobileTab'];
}) {
  const ideLink = searchParams.get('ide_project') && searchParams.get('ide_source')
    ? {
        projectId: Number(searchParams.get('ide_project')),
        sourceId: Number(searchParams.get('ide_source')),
        path: searchParams.get('ide_path') || '',
        line: Number(searchParams.get('ide_line') || '1'),
        variant: searchParams.get('ide_variant') || '',
      }
    : null;
  const ideLinkKey = ideLink ? `${ideLink.projectId}:${ideLink.sourceId}:${ideLink.path}:${ideLink.line}:${ideLink.variant}` : null;
  const openedIdeLinkRef = useRef<string | null>(null);

  useEffect(() => {
    if (!isLoggedIn || !ideLink || !ideLinkKey || projects.length === 0 || openedIdeLinkRef.current === ideLinkKey) return;
    openedIdeLinkRef.current = ideLinkKey;
    const project = projects.find(item => item.id === ideLink.projectId);
    if (!project || !Number.isSafeInteger(ideLink.sourceId) || ideLink.sourceId <= 0 ||
        !Number.isSafeInteger(ideLink.line) || ideLink.line <= 0 || !ideLink.path) {
      // Der Effekt darf den Toast-State nicht synchron setzen (Render-Kaskade).
      queueMicrotask(() => showToast('IDE-Link ist ungültig oder das Projekt ist nicht zugänglich.', 'error'));
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        if (project.url && project.status !== 'completed') {
          showToast('Das Projekt ist noch nicht fertig indiziert.', 'warning');
          return;
        }
        const response = await api.getProjectEntities(project.id, ideLink.path);
        if (cancelled) return;
        const candidates = response.data.filter(entity =>
          entity.source_id === ideLink.sourceId && entity.file_path === ideLink.path &&
          (!ideLink.variant || entity.variant_key === ideLink.variant) &&
          entity.start_line != null && entity.start_line <= ideLink.line &&
          (entity.end_line ?? entity.start_line) >= ideLink.line);
        const entity = candidates.sort((a, b) =>
          ((a.end_line ?? a.start_line ?? 0) - (a.start_line ?? 0)) -
          ((b.end_line ?? b.start_line ?? 0) - (b.start_line ?? 0)))[0] ??
          response.data.find(item => item.source_id === ideLink.sourceId && item.file_path === ideLink.path &&
            (!ideLink.variant || item.variant_key === ideLink.variant));
        if (!entity) {
          showToast('Die Datei aus dem IDE-Link ist in diesem Projekt nicht indiziert.', 'error');
          return;
        }
        await selectProject(project);
        if (cancelled) return;
        setSelectedFile(ideLink.path);
        setSelectedLine(ideLink.line);
        setSelectedEntity(entity);
        const encodedPath = encodeURIComponent(ideLink.path).replace(/[!'()*]/g, character =>
          `%${character.charCodeAt(0).toString(16).toUpperCase()}`);
        const graphNeighborhood = {
          focus_id: `file:${project.id}:${ideLink.sourceId}:${encodedPath}`,
          focus_label: ideLink.path,
          direction: 'both' as const,
          hops: 1 as const,
          limit: 150,
          relationships: ['code_dependency', 'documented', 'manual'] as Array<'code_dependency' | 'documented' | 'manual'>,
        };
        setPanelConfigs(['graph']);
        setPanelSelections([{ selectedFile: ideLink.path, selectedDoc: null, selectedEntity: entity,
          selectedLine: ideLink.line, graphNeighborhood }]);
        setActiveRightTab('graph');
        setActiveMobileTab('graph');
      } catch (error) {
        if (!cancelled) showToast('IDE-Link konnte nicht geöffnet werden.', 'error', error);
      }
    })();
    return () => { cancelled = true; };
  // The URL key is the navigation boundary; state setters do not change its target.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ideLinkKey, isLoggedIn, projects]);
}
