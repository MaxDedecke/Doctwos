/**
 * Kopplung des Link-Managers an die Auswahl der anderen Panels (D-5, PS-30).
 *
 * Ist im Code- oder Dokument-Panel etwas gewählt, zeigt der Link-Manager nur die Verknüpfungen, an denen es beteiligt
 * ist: Code über Datei (und Quelle), ein gewähltes Objekt über seinen Namen in dieser Datei, Dokumente über
 * Wissensquelle und Index-Pfad.
 */
import type { CodeRef } from './linkManagerTypes';
import type { PanelSelection } from './panelHistory';

export interface LinkFocus {
  kind: 'code' | 'doc';
  label: string;
  filePath: string;
  sourceId: string | null;
  entityName: string | null;
}

export interface FocusableSide {
  label: string;
  codeRef?: CodeRef | null;
  docSourceId?: number | string | null;
  docPath?: string | null;
  url?: string | null;
}

const basePath = (path: string) => path.split('#')[0];
const sameSource = (a: number | string | null | undefined, b: string | null) => b == null || a == null || String(a) === b;

export function linkFocusFromSelection(selection: PanelSelection | null | undefined): LinkFocus | null {
  if (!selection) return null;
  const { selectedFile, selectedDoc, selectedEntity } = selection;
  if (selectedFile) {
    const entity = selectedEntity?.file_path === selectedFile ? selectedEntity : null;
    return {
      kind: 'code',
      label: entity?.name ?? selectedFile.split('/').pop() ?? selectedFile,
      filePath: basePath(selectedFile),
      sourceId: selectedDoc?.id != null ? String(selectedDoc.id) : entity?.source_id != null ? String(entity.source_id) : null,
      entityName: entity?.name ?? null,
    };
  }
  if (selectedDoc?.name && selectedDoc.id != null) {
    // Webansicht: Die Auswahl trägt die Adresse statt des Index-Pfads; sie passt dann über die URL der Seite.
    const name = selectedDoc.isWebOrigin ? selectedDoc.name : basePath(selectedDoc.name);
    return { kind: 'doc', label: name.split('/').pop() || name, filePath: name, sourceId: String(selectedDoc.id), entityName: null };
  }
  return null;
}

export function sideMatchesFocus(side: FocusableSide, focus: LinkFocus): boolean {
  if (focus.kind === 'code') {
    const ref = side.codeRef;
    if (!ref || basePath(ref.file_path) !== focus.filePath || !sameSource(ref.source_id, focus.sourceId)) return false;
    return !focus.entityName || side.label === focus.entityName;
  }
  if (side.url && side.url === focus.filePath) return true;
  return side.docPath != null && basePath(side.docPath) === focus.filePath && String(side.docSourceId ?? '') === focus.sourceId;
}

export function linkMatchesFocus(link: { left: FocusableSide; right: FocusableSide }, focus: LinkFocus | null): boolean {
  return !focus || sideMatchesFocus(link.left, focus) || sideMatchesFocus(link.right, focus);
}
