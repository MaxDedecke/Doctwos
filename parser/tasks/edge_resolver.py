"""
parser/tasks/edge_resolver.py
================================
Pass 2 (Plan §6.4, docs/ENTSCHEIDUNGEN.md E-1/E-2): löst globale Kantenarten
(CALL/COPY) über `dst_name` und geerbte Copybook-USES pfadgenau auf, sobald ihr Ziel
existiert — ohne Reparse. Läuft synchron am Ende jedes `GitConnector.sync()`
(kein eigener Celery-Task nötig, es ist ein einzelner beschränkter Query plus
ein paar UPDATEs, kein Hintergrundlauf im Sinne von link_builder.py).

Braucht das nicht nur, weil ein CALL 'B' aus Programm A geparst wird, bevor B
selbst an der Reihe ist (alphabetische/Dateisystem-Reihenfolge) — auch beim
inkrementellen Sync bleibt eine Kante so lange unresolved, bis ihr Ziel zum
ersten Mal geparst wurde, unabhängig davon, wie viele Syncs dazwischen liegen.

Rein programmlokale Kantenarten (PERFORM/GOTO/USES, `scope_entity_id` gesetzt)
sind hier absichtlich außen vor — die sind laut E-1 schon beim Parsen
vollständig auflösbar (parser/structure_persist.py) und dürfen NIE global über
dst_name gejoint werden (Paragraphen-/Feldnamen wie „INIT-PARA"/„WS-STATUS"
sind in hunderten Programmen gleich benannt).
"""

from __future__ import annotations

import posixpath
from collections import defaultdict
from pathlib import Path

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from cobol.copybook import strip_copybook_extension
from core.model import Entity, ParseResult, ParsedEdge
from core.external_targets import classify_external
from core.doc_resolution import (
    RESOLUTION_TARGET_TYPES,
    DOC_EDGE_TYPES,
    FILE_ROOT_TYPES,
    resolve_documentation_edges,
)
from core.resource_resolution import RESOURCE_EDGE_TYPES, resolve_resource_edges
from java.resolution import resolve_global_edges as resolve_java_global_edges
from codena_models.database import CodeEdge, CodeEntity
from codena_models.language_profile import (
    CALLABLE_TYPES,
    NAME_EDGE_TYPES,
    NAME_TARGET_TYPES,
    name_target_types,
)
from maven.workspace import resolve_scoped_java
from tasks.cics_resolver import derive_dataset_assignments, resolve_map_edges
from tasks.framework_resolver import resolve_framework_edges
from tasks.resolver_rows import (
    EdgeRow,
    EntityRow,
    bulk_update_edges,
    bulk_update_entity_meta,
    load_edge_rows,
    load_entity_rows,
    meta_checksum,
)
from tasks.schema_resolver import resolve_schema_edges

# Zieltypen je Kantenart und Sprache stehen im Sprachprofil (`name_target_types`): CALL trifft jede aufrufbare
# Einheit (COBOL-Programm, Assembler-CSECT/ENTRY), COPY je Sprache Copybook oder Assembler-Member. Getrennt statt
# über einen gemeinsamen Namensindex, damit ein Programm und ein gleichnamiges Copybook sich nicht verdecken.
# Datenreferenzen auf Copybook-Felder: "USES" (ungerichtet) sowie die gerichteten
# READS/WRITES (Zugriffsrichtung, O-Reihe zur COBOL-Datenzugriffsklassifikation).
_DATA_REFERENCE_EDGE_TYPES = ("USES", "READS", "WRITES")
# Große Metadaten, die der jeweilige Auflöser nicht liest. Die Framework-Ableitung braucht
# zusätzlich data_flow und die Annotationen (java/injection.py, java/lambda_dispatch.py).
UNREAD_FRAMEWORK_ENTITY_META = frozenset(
    {"return_expressions", "exception_flow", "signature", "source_kind"}
)
UNREAD_JAVA_ENTITY_META = UNREAD_FRAMEWORK_ENTITY_META | {
    "data_flow",
    "annotation_details",
    "annotations",
}
UNREAD_JAVA_EDGE_META = frozenset({"argument_refs", "argument_expressions", "control_path"})
_JAVA_LANGUAGE = CodeEntity.meta_json["language"].as_string() == "java"


