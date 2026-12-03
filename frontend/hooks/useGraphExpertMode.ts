import { useCallback, useRef, useState } from 'react';

const STORAGE_KEY = 'codena.graph.expertMode';

/**
 * Expertenmodus der Graph-Übersicht (DRV M16, „alle Daten anzeigen“): auch Objekte ohne Verknüpfung, Dateien statt
 * Gruppen-Knoten und keine ausgeblendeten Typen. Die Obergrenze der Übersicht (KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES)
 * bleibt; was sie abschneidet, meldet der Hinweis über der Übersicht. Der Ref liest `loadOverview` ohne neue Abhängigkeit.
 */
export function useGraphExpertMode() {
  const [expert, setExpert] = useState(() => {
    try { return localStorage.getItem(STORAGE_KEY) === 'on'; } catch { return false; }
  });
  const expertRef = useRef(expert);

  const toggleExpert = useCallback((apply: (next: boolean) => void) => {
    const next = !expertRef.current;
    expertRef.current = next;
    setExpert(next);
    try { localStorage.setItem(STORAGE_KEY, next ? 'on' : 'off'); } catch { /* privater Modus */ }
    apply(next);
  }, []);

  const addExpertParams = useCallback((params: URLSearchParams) => {
    if (!expertRef.current) return;
    params.set('include_isolated', 'true');
    params.set('group', 'false');
  }, []);

  return { expert, expertRef, toggleExpert, addExpertParams };
}
