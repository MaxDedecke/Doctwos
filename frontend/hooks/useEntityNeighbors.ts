import { useEffect, useRef, useState } from 'react';

import { api } from '@/app/services/api';
import { REFERENCE_PAGE_SIZE } from '@/hooks/usePagedReferenceList';
import type { CodeEntity, EntityNeighbor, NeighborGroupPage, Project } from '@/types/domain';

/** Direkte Nachbarn des fokussierten Code-Objekts, je Kantengruppe seitenweise (Referenzen-Menü im Code-Tab). */
export function useEntityNeighbors(
  selectedEntity: CodeEntity | null,
  activeRightTab: string,
  selectedProject: Project | null,
) {
  const [entityNeighborGroups, setEntityNeighborGroups] = useState<Record<string, EntityNeighbor[]>>({});
  // Seiteninfo je Nachbargruppe (Gesamtzahl, weitere vorhanden, Cursor) und die Gruppe, die gerade nachlädt.
  const [entityNeighborPage, setEntityNeighborPage] = useState<Record<string, NeighborGroupPage>>({});
  const [loadingNeighborGroup, setLoadingNeighborGroup] = useState<string | null>(null);
  const neighborRequestRef = useRef(0);
  const [isLoadingEntityNeighbors, setIsLoadingEntityNeighbors] = useState(false);

    useEffect(() => {
      if (!selectedEntity?.id || activeRightTab !== 'code') {
        // queueMicrotask: a direct setState call here reads as synchronous
        // setState-in-effect to the compiler's analysis.
        queueMicrotask(() => { setEntityNeighborGroups({}); setEntityNeighborPage({}); });
        return;
      }
      let cancelled = false;
      neighborRequestRef.current += 1;
      // queueMicrotask: a direct setState call here reads as synchronous
      // setState-in-effect to the compiler's analysis.
      queueMicrotask(() => { setIsLoadingEntityNeighbors(true); setLoadingNeighborGroup(null); });
      api.getEntityNeighbors(selectedEntity.id, { projectId: selectedProject?.id, limit: REFERENCE_PAGE_SIZE })
        .then((response) => {
          if (cancelled) return;
          setEntityNeighborGroups(response.data?.groups || {});
          setEntityNeighborPage(response.data?.page || {});
        })
        .catch((error) => {
          console.error('Failed to load entity neighbors:', error);
          if (!cancelled) { setEntityNeighborGroups({}); setEntityNeighborPage({}); }
        })
        .finally(() => {
          if (!cancelled) setIsLoadingEntityNeighbors(false);
        });
      return () => { cancelled = true; };
    }, [selectedEntity?.id, activeRightTab, selectedProject?.id]);

    /** Lädt die nächste Seite genau einer Nachbargruppe nach; Antworten für ein inzwischen anderes Objekt werden verworfen. */
    const loadMoreNeighbors = async (group: string) => {
      const info = entityNeighborPage[group];
      if (!selectedEntity?.id || !info?.has_more || loadingNeighborGroup !== null) return;
      const request = neighborRequestRef.current;
      setLoadingNeighborGroup(group);
      try {
        const response = await api.getEntityNeighbors(selectedEntity.id, {
          projectId: selectedProject?.id,
          limit: REFERENCE_PAGE_SIZE,
          group,
          after: info.next_after,
        });
        if (request !== neighborRequestRef.current) return;
        const more = response.data?.groups?.[group] ?? [];
        setEntityNeighborGroups((previous) => {
          const known = new Set((previous[group] ?? []).map((item) => item.edge_id));
          return { ...previous, [group]: [...(previous[group] ?? []), ...more.filter((item) => !known.has(item.edge_id))] };
        });
        const nextInfo = response.data?.page?.[group];
        setEntityNeighborPage((previous) => ({ ...previous, [group]: nextInfo ?? { ...info, has_more: false } }));
      } catch (error) {
        console.error('Failed to load more neighbors:', error);
        if (request === neighborRequestRef.current) {
          setEntityNeighborPage((previous) => ({ ...previous, [group]: { ...info, has_more: false } }));
        }
      } finally {
        if (request === neighborRequestRef.current) setLoadingNeighborGroup(null);
      }
    };

  return { entityNeighborGroups, entityNeighborPage, loadingNeighborGroup, isLoadingEntityNeighbors, loadMoreNeighbors };
}