def java_entity_rows(db: Session, source_id: int, drop: frozenset[str]) -> list[EntityRow]:
    """Java-Elemente und was ihre Auflösung sonst braucht; Konfigurationseinträge bleiben draußen."""
    return load_entity_rows(
        db,
        CodeEntity.source_id == source_id,
        or_(_JAVA_LANGUAGE, CodeEntity.type.in_(("package", "module", "maven_project"))),
        drop=drop,
        keep_full=frozenset({"maven_project"}),
    )


def java_edge_rows(db: Session, source_id: int) -> list[EdgeRow]:
    java_sources = db.query(CodeEntity.id).filter(CodeEntity.source_id == source_id, _JAVA_LANGUAGE)
    return load_edge_rows(
        db,
        CodeEdge.source_id == source_id,
        CodeEdge.src_entity_id.in_(java_sources),
        drop=UNREAD_JAVA_EDGE_META,
    )


def resolution_entity_rows(db: Session, source_id: int) -> list[EntityRow]:
    """Für Auflöser ohne Bezug zu Konfigurationsschlüsseln: alles außer `property`."""
    return load_entity_rows(
        db,
        CodeEntity.source_id == source_id,
        CodeEntity.type != "property",
        drop=UNREAD_JAVA_ENTITY_META,
    )


def _resolve_name_edges(db: Session, source_id: int) -> int:
    """Löst offene Namenskanten (CALL/COPY/USES_MACRO, Zieltypen aus dem Sprachprofil) und
    Copybook-Datenreferenzkanten (USES/READS/WRITES) dieser Quelle auf. Nur bei GENAU
    EINEM Treffer (E-1/E-2 „kein Raten“) — ein Namenskonflikt (z.B. zwei
    gleich benannte Programme im selben Repo) bleibt bewusst unresolved statt
    falsch verdrahtet zu werden. Gibt die Anzahl neu aufgelöster Kanten zurück;
    der öffentliche Resolver übernimmt den gemeinsamen Commit für COBOL und
    Java."""
    candidates = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.resolution == "unresolved",
            CodeEdge.dst_entity_id.is_(None),
            CodeEdge.type.in_((*NAME_EDGE_TYPES, *_DATA_REFERENCE_EDGE_TYPES)),
        )
        .all()
    )
    if not candidates:
        return 0

    by_variant_type_and_name: dict[tuple[str, str, str], list[CodeEntity]] = {}
    targets = (
        db.query(CodeEntity)
        .filter(CodeEntity.source_id == source_id, CodeEntity.type.in_(sorted(NAME_TARGET_TYPES)))
        .all()
    )
    for row in targets:
        by_variant_type_and_name.setdefault(
            (row.variant_key, row.type, row.name.upper()), []
        ).append(row)

    resolved = 0
    assembler_fields: tuple[dict, dict] | None = None
    for edge in candidates:
        if edge.type in _DATA_REFERENCE_EDGE_TYPES:
            meta = edge.meta_json or {}
            if meta.get("language") == "assembler":
                if assembler_fields is None:
                    assembler_fields = _assembler_fields(db, source_id)
                target = _assembler_field(edge, meta, *assembler_fields)
                if target is not None:
                    edge.dst_entity_id = target.id
                    edge.resolution = "resolved"
                    resolved += 1
                continue
            target_qname = meta.get("target_qualified_name")
            target_path = meta.get("copybook_path")
            if not target_qname or not target_path:
                continue
            matches = (
                db.query(CodeEntity)
                .filter(
                    CodeEntity.source_id == source_id,
                    CodeEntity.type == "data_item",
                    CodeEntity.variant_key == edge.variant_key,
                    CodeEntity.file_path == target_path,
                    CodeEntity.qualified_name == target_qname,
                )
                .all()
            )
            if len(matches) == 1:
                edge.dst_entity_id = matches[0].id
                edge.resolution = "resolved"
                resolved += 1
            continue
        meta = edge.meta_json or {}
        dst_name = strip_copybook_extension(edge.dst_name) if edge.type == "COPY" else edge.dst_name
        matches = [
            row
            for target_type in sorted(name_target_types(edge.type, meta.get("language")))
            for row in by_variant_type_and_name.get(
                (edge.variant_key, target_type, dst_name.upper()), []
            )
        ]
        target_path = meta.get("target_path") if edge.type == "COPY" else None
        if len(matches) > 1 and target_path:
            matches = [row for row in matches if row.file_path == target_path]
        if len(matches) == 1:
            edge.dst_entity_id = matches[0].id
            edge.resolution = "resolved"
            resolved += 1

    return resolved


