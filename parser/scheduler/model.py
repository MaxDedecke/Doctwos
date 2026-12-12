"""Gemeinsames Modell aller Scheduler-Formate und seine Abbildung auf Entitäten und Kanten.

Ein Export enthält Abläufe (Control-M-Folder, IWS-Jobstream oder -Application, Automic-JOBP) mit Jobs. Jeder Job
trägt, wann er läuft, was er startet (JCL-Member, Skript, Kommando) und wovon er abhängt. Abhängigkeiten innerhalb
der Datei werden hier aufgelöst, alle übrigen bleiben Namenskanten; das Backend ordnet sie beim Lesen zu
(Bedingungsnamen, Jobnamen, Arbeitsgang-Nummern), wie die Spalten aus DDL (O-043).

Kantentypen (Sprache ``scheduler``):

- ``SCHEDULED_AFTER``: Job oder Ablauf → Vorgänger (Job oder ganzer Ablauf).
- ``WAITS_FOR`` / ``SETS_CONDITION``: Control-M-Bedingungen (Name in Großschreibung); ein Job mit ``WAITS_FOR X``
  folgt jedem Job mit ``SETS_CONDITION X``.
- ``SUBMITS``: Job → JCL-Member oder Skript.
- ``STARTS``: Zeitplan (Automic JSCH) → Ablauf oder Job.
- ``CONTAINS``: Export → Ablauf → Job.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from code_parser import CodeParser
from core.model import Chunk, Entity, ParsedEdge, ParseDiagnostic, ParseResult

LANGUAGE = "scheduler"


@dataclass
class Dependency:
    """Ein Vorgänger: ``job`` (mit ``flow``, falls ein anderer Ablauf) oder nur ``flow`` (ganzer Ablauf)."""

    line: int
    job: str | None = None
    flow: str | None = None
    operation: str | None = None  # IWS z/OS: Arbeitsgang-Nummer statt Jobname
    meta: dict = field(default_factory=dict)


@dataclass
class Job:
    name: str
    line: int
    end_line: int
    meta: dict = field(default_factory=dict)
    schedule: dict = field(default_factory=dict)
    after: list[Dependency] = field(default_factory=list)
    waits_for: list[tuple[str, int, dict]] = field(default_factory=list)
    sets: list[tuple[str, int, dict]] = field(default_factory=list)
    on_failure: list[dict] = field(default_factory=list)
    alias: str | None = None
    operation: str | None = None
    definition: bool = False  # Jobdefinition ohne Ablauf (IWS $JOBS, Automic JOBS)


@dataclass
class Flow:
    name: str
    line: int
    end_line: int
    kind: str = "flow"  # flow | schedule (Automic JSCH)
    meta: dict = field(default_factory=dict)
    schedule: dict = field(default_factory=dict)
    jobs: list[Job] = field(default_factory=list)
    after: list[Dependency] = field(default_factory=list)
    starts: list[tuple[str, int, dict]] = field(default_factory=list)


@dataclass
class Export:
    scheduler: str  # controlm | iws | iws_zos | automic
    format: str
    flows: list[Flow] = field(default_factory=list)
    definitions: list[Job] = field(default_factory=list)
    diagnostics: list[ParseDiagnostic] = field(default_factory=list)


def _clean(values: dict) -> dict:
    return {key: value for key, value in values.items() if value not in (None, "", [], {})}


def _upper(value: str | None) -> str | None:
    return value.strip().upper() if value else None


def to_result(export: Export, source: str, path: str) -> ParseResult:
    normalized = PurePosixPath(path.replace("\\", "/")).as_posix()
    filename = PurePosixPath(normalized).name
    total = max(1, len(source.splitlines()))
    base = {"language": LANGUAGE, "scheduler": export.scheduler}
    root = Entity(
        type="sched_export",
        name=filename,
        start_line=1,
        end_line=total,
        qualified_name=normalized,
        meta={**base, "is_file_root": True, "format": export.format},
    )
    entities: list[Entity] = [root]
    edges: list[ParsedEdge] = []
    flow_entities: dict[str, Entity] = {}
    job_entities: dict[tuple[str, str], Entity] = {}
    operations: dict[tuple[str, str], Entity] = {}
    used: set[str] = set()

    def unique(qname: str) -> str:
        candidate, number = qname, 1
        while candidate.upper() in used:
            number += 1
            candidate = f"{qname}#{number}"
        used.add(candidate.upper())
        return candidate

    def contains(parent: Entity, child: Entity) -> None:
        edges.append(
            ParsedEdge(
                type="CONTAINS",
                src_name=parent.qualified_name or parent.name,
                dst_name=child.name,
                resolution="resolved",
                src_start_line=child.start_line,
                src_end_line=child.end_line,
                meta={
                    **base,
                    "target_qualified_name": child.qualified_name,
                    "target_entity_type": child.type,
                },
            )
        )

    def job_entity(job: Job, flow: Flow | None, parent: Entity) -> Entity:
        refs = {_upper(job.name)}
        if job.alias:
            refs.add(_upper(job.alias))
        if flow is not None:
            refs |= {f"{_upper(flow.name)}.{name}" for name in list(refs)}
            if job.operation:
                refs.add(f"{_upper(flow.name)}.{job.operation}")
        entity = Entity(
            type="sched_job",
            name=job.name,
            start_line=job.line,
            end_line=max(job.line, job.end_line),
            parent_name=parent.name,
            parent_qualified_name=parent.qualified_name,
            qualified_name=unique(f"{parent.qualified_name}::job:{job.alias or job.name}"),
            meta=_clean(
                {
                    **base,
                    **job.meta,
                    "job": job.name,
                    "alias": job.alias,
                    "flow": flow.name if flow else None,
                    "operation": job.operation,
                    "definition": job.definition or None,
                    "schedule": _clean(job.schedule),
                    "waits_for": sorted({_upper(name) for name, _, _ in job.waits_for}),
                    "sets": sorted(
                        {_upper(name) for name, _, meta in job.sets if meta.get("sign") != "-"}
                    ),
                    "on_failure": job.on_failure,
                    "refs": sorted(refs),
                }
            ),
        )
        entities.append(entity)
        contains(parent, entity)
        return entity

    for definition in export.definitions:
        entity = job_entity(definition, None, root)
        job_entities.setdefault(("", _upper(definition.name)), entity)

    for flow in export.flows:
        entity = Entity(
            type="sched_flow",
            name=flow.name,
            start_line=flow.line,
            end_line=max(flow.line, flow.end_line),
            parent_name=root.name,
            parent_qualified_name=normalized,
            qualified_name=unique(f"{normalized}::{flow.kind}:{flow.name}"),
            meta=_clean(
                {
                    **base,
                    **flow.meta,
                    "flow": flow.name,
                    "kind": flow.kind,
                    "schedule": _clean(flow.schedule),
                }
            ),
        )
        entities.append(entity)
        contains(root, entity)
        flow_entities.setdefault(_upper(flow.name), entity)
        for job in flow.jobs:
            child = job_entity(job, flow, entity)
            for name in (job.name, job.alias):
                if name:
                    job_entities.setdefault((_upper(flow.name), _upper(name)), child)
            if job.operation:
                operations.setdefault((_upper(flow.name), job.operation), child)

    def edge(
        kind: str, src: Entity, dst_name: str, line: int, meta: dict, target: Entity | None = None
    ) -> None:
        edges.append(
            ParsedEdge(
                type=kind,
                src_name=src.qualified_name or src.name,
                dst_name=dst_name,
                resolution="resolved" if target is not None else "unresolved",
                src_start_line=line,
                src_end_line=line,
                meta=_clean(
                    {
                        **base,
                        **meta,
                        "source_qualified_name": src.qualified_name,
                        "target_qualified_name": target.qualified_name
                        if target is not None
                        else None,
                        "target_entity_type": target.type if target is not None else None,
                    }
                ),
            )
        )

    def dependency(src: Entity, own_flow: str | None, dep: Dependency) -> None:
        flow_key = _upper(dep.flow) or own_flow
        target: Entity | None = None
        if dep.operation:
            target = operations.get((flow_key, dep.operation))
        elif dep.job:
            target = job_entities.get((flow_key, _upper(dep.job)))
        elif dep.flow:
            target = flow_entities.get(flow_key)
        if dep.operation:
            dst = f"{flow_key}.{dep.operation}"
        elif dep.job:
            dst = f"{_upper(dep.flow)}.{_upper(dep.job)}" if dep.flow else _upper(dep.job)
        else:
            dst = _upper(dep.flow)
        meta = {
            "via": "follows",
            **dep.meta,
            "predecessor_job": dep.job,
            "predecessor_flow": dep.flow or (None if target is not None else own_flow),
            "predecessor_operation": dep.operation,
        }
        edge("SCHEDULED_AFTER", src, dst, dep.line, meta, target)

    setters: dict[str, list[Entity]] = {}
    for flow in export.flows:
        for job in flow.jobs:
            src = job_entities[(_upper(flow.name), _upper(job.alias or job.name))]
            for name, _line, meta in job.sets:
                if meta.get("sign") != "-":
                    setters.setdefault(_upper(name), []).append(src)

    for flow in export.flows:
        flow_entity = flow_entities[_upper(flow.name)]
        for dep in flow.after:
            dependency(flow_entity, _upper(flow.name), dep)
        for name, line, meta in flow.starts:
            target = flow_entities.get(_upper(name)) or job_entities.get(("", _upper(name)))
            edge("STARTS", flow_entity, _upper(name), line, meta, target)
        for job in flow.jobs:
            src = job_entities[(_upper(flow.name), _upper(job.alias or job.name))]
            for dep in job.after:
                dependency(src, _upper(flow.name), dep)
            for name, line, meta in job.waits_for:
                edge("WAITS_FOR", src, _upper(name), line, {**meta, "condition": name})
                for setter in setters.get(_upper(name), []):
                    if setter is not src:
                        edge(
                            "SCHEDULED_AFTER",
                            src,
                            _upper(setter.name),
                            line,
                            {"via": "condition", "condition": name, "predecessor_job": setter.name},
                            setter,
                        )
            for name, line, meta in job.sets:
                edge("SETS_CONDITION", src, _upper(name), line, {**meta, "condition": name})
            _submits(job, src, edge)
    for job in export.definitions:
        _submits(job, job_entities[("", _upper(job.name))], edge)

    chunks = [
        Chunk(
            content=item["content"],
            start_line=item["start_line"],
            end_line=item["end_line"],
            meta={"language": LANGUAGE, "symbol_type": "source", "scheduler": export.scheduler},
        )
        for item in CodeParser(LANGUAGE).chunk_file(source)
    ]
    return ParseResult(
        program_name=PurePosixPath(normalized).stem or "scheduler",
        path=path,
        source_format="free",
        entities=entities,
        edges=edges,
        chunks=chunks,
        diagnostics=export.diagnostics,
    )


def _submits(job: Job, src: Entity, edge) -> None:
    member = job.meta.get("member")
    if member:
        edge(
            "SUBMITS",
            src,
            _upper(member),
            job.line,
            {"member": member, "library": job.meta.get("library"), "target_kind": "jcl"},
        )
        return
    script = job.meta.get("script")
    if script:
        stem = PurePosixPath(script.replace("\\", "/")).name
        edge("SUBMITS", src, stem.upper(), job.line, {"script": script, "target_kind": "script"})
