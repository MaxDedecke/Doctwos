import type { Dispatch, SetStateAction } from 'react';

import type { CallFlowData } from '@/lib/callFlow';
import type { PanelSelection } from '@/lib/panelHistory';
import type { AgentViewAction, AgentViewActionStatus, CodeEntity, Project } from '@/types/domain';

export type AgentViewActionOutcome = Exclude<AgentViewActionStatus, 'requested'>;

export interface AgentViewActionContext {
  selectedProject: Project | null;
  panelConfigs: string[];
  panelFrozen: boolean[];
  setPanelSelections: Dispatch<SetStateAction<PanelSelection[]>>;
  addPanel: (type: string, selection?: Partial<PanelSelection>) => boolean;
}

/**
 * Wendet eine vom Agenten vorgeschlagene Ansicht an: ein offenes, nicht eingefrorenes Panel des Zieltyps
 * übernimmt die Auswahl („updated“), sonst öffnet sich ein neues Panel („opened“), solange Platz ist.
 */
export function applyAgentViewAction(
  action: AgentViewAction,
  flow: CallFlowData | undefined,
  { selectedProject, panelConfigs, panelFrozen, setPanelSelections, addPanel }: AgentViewActionContext,
): AgentViewActionOutcome {
  if (action.project_id !== null && (!selectedProject || Number(selectedProject.id) !== action.project_id)) return 'rejected';
  if (action.project_id === null && action.view !== 'document') return 'rejected';
  if (action.view === 'graph') {
    if (!(action.target.focus_id.startsWith('file:') || action.target.focus_id.startsWith('doc:'))) return 'rejected';
    const selection: PanelSelection = {
      selectedFile: null,
      selectedDoc: null,
      selectedEntity: null,
      selectedLine: null,
      customCallFlow: null,
      graphNeighborhood: action.target,
    };
    const liveGraphIndex = panelConfigs.findIndex((type, index) => type === 'graph' && !panelFrozen[index]);
    if (liveGraphIndex !== -1) {
      setPanelSelections(previous => {
        const next = [...previous];
        next[liveGraphIndex] = { ...next[liveGraphIndex], ...selection };
        return next;
      });
      return 'updated';
    }
    if (panelConfigs.length >= 4) return 'no_space';
    return addPanel('graph', selection) ? 'opened' : 'no_space';
  }
  if (action.view === 'callgraph') {
    if (!flow || flow.root.id !== action.target.entity_id) return 'rejected';
    let graphFlow = flow;
    if (action.target.focus_entity_id !== undefined || action.target.highlighted_edge_id !== undefined) {
      const focusId = action.target.focus_entity_id;
      const edgeId = action.target.highlighted_edge_id;
      const edge = flow.edges.find(candidate => candidate.id === edgeId);
      const focusNode = flow.nodes.find(candidate => candidate.id === focusId);
      if (
        focusId === undefined || edgeId === undefined || !focusNode ||
        edge?.resolution !== 'resolved' || edge.target !== focusId ||
        !flow.nodes.some(candidate => candidate.id === edge.source)
      ) return 'rejected';
      graphFlow = { ...flow, focus_entity_id: focusId, highlighted_edge_id: edgeId };
    }
    const liveGraphIndex = panelConfigs.findIndex((type, index) => type === 'callgraph' && !panelFrozen[index]);
    const entity = flow.root as unknown as CodeEntity;

    if (liveGraphIndex !== -1) {
      setPanelSelections(previous => {
        const next = [...previous];
        next[liveGraphIndex] = { ...next[liveGraphIndex], selectedEntity: entity, customCallFlow: graphFlow };
        return next;
      });
      return 'updated';
    }

    if (panelConfigs.length >= 4) return 'no_space';
    return addPanel('callgraph', { selectedEntity: entity, customCallFlow: graphFlow }) ? 'opened' : 'no_space';
  }
  if (action.view === 'document') {
    const sourceType = action.target.source_type?.toLowerCase() || '';
    const document = {
      id: action.target.source_id,
      name: action.target.file_path,
      url: action.target.url || undefined,
      type: action.target.source_type || undefined,
      chunkId: action.target.chunk_id,
      excerpt: action.target.excerpt,
      page: action.target.page,
      section: action.target.section,
      indexedExcerpt: sourceType === 'confluence' || sourceType === 'jira',
    };
    const selection = {
      selectedFile: null,
      selectedDoc: document,
      selectedEntity: null,
      selectedLine: null,
      customCallFlow: null,
    };
    const liveDocIndex = panelConfigs.findIndex((type, index) => type === 'doc' && !panelFrozen[index]);
    if (liveDocIndex !== -1) {
      setPanelSelections(previous => {
        const next = [...previous];
        next[liveDocIndex] = { ...next[liveDocIndex], ...selection };
        return next;
      });
      return 'updated';
    }
    if (panelConfigs.length >= 4) return 'no_space';
    return addPanel('doc', selection) ? 'opened' : 'no_space';
  }
  if (action.view === 'walkthrough') return 'rejected';

  const liveCodeIndex = panelConfigs.findIndex((type, index) => type === 'code' && !panelFrozen[index]);
  const selection = {
    selectedFile: action.target.file_path,
    selectedDoc: null,
    selectedEntity: null,
    selectedLine: action.target.start_line,
    customCallFlow: null,
  };
  if (liveCodeIndex !== -1) {
    setPanelSelections(previous => {
      const next = [...previous];
      next[liveCodeIndex] = { ...next[liveCodeIndex], ...selection };
      return next;
    });
    return 'updated';
  }
  if (panelConfigs.length >= 4) return 'no_space';
  return addPanel('code', selection) ? 'opened' : 'no_space';
}