def _assembler_fields(db: Session, source_id: int) -> tuple[dict, dict]:
    """Felder nach (Variante, Name) und welche Makros eine Makrodefinition aufruft (für Satzaufbauten in Makros,
    die ein anderes Makro holt: ``IECDSECS`` ruft ``IECSDSL1``)."""
    rows = (
        db.query(CodeEntity)
        .filter(CodeEntity.source_id == source_id, CodeEntity.type == "asm_field")
        .all()
    )
    fields: dict[tuple[str, str], list[CodeEntity]] = {}
    for row in rows:
        fields.setdefault((row.variant_key, row.name.upper()), []).append(row)
    macro_calls: dict[tuple[str, str], set[str]] = {}
    pairs = (
        db.query(CodeEntity.variant_key, CodeEntity.name, CodeEdge.dst_name)
        .join(CodeEdge, CodeEdge.src_entity_id == CodeEntity.id)
        .filter(
            CodeEntity.source_id == source_id,
            CodeEntity.type == "asm_macro",
            CodeEdge.type == "USES_MACRO",
        )
        .all()
    )
    for variant, name, called in pairs:
        macro_calls.setdefault((variant, name.upper()), set()).add(called.upper())
    return fields, macro_calls


def _assembler_field(
    edge: CodeEdge,
    meta: dict,
    fields: dict[tuple[str, str], list[CodeEntity]],
    macro_calls: dict[tuple[str, str], set[str]],
) -> CodeEntity | None:
    """Feld eines ``COPY``-Members oder Makro-Satzaufbaus für einen Assembler-Datenzugriff (``assembler/access.py``).

    Nur Member, die die Datei per ``COPY`` holt, und Makros, die sie direkt oder über andere Makros aufruft; bei
    mehreren Treffern entscheidet der Dummy-Abschnitt eines aktiven ``USING``. Genau ein Treffer oder keiner (E-1).
    """
    members = {
        str(name).upper()
        for name in [*(meta.get("copy_members") or []), *(meta.get("macro_members") or [])]
    }
    if not members:
        return None
    pending = list(members)
    while pending:  # Makros, die ein aufgerufenes Makro seinerseits aufruft
        for called in macro_calls.get((edge.variant_key, pending.pop()), ()):
            if called not in members:
                members.add(called)
                pending.append(called)
    matches = [
        row
        for row in fields.get((edge.variant_key, edge.dst_name.upper()), [])
        if Path(row.file_path or "").stem.upper() in members
    ]
    if len(matches) > 1:
        targets = {str(name).upper() for name in meta.get("using_targets") or []}
        narrowed = [
            row
            for row in matches
            if any(f"::{target}." in (row.qualified_name or "").upper() for target in targets)
        ]
        matches = narrowed or matches
    return matches[0] if len(matches) == 1 else None


def _java_parse_results(
    entities: list, edges: list
) -> list[tuple[ParseResult, list, list[ParsedEdge]]]:
    """Rebuild the Java resolver's DB-free input from persisted rows.

    This is deliberately a small adapter rather than a second Java resolver:
    it lets resume/reparse runs resolve against unchanged files that were not
    parsed in the current sync as well as files just written by the connector.
    """
    by_id = {entity.id: entity for entity in entities}
    by_variant_path: dict[tuple[str, str], list[CodeEntity]] = defaultdict(list)
    for entity in entities:
        if (entity.meta_json or {}).get("language") == "java":
            by_variant_path[(entity.variant_key, entity.file_path)].append(entity)

    edges_by_source: dict[tuple[str, str], list[CodeEdge]] = defaultdict(list)
    for edge in edges:
        source = by_id.get(edge.src_entity_id)
        if source is None or (source.meta_json or {}).get("language") != "java":
            continue
        edges_by_source[(edge.variant_key, source.file_path)].append(edge)

    results: list[tuple[ParseResult, list[CodeEdge], list[ParsedEdge]]] = []
    for (variant_key, path), file_entities in sorted(by_variant_path.items()):
        # Package entities are shared by files.  Include the package parent of
        # this file's declarations so package/import resolution remains valid
        # even when that package row was first persisted by another file.
        included = {entity.id: entity for entity in file_entities}
        for entity in file_entities:
            parent = by_id.get(entity.parent_id)
            if parent is not None and parent.type in {"package", "module"}:
                included[parent.id] = parent

        shared_entities = [
            Entity(
                type=entity.type,
                name=entity.name,
                start_line=entity.start_line or 1,
                end_line=entity.end_line or entity.start_line or 1,
                qualified_name=entity.qualified_name,
                # Geteilte Pakete/Module gehören mehreren Dateien, ihre Metadaten also je Kopie.
                meta=dict(entity.meta_json or {})
                if entity.type in {"package", "module"}
                else entity.meta_json
                if entity.meta_json is not None
                else {},
                parent_qualified_name=(
                    by_id[entity.parent_id].qualified_name if entity.parent_id in by_id else None
                ),
            )
            for entity in included.values()
        ]
        persisted_edges = edges_by_source.get((variant_key, path), [])
        parsed_edges: list[ParsedEdge] = []
        for edge in persisted_edges:
            source = by_id[edge.src_entity_id]
            scope = by_id.get(edge.scope_entity_id) if edge.scope_entity_id else None
            parsed_edges.append(
                ParsedEdge(
                    type=edge.type,
                    src_name=source.qualified_name or source.name,
                    dst_name=edge.dst_name,
                    resolution=edge.resolution,
                    src_start_line=edge.src_start_line,
                    src_end_line=edge.src_end_line,
                    scope=scope.qualified_name if scope else None,
                    meta=edge.meta_json if edge.meta_json is not None else {},
                )
            )
        result = ParseResult(
            program_name=Path(path).stem or path,
            path=path,
            source_format="free",
            variant_key=variant_key,
            entities=shared_entities,
            edges=parsed_edges,
        )
        results.append((result, persisted_edges, parsed_edges))
    return results


