/**
 * Einzige Quelle für die wählbaren Ansichtsarten (Panel-Typen). Sowohl das
 * Menü "Ansicht hinzufügen" (GlobalSearch) als auch der Typ-Umschalter innerhalb
 * einer Ansicht (PanelRenderer) lesen diese Liste, damit beide immer dieselben
 * Ansichten anbieten. Reihenfolge = Reihenfolge in beiden Menüs.
 */
export const PANEL_VIEW_TYPES = [
  'chat',
  'code',
  'doc',
  'graph',
  'callgraph',
  'dropview',
  'webview',
  'linkmanager',
  'insights',
  'analytics',
] as const;

export type PanelViewType = (typeof PANEL_VIEW_TYPES)[number];

/**
 * Der Link-Manager steht nur bereit, wenn das Feature aktiv und der Nutzer Admin ist; die Auswertung nur für Admins
 * und Nutzer mit dem Recht „Auswertung“ (E-30).
 */
export function getAvailablePanelViewTypes(options: { linkManagerEnabled: boolean; analyticsEnabled?: boolean }): PanelViewType[] {
  return PANEL_VIEW_TYPES.filter((type) => (type !== 'linkmanager' || options.linkManagerEnabled)
    && (type !== 'analytics' || options.analyticsEnabled === true));
}
