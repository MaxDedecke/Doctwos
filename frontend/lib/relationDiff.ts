/** Beziehungsänderungen von Import zu Import (backend/api/relation_diffs.py, DRV S6). */
export interface RelationEnd { project_id: number | null; source_id: number | null; file_path: string }
export interface RelationSide { count: number; types: string[] }
export interface RelationChange { kind: 'added' | 'removed' | 'changed'; src: RelationEnd; dst: RelationEnd; before: RelationSide | null; after: RelationSide | null }
export interface RelationDiffSummary {
  pairs_before: number;
  pairs_after: number;
  added: number;
  removed: number;
  changed: number;
  baseline: boolean;
  listed_per_kind: number;
}
export interface RelationDiff { id: number; project_id: number | null; created_at: string | null; summary: RelationDiffSummary; changes?: RelationChange[] }

/** Arten, die vorher und nachher unterschiedlich sind („+COPY −CALL“). */
export function typeDelta(change: RelationChange): { added: string[]; removed: string[] } {
  const before = new Set(change.before?.types ?? []);
  const after = new Set(change.after?.types ?? []);
  return { added: [...after].filter(type => !before.has(type)), removed: [...before].filter(type => !after.has(type)) };
}
