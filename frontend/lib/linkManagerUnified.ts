/** Gemeinsame Zeile des Link-Managers für Code↔Doku- und Wissensverknüpfungen. */
import type { DocLocation } from './docLocation';
import { getEntityTypeLabel, type GraphLocale } from './graphTaxonomy';
import { isCodeLinkSide, knowledgeRelationshipKind, type LinkRelationshipKind } from './linkRelationshipKind';
import type { CodeRef, EntityDocLink, KnowledgeLink } from './linkManagerTypes';

type Translate = (key: string, vars?: Record<string, string | number>) => string;

export interface UnifiedSide {
  label: string;
  caption?: string | null;
  sourceType?: string | null;
  url?: string | null;
  icon?: 'code';
  codeRef?: CodeRef | null;
  docSourceId?: number | string | null;
  location?: DocLocation | null;
  /** Der bewertete Abschnitt wurde bei einem Re-Index entfernt; die Begründung ist nicht nachprüfbar. */
  sectionMissing?: boolean;
  /** Index-Pfad der Dokumentseite; koppelt den Link-Manager an das Dokument-Panel (D-5). */
  docPath?: string | null;
}

export interface UnifiedLink {
  id: string;
  kind: 'entity' | 'knowledge';
  relationshipKind: LinkRelationshipKind;
  rawId: number;
  left: UnifiedSide;
  right: UnifiedSide;
  score: number | null;
  linkType: string;
  direction?: 'directed' | 'undirected' | 'bidirectional';
  status: string;
  context: string | null;
  createdBy: string;
}

export function buildUnifiedLinks(entityLinks: EntityDocLink[], knowledgeLinks: KnowledgeLink[], t: Translate, language: GraphLocale): UnifiedLink[] {
  const fromEntity: UnifiedLink[] = entityLinks.map(l => ({
    id: `e-${l.id}`,
    kind: 'entity',
    relationshipKind: 'codeDoc',
    rawId: l.id,
    left: {
      label: l.entity?.name ?? t('linkManagerView.entityFallbackName', { id: l.entity_id }),
      caption: `${getEntityTypeLabel(l.entity?.type, language)}${l.entity?.file_path ? ' · ' + l.entity.file_path : ''}${(l.entity_line ?? l.entity?.start_line) ? ':' + (l.entity_line ?? l.entity?.start_line) : ''}`,
      icon: 'code',
      codeRef: l.entity
        ? { file_path: l.entity.file_path, line: l.entity_line ?? l.entity.start_line ?? null, source_id: l.entity.source_id ?? null }
        : null,
    },
    right: { label: l.doc_title, sourceType: l.source_type, url: l.doc_url, docSourceId: l.doc_source_id ?? null, location: l.doc_location ?? null, sectionMissing: l.section_missing ?? false, docPath: l.doc_path ?? null },
    score: l.score,
    linkType: l.link_type,
    direction: l.direction,
    status: l.status,
    context: l.context,
    createdBy: l.created_by,
  }));
  const fromKnowledge: UnifiedLink[] = knowledgeLinks.map(l => ({
    id: `k-${l.id}`,
    kind: 'knowledge',
    relationshipKind: knowledgeRelationshipKind(l.source_a, l.source_b),
    rawId: l.id,
    left: {
      label: l.source_a.title, caption: l.source_a.type, icon: isCodeLinkSide(l.source_a) ? 'code' : undefined, sourceType: l.source_a.source_type, url: l.source_a.url,
      codeRef: l.source_a.code_ref ?? null, docSourceId: l.source_a.doc_source_id ?? null, location: l.source_a.doc_location ?? null, docPath: l.source_a.doc_path ?? null,
    },
    right: {
      label: l.source_b.title, caption: l.source_b.type, icon: isCodeLinkSide(l.source_b) ? 'code' : undefined, sourceType: l.source_b.source_type, url: l.source_b.url,
      codeRef: l.source_b.code_ref ?? null, docSourceId: l.source_b.doc_source_id ?? null, location: l.source_b.doc_location ?? null, docPath: l.source_b.doc_path ?? null,
    },
    score: l.score,
    linkType: l.link_type,
    direction: l.direction,
    status: l.status,
    context: l.context,
    createdBy: l.created_by,
  }));
  return [...fromEntity, ...fromKnowledge].sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
}