def _resolve_java_edges(db: Session, source_id: int) -> int:
    entities = java_entity_rows(db, source_id, UNREAD_JAVA_ENTITY_META)
    edges = java_edge_rows(db, source_id)
    result_pairs = _java_parse_results(entities, edges)
    if not result_pairs:
        return 0
    for row in entities:
        row.checksum = meta_checksum(row.meta_json)
    for edge in edges:
        edge.checksum = meta_checksum(edge.meta_json)

    resolved = resolve_scoped_java(
        [p[0] for p in result_pairs],
        [row for row in entities if row.type == "maven_project"],
        resolve_java_global_edges,
    )

    # Nur Pakete/Module sind Kopien, alle anderen Metadaten hat der Auflöser direkt an der Zeile
    # geändert.
    containers = {
        (row.variant_key, row.file_path, row.qualified_name): row
        for row in entities
        if row.type in {"package", "module"}
    }
    for result, _, _ in result_pairs:
        for entity in result.entities:
            if entity.type in {"package", "module"}:
                row = containers.get((result.variant_key, result.path, entity.qualified_name))
                if row is not None:
                    row.meta_json = entity.meta
    db.flush()
    bulk_update_entity_meta(
        db,
        [
            (row.id, row.meta_json)
            for row in entities
            if row.type != "maven_project" and meta_checksum(row.meta_json) != row.checksum
        ],
        UNREAD_JAVA_ENTITY_META,
    )

    wanted = {
        (result.variant_key, (parsed.meta or {}).get("target_qualified_name"))
        for result, _, parsed_edges in result_pairs
        for parsed in parsed_edges
        if (parsed.meta or {}).get("target_qualified_name")
    }
    entity_by_variant_qname: dict[tuple[str, str], list[EntityRow]] = defaultdict(list)
    for row in entities:
        if (row.variant_key, row.qualified_name) in wanted:
            entity_by_variant_qname[(row.variant_key, row.qualified_name)].append(row)

    updates: list[tuple] = []
    for result, persisted_edges, parsed_edges in result_pairs:
        for persisted, parsed in zip(persisted_edges, parsed_edges):
            target_qname = (parsed.meta or {}).get("target_qualified_name")
            target_path = (parsed.meta or {}).get("target_file_path")
            target_matches = (
                entity_by_variant_qname.get((result.variant_key, target_qname), [])
                if target_qname
                else []
            )
            if target_path:
                target_matches = [
                    entity for entity in target_matches if entity.file_path == target_path
                ]
            dst_entity_id, resolution = persisted.dst_entity_id, persisted.resolution
            if parsed.resolution == "resolved" and len(target_matches) == 1:
                dst_entity_id, resolution = target_matches[0].id, "resolved"
            elif parsed.resolution != "resolved":
                dst_entity_id, resolution = None, parsed.resolution
            if (
                dst_entity_id != persisted.dst_entity_id
                or resolution != persisted.resolution
                or meta_checksum(parsed.meta) != persisted.checksum
            ):
                updates.append((persisted.id, dst_entity_id, resolution, parsed.meta))
    bulk_update_edges(db, updates, UNREAD_JAVA_EDGE_META)
    db.expire_all()
    return resolved


