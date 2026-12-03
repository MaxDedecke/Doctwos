"""Beziehungen eines Projekts mit dem vorigen Import vergleichen (DRV-Abgleich S6).

Am Ende jedes Syncs (neben ``rebuild_code_file_edges``) fasst ``record_relation_diff`` alle Code-Beziehungen des
Projekts zu Dateikanten zusammen (Quelle, Ziel, Anzahl, Arten), vergleicht sie mit dem gespeicherten Stand und
schreibt die Unterschiede als ``RelationDiff``. Beim ersten Lauf entsteht nur der Ausgangsstand. Je Art werden
höchstens ``LISTED_PER_KIND`` Änderungen mit Einzelheiten gespeichert (die größten zuerst), gezählt werden alle;
je Projekt bleiben die letzten ``KEEP_DIFFS`` Vergleiche.
"""

import json
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

LISTED_PER_KIND = 300
KEEP_DIFFS = 50
_TEMP = "_codena_relation_pairs"

_NEW_PAIRS = f"""
CREATE TEMP TABLE {_TEMP} AS
SELECT coalesce(s.project_id, 0) AS sp, coalesce(s.source_id, 0) AS ss, s.file_path AS sf,
       coalesce(d.project_id, 0) AS dp, coalesce(d.source_id, 0) AS ds, d.file_path AS df,
       count(*)::int AS edge_count, array_agg(DISTINCT e.type ORDER BY e.type)::varchar[] AS types
FROM code_edges e
JOIN code_entities s ON s.id = e.src_entity_id
JOIN code_entities d ON d.id = e.dst_entity_id
WHERE {{scope}}
  AND NOT (s.file_path = d.file_path AND coalesce(s.source_id, 0) = coalesce(d.source_id, 0)
           AND coalesce(s.project_id, 0) = coalesce(d.project_id, 0))
GROUP BY 1, 2, 3, 4, 5, 6
"""

_DIFF = f"""
WITH old AS (SELECT * FROM relation_pairs WHERE project_key = :key),
diff AS (
    SELECT coalesce(n.sp, o.sp) AS sp, coalesce(n.ss, o.ss) AS ss, coalesce(n.sf, o.sf) AS sf,
           coalesce(n.dp, o.dp) AS dp, coalesce(n.ds, o.ds) AS ds, coalesce(n.df, o.df) AS df,
           o.edge_count AS before_count, o.types AS before_types,
           n.edge_count AS after_count, n.types AS after_types,
           CASE WHEN o.sf IS NULL THEN 'added' WHEN n.sf IS NULL THEN 'removed' ELSE 'changed' END AS kind
    FROM {_TEMP} n
    FULL OUTER JOIN old o
      ON o.sp = n.sp AND o.ss = n.ss AND o.sf = n.sf AND o.dp = n.dp AND o.ds = n.ds AND o.df = n.df
    WHERE o.sf IS NULL OR n.sf IS NULL OR o.edge_count <> n.edge_count OR o.types <> n.types
),
ranked AS (
    SELECT diff.*, count(*) OVER (PARTITION BY kind) AS kind_total,
           row_number() OVER (
               PARTITION BY kind
               ORDER BY abs(coalesce(after_count, 0) - coalesce(before_count, 0)) DESC, sf, df) AS r
    FROM diff
)
SELECT * FROM ranked WHERE r <= :listed ORDER BY kind, r
"""


def _end(project: int, source: int, path: str) -> dict:
    return {"project_id": project or None, "source_id": source or None, "file_path": path}


def _side(count, types) -> Optional[dict]:
    return {"count": count, "types": list(types or [])} if count is not None else None


def record_relation_diff(db: Session, project_id: Optional[int]) -> Optional[int]:
    """Vergleicht den Beziehungsstand mit dem vorigen Import; Rückgabe: ID des neuen Vergleichs oder None.

    Läuft in der Transaktion des Aufrufers (wie ``rebuild_code_file_edges``); die Sperre hält zwei gleichzeitig
    endende Syncs eines Projekts auseinander.
    """
    key = project_id or 0
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('relation_pairs'), :key)"), {"key": key})
    scope = "e.project_id IS NULL" if project_id is None else "e.project_id = :project_id"
    db.execute(text(f"DROP TABLE IF EXISTS {_TEMP}"))
    db.execute(text(_NEW_PAIRS.format(scope=scope)), {"project_id": project_id})
    before = db.execute(
        text("SELECT count(*) FROM relation_pairs WHERE project_key = :key"), {"key": key}
    ).scalar()
    after = db.execute(text(f"SELECT count(*) FROM {_TEMP}")).scalar()
    baseline = (
        db.execute(
            text("SELECT 1 FROM relation_diffs WHERE project_id IS NOT DISTINCT FROM :pid LIMIT 1"),
            {"pid": project_id},
        ).first()
        is None
    )
    rows = (
        []
        if baseline
        else db.execute(text(_DIFF), {"key": key, "listed": LISTED_PER_KIND}).mappings().all()
    )
    totals = {"added": 0, "removed": 0, "changed": 0}
    for row in rows:
        totals[row["kind"]] = int(row["kind_total"])
    db.execute(text("DELETE FROM relation_pairs WHERE project_key = :key"), {"key": key})
    db.execute(
        text(
            "INSERT INTO relation_pairs (project_key, sp, ss, sf, dp, ds, df, edge_count, types) "
            f"SELECT :key, sp, ss, sf, dp, ds, df, edge_count, types FROM {_TEMP}"
        ),
        {"key": key},
    )
    db.execute(text(f"DROP TABLE {_TEMP}"))
    if not baseline and not any(totals.values()):
        return None
    changes = [
        {
            "kind": row["kind"],
            "src": _end(row["sp"], row["ss"], row["sf"]),
            "dst": _end(row["dp"], row["ds"], row["df"]),
            "before": _side(row["before_count"], row["before_types"]),
            "after": _side(row["after_count"], row["after_types"]),
        }
        for row in rows
    ]
    summary = {
        "pairs_before": int(before or 0),
        "pairs_after": int(after or 0),
        **totals,
        "baseline": baseline,
        "listed_per_kind": LISTED_PER_KIND,
    }
    diff_id = db.execute(
        text(
            "INSERT INTO relation_diffs (project_id, summary, changes) "
            "VALUES (:pid, CAST(:summary AS json), CAST(:changes AS json)) RETURNING id"
        ),
        {"pid": project_id, "summary": _json(summary), "changes": _json(changes)},
    ).scalar()
    db.execute(
        text(
            "DELETE FROM relation_diffs WHERE project_id IS NOT DISTINCT FROM :pid AND id NOT IN ("
            "SELECT id FROM relation_diffs WHERE project_id IS NOT DISTINCT FROM :pid "
            "ORDER BY id DESC LIMIT :keep)"
        ),
        {"pid": project_id, "keep": KEEP_DIFFS},
    )
    return diff_id


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False)
