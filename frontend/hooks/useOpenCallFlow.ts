import { useCallback } from 'react';

import type { ShowToast } from '@/components/Toast';
import type { CallFlowData } from '@/lib/callFlow';
import type { CodeEntity } from '@/types/domain';
import type { useWorkspaceLayout } from './useWorkspaceLayout';

type Workspace = ReturnType<typeof useWorkspaceLayout>;

/** Öffnet einen Ablauf im offenen, nicht eingefrorenen Ablauf-Panel oder in einem neuen, solange Platz ist. */
export function useOpenCallFlow({ t, showToast, panelConfigs, panelFrozen, setPanelSelections, addPanel, setActiveMobileTab }: {
  t: (key: string, vars?: Record<string, string | number>) => string;
  showToast: ShowToast;
  panelConfigs: Workspace['panelConfigs'];
  panelFrozen: Workspace['panelFrozen'];
  setPanelSelections: Workspace['setPanelSelections'];
  addPanel: Workspace['addPanel'];
  setActiveMobileTab: Workspace['setActiveMobileTab'];
}) {
  return useCallback((flowData: CallFlowData): boolean => {
    const existingCallGraphIndex = panelConfigs.findIndex((cfg, idx) => cfg === 'callgraph' && !panelFrozen[idx]);

    const entity = flowData.root as unknown as CodeEntity;

    if (existingCallGraphIndex !== -1) {
      setPanelSelections(prev => {
        const next = [...prev];
        next[existingCallGraphIndex] = {
          ...next[existingCallGraphIndex],
          selectedEntity: entity,
          customCallFlow: flowData,
        };
        return next;
      });
      setActiveMobileTab('graph');
      showToast(t('callGraphView.flowLoadedToast', { name: flowData.root.name }), 'success');
      return true;
    }

    if (panelConfigs.length >= 4) {
      showToast(t('chatView.callGraphNoSpace'), 'warning');
      return false;
    }

    const added = addPanel('callgraph', {
      selectedEntity: entity,
      customCallFlow: flowData,
    });
    if (added) {
      setActiveMobileTab('graph');
      showToast(t('callGraphView.flowLoadedToast', { name: flowData.root.name }), 'success');
    }
    return added;
  }, [addPanel, panelConfigs, panelFrozen, setActiveMobileTab, setPanelSelections, showToast, t]);
}