def _resolve_xslt_edges(db: Session, source_id: int) -> int:
    """Resolve XSLT module/resource and unambiguous template references.

    XSLT parsing is intentionally file-local.  Includes, imports and XML
    inputs can therefore only be connected after the repository has been
    persisted.  Named templates and match/mode pairs are resolved only when
    exactly one candidate exists; cycles and ambiguous modes remain visible as
    unresolved edges instead of being guessed.
    """
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.resolution == "unresolved",
            CodeEdge.meta_json["language"].as_string() == "xslt",
        )
        .all()
    )
    if not edges:
        return 0
    entities = resolution_entity_rows(db, source_id)

    by_variant_qname: dict[tuple[str, str], list[CodeEntity]] = defaultdict(list)
    templates_by_name: dict[tuple[str, str], list[CodeEntity]] = defaultdict(list)
    templates_by_match_mode: dict[tuple[str, str, str], list[CodeEntity]] = defaultdict(list)
    for entity in entities:
        if entity.qualified_name:
            by_variant_qname[(entity.variant_key, entity.qualified_name)].append(entity)
        if entity.type != "xslt_template":
            continue
        meta = entity.meta_json or {}
        name = meta.get("template_name")
        mode = meta.get("mode") or "#default"
        match = meta.get("match")
        if name:
            templates_by_name[(entity.variant_key, name)].append(entity)
        if match:
            templates_by_match_mode[(entity.variant_key, match, mode)].append(entity)

    resolved = 0
    for edge in edges:
        meta = edge.meta_json or {}
        if meta.get("language") != "xslt":
            continue
        candidates: list[CodeEntity] = []
        target_qname = meta.get("target_qualified_name")
        target_file = meta.get("target_file_path")
        target_type = meta.get("target_entity_type")
        if target_qname and not target_file:
            candidates = [
                entity
                for entity in by_variant_qname.get((edge.variant_key, target_qname), [])
                if not target_type or entity.type == target_type
            ]
        elif target_file:
            candidates = [
                entity
                for entity in entities
                if entity.variant_key == edge.variant_key
                and entity.file_path == target_file
                and (not target_type or entity.type == target_type)
                and (not target_qname or entity.qualified_name == target_qname)
            ]
        elif edge.type == "CALLS_TEMPLATE" and meta.get("template_name"):
            candidates = templates_by_name.get((edge.variant_key, meta["template_name"]), [])
        elif edge.type == "APPLIES_TEMPLATES":
            mode = meta.get("mode") or "#default"
            select = (meta.get("select") or "").strip()
            candidates = templates_by_match_mode.get((edge.variant_key, select, mode), [])

        if len(candidates) == 1:
            edge.dst_entity_id = candidates[0].id
            edge.resolution = "resolved"
            meta["target_qualified_name"] = candidates[0].qualified_name
            meta["resolution_scope"] = "source"
            edge.meta_json = meta
            resolved += 1
    return resolved


def _resolve_markup_edges(db: Session, source_id: int) -> int:
    """Connect only literal repository-relative JSP/HTML resource references.

    Form actions deliberately stay unresolved: mapping a URL to a servlet or
    controller requires framework configuration (O-246), which is not inferred
    from a page alone. Includes and literal links do have a file-level proof.
    """
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.resolution == "unresolved",
            CodeEdge.meta_json["language"].as_string().in_(("jsp", "html")),
        )
        .all()
    )
    if not edges:
        return 0
    entities = resolution_entity_rows(db, source_id)
    resolved = 0
    for edge in edges:
        meta = edge.meta_json or {}
        if meta.get("language") not in {"jsp", "html"}:
            continue
        target_file = meta.get("target_file_path")
        if not target_file:
            continue
        target_type = meta.get("target_entity_type")
        candidates = [
            entity
            for entity in entities
            if entity.variant_key == edge.variant_key
            and entity.file_path == target_file
            and (not target_type or entity.type == target_type)
        ]
        if len(candidates) == 1:
            edge.dst_entity_id = candidates[0].id
            edge.resolution = "resolved"
            meta["target_qualified_name"] = candidates[0].qualified_name
            meta["resolution_scope"] = "source"
            edge.meta_json = meta
            resolved += 1
    return resolved


def _resolve_shell_edges(db: Session, source_id: int) -> int:
    """Resolve literal script/XSLT paths and unambiguous Java main classes."""
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.resolution == "unresolved",
            CodeEdge.meta_json["language"].as_string() == "shell",
        )
        .all()
    )
    if not edges:
        return 0
    entities = resolution_entity_rows(db, source_id)
    resolved = 0
    for edge in edges:
        meta = edge.meta_json or {}
        if meta.get("language") != "shell":
            continue
        target_file = meta.get("target_file_path")
        target_qname = meta.get("target_qualified_name")
        target_type = meta.get("target_entity_type")
        candidates = [
            entity
            for entity in entities
            if entity.variant_key == edge.variant_key
            and (
                (target_file and entity.file_path == target_file)
                or (target_qname and entity.qualified_name == target_qname)
            )
            and (not target_type or entity.type == target_type)
        ]
        if len(candidates) == 1:
            edge.dst_entity_id = candidates[0].id
            edge.resolution = "resolved"
            meta["target_qualified_name"] = candidates[0].qualified_name
            meta["resolution_scope"] = "source"
            edge.meta_json = meta
            resolved += 1
    return resolved


_JCL_PROC_EXTENSIONS = frozenset({"PRC", "PROC"})
_JCL_PROC_FILE_EXTENSIONS = frozenset({".PRC", ".PROC"})


def _resolve_jcl_edges(db: Session, source_id: int) -> int:
    """Resolve literal JCL PGM/PROC targets within one source and variant."""
    has_executes = (
        db.query(CodeEdge.id)
        .filter(CodeEdge.source_id == source_id, CodeEdge.type == "EXECUTES")
        .first()
    )
    if has_executes is None:
        return 0
    entities = resolution_entity_rows(db, source_id)
    # Prozedur-Aufrufe werden bei jedem Lauf neu entschieden, damit eine Regeländerung auch frühere
    # (z. B. auf die eigene Prozedur gerichtete) Auflösungen korrigiert.
    for stale in (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.type == "EXECUTES",
            CodeEdge.resolution == "resolved",
        )
        .all()
    ):
        stale_meta = stale.meta_json or {}
        if (
            stale_meta.get("language") == "jcl"
            and stale_meta.get("target_entity_type") == "jcl_proc"
        ):
            # Auch die lokale Verdrahtung beim Persistieren (gleiche Datei) wird neu entschieden: In einem
            # Bibliotheks-Member ist die gleichnamige `PROC`-Anweisung nicht automatisch das Ziel.
            stale.dst_entity_id = None
            stale.resolution = "unresolved"
            stale.meta_json = {
                k: v
                for k, v in stale_meta.items()
                if k not in {"resolution_scope", "resolution_via", "target_qualified_name"}
            }
    db.flush()
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.type == "EXECUTES",
            CodeEdge.resolution == "unresolved",
        )
        .all()
    )
    by_variant_type_name: dict[tuple[str, str, str], list[CodeEntity]] = defaultdict(list)
    proc_members: dict[tuple[str, str], list[CodeEntity]] = defaultdict(list)
    file_by_entity = {entity.id: entity.file_path for entity in entities}
    for entity in entities:
        key_name = entity.name.upper()
        by_variant_type_name[(entity.variant_key, entity.type, key_name)].append(entity)
        stem, dot, extension = key_name.rpartition(".")
        if entity.type == "jcl_file" and dot and extension in _JCL_PROC_EXTENSIONS:
            proc_members[(entity.variant_key, stem)].append(entity)

    resolved = 0
    for edge in edges:
        meta = edge.meta_json or {}
        if meta.get("language") != "jcl" or meta.get("dynamic_target"):
            continue
        target_type = meta.get("target_entity_type")
        target_name = meta.get("target_program_name") or meta.get("target_proc_name")
        if not target_type or not target_name:
            continue
        # `PGM=` lädt ein Lademodul: jede aufrufbare Einheit, gleich in welcher Sprache geschrieben.
        target_types = CALLABLE_TYPES if target_type == "program" else (target_type,)
        candidates = [
            entity
            for kind in sorted(target_types)
            for entity in by_variant_type_name.get(
                (edge.variant_key, kind, target_name.upper()), []
            )
        ]
        if not candidates and target_type == "jcl_proc":
            # Katalogisierte Prozedur: Die Bibliothekselement-Datei heißt wie die Prozedur (`REPROC.prc`).
            candidates = proc_members.get((edge.variant_key, target_name.upper()), [])
            via = "proc_library_member"
        else:
            via = None
        if len(candidates) > 1 and target_type == "jcl_proc":
            # Mehrere gleichnamige `PROC`-Anweisungen. Reihenfolge wie im JCL: (1) eine Instream-Prozedur
            # im selben Job gewinnt; ein Bibliotheks-Member (`.prc`) ist kein Job und hat keine Instream-Prozeduren.
            # (2) Sonst gilt das Member, das so heißt wie die Prozedur: die Bibliothek sucht nach Membername,
            # nicht nach dem Label der `PROC`-Anweisung (`TRANREPT.prc` beginnt mit `//REPROC PROC`).
            own_file = file_by_entity.get(edge.src_entity_id) or ""
            if posixpath.splitext(own_file)[1].upper() not in _JCL_PROC_FILE_EXTENSIONS:
                candidates = [
                    item for item in candidates if item.file_path == own_file
                ] or candidates
            if len(candidates) > 1:
                member = [
                    item
                    for item in candidates
                    if posixpath.splitext(posixpath.basename(item.file_path))[0].upper()
                    == target_name.upper()
                ]
                candidates = member or candidates
        if len(candidates) == 1:
            edge.dst_entity_id = candidates[0].id
            edge.resolution = "resolved"
            meta["target_qualified_name"] = candidates[0].qualified_name
            meta["resolution_scope"] = "source"
            if via:
                meta["resolution_via"] = via
            edge.meta_json = meta
            resolved += 1
    return resolved


_MAVEN_DECLARATION_EDGES = ("CONTAINS_MODULE", "DEPENDS_ON", "USES_PLUGIN", "DECLARES_SOURCE_ROOT")


def _resolve_maven_edges(db: Session, source_id: int) -> int:
    """Maven-Kanten zeigen auf die Deklaration derselben POM (Modul, Abhängigkeit, Plugin, Quellverzeichnis).

    Diese Entity existiert immer; die Kante ist damit aufgelöst. Zusätzlich wird belegt vermerkt, ob die
    Deklaration auf ein Projekt im selben Quellstand zeigt: eine Abhängigkeit mit gleicher `groupId:artifactId`
    oder ein Modul, dessen POM unter dem Modulpfad liegt (`meta.internal_project`). Das Kantenziel bleibt die
    Deklaration; es wird nichts geraten (mehrdeutige Koordinaten bleiben ohne Vermerk)."""
    edges = (
        db.query(CodeEdge)
        .filter(CodeEdge.source_id == source_id, CodeEdge.type.in_(_MAVEN_DECLARATION_EDGES))
        .all()
    )
    edges = [edge for edge in edges if (edge.meta_json or {}).get("language") == "maven"]
    if not edges:
        return 0
    entities = (
        db.query(CodeEntity)
        .filter(CodeEntity.source_id == source_id, CodeEntity.type.like("maven_%"))
        .all()
    )
    by_qname: dict[tuple[str, str], list[CodeEntity]] = defaultdict(list)
    projects_by_coordinates: dict[tuple[str, str, str], list[CodeEntity]] = defaultdict(list)
    projects_by_path: dict[tuple[str, str], list[CodeEntity]] = defaultdict(list)
    for entity in entities:
        by_qname[(entity.variant_key, entity.qualified_name)].append(entity)
        if entity.type == "maven_project":
            meta = entity.meta_json or {}
            projects_by_coordinates[
                (
                    entity.variant_key,
                    meta.get("group_id") or "",
                    meta.get("artifact_id") or entity.name,
                )
            ].append(entity)
            projects_by_path[(entity.variant_key, entity.file_path)].append(entity)

    def unique(candidates: list[CodeEntity]) -> CodeEntity | None:
        return candidates[0] if len(candidates) == 1 else None

    resolved = 0
    for edge in edges:
        meta = dict(edge.meta_json or {})
        target = unique(
            by_qname.get((edge.variant_key, meta.get("target_qualified_name") or ""), [])
        )
        if target is None:
            continue
        project = None
        target_meta = target.meta_json or {}
        if target.type == "maven_dependency":
            project = unique(
                projects_by_coordinates.get(
                    (
                        edge.variant_key,
                        target_meta.get("group_id") or "",
                        target_meta.get("artifact_id") or "",
                    ),
                    [],
                )
            )
        elif target.type == "maven_module":
            module_pom = posixpath.normpath(
                posixpath.join(
                    posixpath.dirname(target_meta.get("path") or target.file_path),
                    target.name,
                    "pom.xml",
                )
            )
            project = unique(projects_by_path.get((edge.variant_key, module_pom), []))
        if project is not None and project.id != target.id:
            meta["internal_project"] = {
                "entity_id": project.id,
                "name": project.name,
                "path": project.file_path,
            }
        else:
            meta.pop("internal_project", None)
        if edge.resolution != "resolved" or edge.dst_entity_id != target.id:
            edge.dst_entity_id = target.id
            edge.resolution = "resolved"
            resolved += 1
        meta["resolution_scope"] = "declaration"
        if meta != (edge.meta_json or {}):
            edge.meta_json = meta
    return resolved


def _resolve_documentation_edges(db: Session, source_id: int) -> int:
    """AsciiDoc-Abschnitte verweisen auf Code-Objekte und Dateien des Projekts (nur eindeutige Ziele)."""
    edges = (
        db.query(CodeEdge)
        .filter(CodeEdge.source_id == source_id, CodeEdge.type.in_(DOC_EDGE_TYPES))
        .all()
    )
    edges = [edge for edge in edges if (edge.meta_json or {}).get("language") == "asciidoc"]
    if not edges:
        return 0
    project_ids = {edge.project_id for edge in edges}
    scope = (
        CodeEntity.source_id == source_id
        if None in project_ids
        else CodeEntity.project_id.in_(project_ids)
    )
    return resolve_documentation_edges(
        load_entity_rows(
            db,
            CodeEntity.type.in_(RESOLUTION_TARGET_TYPES | FILE_ROOT_TYPES),
            scope,
            drop=UNREAD_JAVA_ENTITY_META,
        ),
        edges,
    )


def _mark_external_targets(db: Session, source_id: int) -> None:
    """Kennzeichnet unaufgelöste COBOL-/JCL-/Assembler-Kanten auf Systemziele (O-375) und
    entfernt die Kennzeichnung, sobald ein Ziel im Repository auftaucht."""
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.type.in_(("CALL", "COPY", "EXECUTES", "USES_MACRO")),
        )
        .all()
    )
    for edge in edges:
        meta = edge.meta_json or {}
        external = (
            classify_external(
                edge.type, edge.dst_name, meta.get("language"), dialect=meta.get("dialect")
            )
            if edge.resolution == "unresolved" and edge.dst_entity_id is None
            else None
        )
        if external == meta.get("external"):
            continue
        meta = {k: v for k, v in meta.items() if k != "external"}
        if external:
            meta["external"] = external
        edge.meta_json = meta or None


def resolve_global_edges(db: Session, source_id: int) -> int:
    """Resolve persisted COBOL and Java edges for one source.

    COBOL keeps its existing DB-native CALL/COPY pass. Java rows are adapted
    back to the DB-free resolver so all files in the source participate,
    including files skipped by an unchanged-content resume.
    """
    # Eine neue source_id kennt die Planer-Statistik noch nicht (Schätzung: 1 Zeile). Die Auflöser
    # filtern Kanten per Unterabfrage auf Entitäten derselben Quelle; mit dieser Schätzung wird daraus
    # ein Nested Loop Kanten x Entitäten, der bei CardDemo über 10 Minuten ohne Fortschritt hing.
    db.execute(text("ANALYZE code_entities, code_edges"))
    resolved = _resolve_name_edges(db, source_id)
    resolved += _resolve_java_edges(db, source_id)
    resolved += resolve_framework_edges(db, source_id)
    resolved += _resolve_xslt_edges(db, source_id)
    resolved += _resolve_markup_edges(db, source_id)
    resolved += _resolve_shell_edges(db, source_id)
    resolved += _resolve_jcl_edges(db, source_id)
    resolved += _resolve_maven_edges(db, source_id)
    resolved += _resolve_documentation_edges(db, source_id)
    resolved += resolve_schema_edges(db, source_id)
    resolved += resolve_map_edges(db, source_id)
    derive_dataset_assignments(db, source_id)
    _mark_external_targets(db, source_id)
    # IMPORTS zählen hier nur bei XSLT, die vielen Java-Imports hat der Java-Pass schon erledigt.
    resource_edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.source_id == source_id,
            CodeEdge.type.in_(RESOURCE_EDGE_TYPES),
            or_(CodeEdge.type != "IMPORTS", CodeEdge.meta_json["language"].as_string() == "xslt"),
        )
        .all()
    )
    if resource_edges:
        resolved += resolve_resource_edges(
            load_entity_rows(db, CodeEntity.source_id == source_id, drop=UNREAD_JAVA_ENTITY_META),
            resource_edges,
        )
    # Open reasons and invalidated resource targets must also be persisted.
    db.commit()
    return resolved
