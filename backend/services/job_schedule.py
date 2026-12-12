"""Job-Scheduler im Beweispaket: wann ein Job läuft, wonach, was von ihm abhängt (Auftrag 11.12.2026).

Scheduler-Exporte (Control-M, IBM Workload Scheduler, Automic) liefern ``sched_flow``/``sched_job`` mit Namenskanten
(``SCHEDULED_AFTER``, ``WAITS_FOR``/``SETS_CONDITION``, ``SUBMITS``, ``STARTS``; ``parser/scheduler/model.py``). Exporte
liegen oft in eigenen Repositories, Abhängigkeiten reichen über Dateien hinweg: Namen werden hier beim Lesen
zugeordnet. Der Weg zum Programm führt über ``SUBMITS`` (JCL-Member) und die ``EXECUTES``-Schritte der JCL.
Alles stammt aus dem Index und trägt ``cite``; was fehlt, steht als ``unresolved``/``unknown`` da.
"""

from __future__ import annotations

import re

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from codena_models.database import CodeEdge, CodeEntity, User
from codena_models.language_profile import role_of
from services.source_access import source_visible

SCHED_TYPES = frozenset({"sched_export", "sched_flow", "sched_job"})
JCL_TYPES = frozenset({"jcl_file", "jcl_job", "jcl_step"})
SCHEDULE_INTENT = re.compile(
    r"wann\s+(?:l[äa]e?uft|startet|wird\s+.{0,40}(?:gestartet|ausgef[üu]hrt))|zeitplan|scheduler|control-?m\b|"
    r"workload\s+scheduler|\btws\b|\biws\b|\bopc\b|automic|\buc4\b|batch-?(?:lauf|kette|fenster|plan)|"
    r"nachtlauf|nachtverarbeitung|vorg[äa]nger|nachfolger|abbr(?:icht|echen|uch)|bleibt\s.{0,30}stehen|"
    r"stehen\s+bleib|h[äa]ngt\s+(?:davon|daran|von\s.{0,60})\s*\bab\b|jobnetz|job-?kette|laufzyklus|run\s*cycle|"
    r"\bschedul|predecessor|successor|when\s+(?:does|is)\b.{0,60}\brun|\babend",
    re.I,
)
MAX_LIST = 25
MAX_DOWNSTREAM = 150
MAX_DEPTH = 8


def _upper(value: str | None) -> str:
    return (value or "").strip().upper()


def _cite(entity: CodeEntity, line: int | None = None) -> str:
    return f"{entity.file_path}:{line or entity.start_line}"


class _Access:
    """Sichtbarkeit je Wissensquelle, einmal je Anfrage geprüft."""

    def __init__(self, db: Session, user: User):
        self.db, self.user, self.cache = db, user, {}

    def __call__(self, source_id: int | None) -> bool:
        if source_id not in self.cache:
            self.cache[source_id] = source_visible(self.db, self.user, source_id)
        return self.cache[source_id]


def _entities(db: Session, ids) -> dict[int, CodeEntity]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {e.id: e for e in db.query(CodeEntity).filter(CodeEntity.id.in_(ids)).all()}


def _unresolved(db: Session, project_id: int, kinds: tuple[str, ...], names) -> list[CodeEdge]:
    """Namenskanten nach ``lower(dst_name)``; der Teilindex ``ix_code_edges_unresolved_project_name`` trägt sie."""
    names = sorted({name.lower() for name in names if name})
    if not names:
        return []
    return (
        db.query(CodeEdge)
        .filter(
            CodeEdge.project_id == project_id,
            CodeEdge.dst_entity_id.is_(None),
            CodeEdge.resolution.in_(("unresolved", "dynamic")),
            CodeEdge.type.in_(kinds),
            func.lower(CodeEdge.dst_name).in_(names),
        )
        .limit(5000)
        .all()
    )


def _refs(job: CodeEntity) -> set[str]:
    meta = job.meta_json or {}
    return set(meta.get("refs") or [_upper(job.name)])


def _flow_name(entity: CodeEntity) -> str:
    meta = entity.meta_json or {}
    return _upper(meta.get("flow")) if entity.type == "sched_job" else _upper(entity.name)


def _name_targets(db: Session, project_id: int, edge: CodeEdge) -> list[CodeEntity]:
    """Ziel einer offenen ``SCHEDULED_AFTER``-Kante: Job (mit Ablauf), Arbeitsgang-Nummer oder ganzer Ablauf."""
    meta = edge.meta_json or {}
    job, flow, operation = (
        _upper(meta.get("predecessor_job")),
        _upper(meta.get("predecessor_flow")),
        _upper(meta.get("predecessor_operation")),
    )
    if job or operation:
        query = db.query(CodeEntity).filter(
            CodeEntity.project_id == project_id, CodeEntity.type == "sched_job"
        )
        if operation:
            candidates = _jobs_by_ref(db, project_id, {f"{flow}.{operation}"})
        else:
            candidates = query.filter(func.upper(CodeEntity.name) == job).limit(200).all()
            candidates += (
                _jobs_by_ref(db, project_id, {f"{flow}.{job}" if flow else job})
                if not candidates
                else []
            )
        return [
            c
            for c in candidates
            if not (c.meta_json or {}).get("definition") and (not flow or _flow_name(c) == flow)
        ]
    if flow:
        return (
            db.query(CodeEntity)
            .filter(
                CodeEntity.project_id == project_id,
                CodeEntity.type == "sched_flow",
                func.upper(CodeEntity.name) == flow,
            )
            .limit(20)
            .all()
        )
    return []


def _jobs_by_ref(db: Session, project_id: int, refs: set[str]) -> list[CodeEntity]:
    """Jobs, deren Ablauf und Name oder Arbeitsgang ``refs`` ergeben (``FLOW.JOB``, ``FLOW.10``)."""
    result = []
    for ref in refs:
        flow, _, rest = ref.partition(".")
        if not rest:
            continue
        flows = db.query(CodeEntity.id).filter(
            CodeEntity.project_id == project_id,
            CodeEntity.type == "sched_flow",
            func.upper(CodeEntity.name) == flow,
        )
        jobs = db.query(CodeEntity).filter(
            CodeEntity.project_id == project_id,
            CodeEntity.type == "sched_job",
            CodeEntity.parent_id.in_(flows),
        )
        result += [job for job in jobs.limit(500).all() if ref in _refs(job)]
    return result


def predecessors(db: Session, job: CodeEntity) -> tuple[list[dict], list[dict]]:
    """(Vorgänger, offene Verweise) eines Jobs, einschließlich der Abhängigkeiten seines Ablaufs."""
    sources = [job.id] + ([job.parent_id] if job.parent_id else [])
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.src_entity_id.in_(sources), CodeEdge.type.in_(("SCHEDULED_AFTER", "WAITS_FOR"))
        )
        .all()
    )
    found: dict[int, dict] = {}
    open_refs: list[dict] = []
    conditions: dict[str, CodeEdge] = {}
    targets = _entities(db, [edge.dst_entity_id for edge in edges])
    for edge in edges:
        meta = edge.meta_json or {}
        if edge.type == "WAITS_FOR":
            conditions[edge.dst_name.lower()] = edge
            continue
        scope = "flow" if edge.src_entity_id != job.id else "job"
        hits = (
            [targets[edge.dst_entity_id]]
            if edge.dst_entity_id in targets
            else _name_targets(db, job.project_id, edge)
        )
        if not hits:
            open_refs.append(
                {
                    "ref": edge.dst_name,
                    "via": meta.get("via"),
                    "cite": f"{job.file_path}:{edge.src_start_line}",
                }
            )
            continue
        for hit in hits:
            found.setdefault(
                hit.id,
                {
                    "entity": hit,
                    "via": meta.get("via") or "follows",
                    "condition": meta.get("condition"),
                    "scope": scope,
                },
            )
    if conditions:
        for setter in _unresolved(db, job.project_id, ("SETS_CONDITION",), conditions):
            if setter.src_entity_id == job.id or (setter.meta_json or {}).get("sign") == "-":
                continue
            wait = conditions[setter.dst_name.lower()]
            found.setdefault(
                setter.src_entity_id,
                {
                    "entity_id": setter.src_entity_id,
                    "via": "condition",
                    "condition": (wait.meta_json or {}).get("condition") or wait.dst_name,
                    "scope": "job",
                },
            )
        missing = {item["entity_id"] for item in found.values() if "entity" not in item}
        loaded = _entities(db, missing)
        for key, item in list(found.items()):
            if "entity" not in item:
                if item["entity_id"] in loaded:
                    item["entity"] = loaded[item["entity_id"]]
                else:
                    found.pop(key)
        matched = {
            _upper(item.get("condition"))
            for item in found.values()
            if item.get("via") == "condition"
        }
        for name, wait in conditions.items():
            if name.upper() not in matched:
                open_refs.append(
                    {
                        "ref": (wait.meta_json or {}).get("condition") or wait.dst_name,
                        "via": "condition",
                        "cite": f"{job.file_path}:{wait.src_start_line}",
                    }
                )
    return list(found.values()), open_refs


def _successor_links(
    db: Session, project_id: int, nodes: list[CodeEntity]
) -> list[tuple[int, CodeEntity, dict]]:
    """Direkte Nachfolger mehrerer Jobs oder Abläufe in wenigen Abfragen: (Vorgänger-ID, Nachfolger, Angaben)."""
    by_id = {node.id: node for node in nodes}
    links: dict[tuple[int, int], dict] = {}
    pending: list[tuple[int, int, dict]] = []

    for edge in db.query(CodeEdge).filter(
        CodeEdge.type == "SCHEDULED_AFTER", CodeEdge.dst_entity_id.in_(list(by_id))
    ):
        meta = edge.meta_json or {}
        pending.append(
            (
                edge.dst_entity_id,
                edge.src_entity_id,
                {
                    "via": meta.get("via") or "follows",
                    "condition": meta.get("condition"),
                    "line": edge.src_start_line,
                },
            )
        )

    by_ref: dict[str, list[CodeEntity]] = {}
    for node in nodes:
        names = _refs(node) if node.type == "sched_job" else {_upper(node.name)}
        for name in names:
            by_ref.setdefault(name.lower(), []).append(node)
    for edge in _unresolved(db, project_id, ("SCHEDULED_AFTER",), by_ref):
        meta = edge.meta_json or {}
        for node in by_ref.get(edge.dst_name.lower(), []):
            if node.type == "sched_flow" and meta.get("predecessor_job"):
                continue
            flow = _upper(meta.get("predecessor_flow"))
            if node.type == "sched_job" and flow and _flow_name(node) != flow:
                continue
            pending.append(
                (
                    node.id,
                    edge.src_entity_id,
                    {"via": meta.get("via") or "follows", "line": edge.src_start_line},
                )
            )

    job_ids = [node.id for node in nodes if node.type == "sched_job"]
    if job_ids:
        sets = (
            db.query(CodeEdge)
            .filter(CodeEdge.src_entity_id.in_(job_ids), CodeEdge.type == "SETS_CONDITION")
            .all()
        )
        setters: dict[str, list[int]] = {}
        for edge in sets:
            if (edge.meta_json or {}).get("sign") != "-":
                setters.setdefault(edge.dst_name.lower(), []).append(edge.src_entity_id)
        for wait in _unresolved(db, project_id, ("WAITS_FOR",), setters):
            for setter in setters.get(wait.dst_name.lower(), []):
                if wait.src_entity_id != setter:
                    pending.append(
                        (
                            setter,
                            wait.src_entity_id,
                            {
                                "via": "condition",
                                "condition": (wait.meta_json or {}).get("condition")
                                or wait.dst_name,
                                "line": wait.src_start_line,
                            },
                        )
                    )

    targets = _entities(db, [successor for _, successor, _ in pending])
    result = []
    for origin, successor, info in pending:
        entity = targets.get(successor)
        if (
            entity is None
            or (origin, successor) in links
            or entity.type not in {"sched_job", "sched_flow"}
        ):
            continue
        links[(origin, successor)] = info
        result.append((origin, entity, info))
    return result


def _job_ref(entity: CodeEntity) -> dict:
    meta = entity.meta_json or {}
    item = {"job" if entity.type == "sched_job" else "flow": entity.name, "cite": _cite(entity)}
    if entity.type == "sched_job" and meta.get("flow"):
        item["flow"] = meta["flow"]
    return item


def downstream(db: Session, access: _Access, job: CodeEntity) -> dict:
    """Was beim Abbruch stehen bleibt: alle Nachfolger (transitiv, begrenzt) mit Abstand."""
    seen = {job.id}
    frontier = [job]
    stops: list[dict] = []
    depth = 0
    more = False
    while frontier and depth < MAX_DEPTH:
        depth += 1
        next_frontier = []
        for origin, entity, info in _successor_links(db, job.project_id, frontier):
            if entity.id in seen or not access(entity.source_id):
                continue
            seen.add(entity.id)
            if len(stops) >= MAX_DOWNSTREAM:
                more = True
                continue
            item = {**_job_ref(entity), "depth": depth}
            if info.get("condition"):
                item["condition"] = info["condition"]
            stops.append(item)
            if entity.type == "sched_job":
                next_frontier.append(entity)
        frontier = next_frontier
    return {
        "stops": stops,
        "count": len(stops),
        "more": more or bool(frontier and depth >= MAX_DEPTH),
    }


def _jcl(db: Session, access: _Access, job: CodeEntity) -> dict:
    """Was der Job startet: JCL-Member mit seinen Programmen, Skript oder Kommando."""
    meta = job.meta_json or {}
    runs = {
        k: meta[k]
        for k in ("member", "library", "script", "command", "host", "run_as")
        if meta.get(k)
    }
    definition = None
    if not runs and not meta.get("definition"):
        definition = (
            db.query(CodeEntity)
            .filter(
                CodeEntity.project_id == job.project_id,
                CodeEntity.type == "sched_job",
                func.upper(CodeEntity.name) == _upper(job.name),
                CodeEntity.id != job.id,
            )
            .limit(20)
            .all()
        )
        definition = next(
            (
                d
                for d in definition
                if (d.meta_json or {}).get("definition") and access(d.source_id)
            ),
            None,
        )
        if definition is not None:
            dmeta = definition.meta_json or {}
            runs = {
                k: dmeta[k]
                for k in ("member", "library", "script", "command", "host", "run_as")
                if dmeta.get(k)
            }
            runs["defined_at"] = _cite(definition)
    member = _upper(runs.get("member"))
    if member:
        files = (
            db.query(CodeEntity)
            .filter(
                CodeEntity.project_id == job.project_id,
                CodeEntity.type.in_(("jcl_file", "jcl_job")),
                or_(
                    func.upper(CodeEntity.name) == member,
                    func.upper(CodeEntity.name).like(f"{member}.%"),
                ),
            )
            .limit(20)
            .all()
        )
        files = [f for f in files if access(f.source_id)]
        if not files:
            runs["jcl"] = "unknown"
            runs["note"] = f"JCL-Member {member} ist nicht im Index"
        else:
            runs["jcl"] = [_jcl_programs(db, entity) for entity in _distinct_jcl(files)][:5]
    elif runs.get("script"):
        stem = runs["script"].replace("\\", "/").rsplit("/", 1)[-1]
        scripts = (
            db.query(CodeEntity)
            .filter(
                CodeEntity.project_id == job.project_id,
                CodeEntity.type == "shell_script",
                CodeEntity.name == stem,
            )
            .limit(5)
            .all()
        )
        scripts = [s for s in scripts if access(s.source_id)]
        if scripts:
            runs["script_at"] = [_cite(s) for s in scripts]
    return runs


def _distinct_jcl(files: list[CodeEntity]) -> list[CodeEntity]:
    """Ein JCL-Job je Datei; die Datei nur, wenn sie keinen benannten Job trägt."""
    jobs = [f for f in files if f.type == "jcl_job"]
    paths = {f.file_path for f in jobs}
    return jobs + [f for f in files if f.type == "jcl_file" and f.file_path not in paths]


def _jcl_programs(db: Session, jcl: CodeEntity) -> dict:
    steps_query = db.query(CodeEntity).filter(
        CodeEntity.type == "jcl_step", CodeEntity.source_id == jcl.source_id
    )
    if jcl.type == "jcl_job":
        steps_query = steps_query.filter(CodeEntity.parent_id == jcl.id)
    else:
        steps_query = steps_query.filter(CodeEntity.file_path == jcl.file_path)
    steps = steps_query.order_by(CodeEntity.start_line).limit(MAX_LIST).all()
    executes = (
        db.query(CodeEdge)
        .filter(CodeEdge.src_entity_id.in_([s.id for s in steps]), CodeEdge.type == "EXECUTES")
        .all()
        if steps
        else []
    )
    by_step: dict[int, CodeEdge] = {edge.src_entity_id: edge for edge in executes}
    targets = _entities(db, [edge.dst_entity_id for edge in executes])
    items = []
    for step in steps:
        edge = by_step.get(step.id)
        if edge is None:
            continue
        meta = edge.meta_json or {}
        item = {
            "step": step.name,
            ("program" if meta.get("execution_kind") == "program" else "procedure"): edge.dst_name,
            "cite": _cite(step, edge.src_start_line),
        }
        target = targets.get(edge.dst_entity_id)
        if target is not None:
            item["defined_at"] = _cite(target)
        items.append(item)
    return {"jcl": jcl.name, "cite": _cite(jcl), "steps": items}


def _schedule(db: Session, entity: CodeEntity) -> dict:
    meta = entity.meta_json or {}
    when = dict(meta.get("schedule") or {})
    if entity.type == "sched_job" and entity.parent_id:
        flow = db.get(CodeEntity, entity.parent_id)
        flow_schedule = ((flow.meta_json or {}).get("schedule") if flow is not None else None) or {}
        if flow_schedule:
            when["flow"] = flow_schedule
    return when


def _starts(db: Session, access: _Access, entity: CodeEntity) -> list[dict]:
    """Zeitpläne (Automic JSCH), die den Ablauf oder Job starten."""
    flow = (
        db.get(CodeEntity, entity.parent_id)
        if entity.type == "sched_job" and entity.parent_id
        else entity
    )
    names = {_upper(entity.name)} | ({_upper(flow.name)} if flow is not None else set())
    ids = [i for i in (entity.id, flow.id if flow is not None else None) if i]
    edges = (
        db.query(CodeEdge).filter(CodeEdge.type == "STARTS", CodeEdge.dst_entity_id.in_(ids)).all()
    )
    edges += _unresolved(db, entity.project_id, ("STARTS",), names)
    sources = _entities(db, [edge.src_entity_id for edge in edges])
    result = []
    for edge in edges:
        source = sources.get(edge.src_entity_id)
        if source is None or not access(source.source_id):
            continue
        meta = {
            k: v
            for k, v in (edge.meta_json or {}).items()
            if k
            not in {
                "language",
                "scheduler",
                "source_qualified_name",
                "target_qualified_name",
                "target_entity_type",
            }
        }
        result.append({"schedule": source.name, "cite": _cite(source, edge.src_start_line), **meta})
    return result[:10]


def job_schedule(
    db: Session, user: User, job: CodeEntity, *, access: _Access | None = None
) -> dict | None:
    access = access or _Access(db, user)
    if not access(job.source_id):
        return None
    meta = job.meta_json or {}
    before, after_open = predecessors(db, job)
    successors = _successor_links(db, job.project_id, [job])
    if job.parent_id:
        parent = db.get(CodeEntity, job.parent_id)
        if parent is not None:
            successors += [
                (o, e, i)
                for o, e, i in _successor_links(db, job.project_id, [parent])
                if e.type == "sched_flow"
            ]
    block = {
        "job": job.name,
        "flow": meta.get("flow"),
        "scheduler": meta.get("scheduler"),
        "defined_at": _cite(job),
        "when": _schedule(db, job),
        "runs": _jcl(db, access, job),
        "after": [
            {
                **_job_ref(item["entity"]),
                "via": item["via"],
                **({"condition": item["condition"]} if item.get("condition") else {}),
                **({"from": "flow"} if item.get("scope") == "flow" else {}),
            }
            for item in before
            if access(item["entity"].source_id)
        ][:MAX_LIST],
        "before": [
            {
                **_job_ref(entity),
                "via": info["via"],
                **({"condition": info["condition"]} if info.get("condition") else {}),
            }
            for _, entity, info in successors
            if access(entity.source_id)
        ][:MAX_LIST],
    }
    if after_open:
        block["unresolved_after"] = after_open[:MAX_LIST]
    starts = _starts(db, access, job)
    if starts:
        block["started_by"] = starts
    if meta.get("on_failure"):
        block["on_failure"] = meta["on_failure"][:10]
    failure = downstream(db, access, job)
    block["if_it_fails"] = failure
    if meta.get("definition"):
        block["note"] = (
            "Jobdefinition ohne Ablauf; Zeitplan und Abhängigkeiten stehen am Job im Ablauf."
        )
    return {k: v for k, v in block.items() if v not in (None, "", [], {})}


def flow_schedule(db: Session, user: User, flow: CodeEntity) -> dict | None:
    access = _Access(db, user)
    if not access(flow.source_id):
        return None
    jobs = (
        db.query(CodeEntity)
        .filter(CodeEntity.parent_id == flow.id, CodeEntity.type == "sched_job")
        .order_by(CodeEntity.start_line)
        .limit(MAX_LIST * 2)
        .all()
    )
    inside = db.query(CodeEdge).filter(
        CodeEdge.src_entity_id.in_([j.id for j in jobs] or [-1]), CodeEdge.type == "SCHEDULED_AFTER"
    )
    names = {job.id: job.name for job in jobs}
    after: dict[int, list[str]] = {}
    for edge in inside:
        after.setdefault(edge.src_entity_id, []).append(
            names.get(edge.dst_entity_id) or edge.dst_name
        )
    meta = flow.meta_json or {}
    flow_after = (
        db.query(CodeEdge)
        .filter(CodeEdge.src_entity_id == flow.id, CodeEdge.type == "SCHEDULED_AFTER")
        .all()
    )
    block = {
        "flow": flow.name,
        "scheduler": meta.get("scheduler"),
        "defined_at": _cite(flow),
        "when": meta.get("schedule") or {},
        "started_by": _starts(db, access, flow),
        "after": [
            {"ref": edge.dst_name, "cite": _cite(flow, edge.src_start_line)} for edge in flow_after
        ][:MAX_LIST],
        "jobs": [
            {
                "job": job.name,
                "cite": _cite(job),
                **({"after": sorted(set(after[job.id]))} if job.id in after else {}),
            }
            for job in jobs
        ],
    }
    return {k: v for k, v in block.items() if v not in (None, "", [], {})}


LAUNCH_EDGES = ("EXECUTES", "STARTS_JAVA", "EXECUTES_SCRIPT")
LAUNCHER_TYPES = frozenset({"jcl_step", "shell_script"})


def _launcher_names(db: Session, units: list[CodeEntity]) -> set[str]:
    """Namen, unter denen ein Scheduler-Job Startpunkte nennt: JCL-Member (Dateiname, JOB-Karte), Skriptdatei."""
    names: set[str] = set()
    parents = _entities(db, [u.parent_id for u in units if u.type == "jcl_step"])
    for unit in units:
        filename = (unit.file_path or "").rsplit("/", 1)[-1]
        if unit.type == "shell_script":
            names.add(_upper(filename))
            continue
        names.add(_upper(filename.rsplit(".", 1)[0]))
        if unit.type == "jcl_job":
            names.add(_upper(unit.name))
        parent = parents.get(unit.parent_id)
        if parent is not None and parent.type == "jcl_job":
            names.add(_upper(parent.name))
    names.discard("")
    return names


def jobs_for(db: Session, user: User, entity: CodeEntity, *, limit: int = 5) -> dict | None:
    """Programm, Klasse, JCL oder Skript → die Scheduler-Jobs, die sie starten, mit ihrem Zeitplan.

    Der Weg ist sprachneutral: ein Startpunkt (``jcl_step`` mit ``EXECUTES``, ``shell_script`` mit ``STARTS_JAVA``
    oder ``EXECUTES_SCRIPT``) startet die Einheit, ein Scheduler-Job nennt den Startpunkt (``SUBMITS``)."""
    access = _Access(db, user)
    if not access(entity.source_id):
        return None
    via: list[dict] = []
    if entity.type in JCL_TYPES or entity.type == "shell_script":
        units = [entity]
    else:
        names = {_upper(entity.name), _upper(entity.qualified_name)} - {""}
        launches = (
            db.query(CodeEdge)
            .filter(
                CodeEdge.project_id == entity.project_id,
                CodeEdge.type.in_(LAUNCH_EDGES),
                or_(CodeEdge.dst_entity_id == entity.id, func.upper(CodeEdge.dst_name).in_(names)),
            )
            .limit(200)
            .all()
        )
        sources = _entities(db, [edge.src_entity_id for edge in launches])
        units = [u for u in sources.values() if u.type in LAUNCHER_TYPES and access(u.source_id)]
        for edge in launches:
            unit = sources.get(edge.src_entity_id)
            if unit is not None and unit.type in LAUNCHER_TYPES and access(unit.source_id):
                via.append(
                    {"from": unit.name, "kind": unit.type, "cite": _cite(unit, edge.src_start_line)}
                )
    names = _launcher_names(db, units)
    submits = _unresolved(db, entity.project_id, ("SUBMITS",), names)
    jobs = _entities(db, [edge.src_entity_id for edge in submits])
    found = [job for job in jobs.values() if job.type == "sched_job" and access(job.source_id)]
    found.sort(
        key=lambda job: (
            (job.meta_json or {}).get("definition", False),
            job.file_path or "",
            job.start_line or 0,
        )
    )
    # Eine Jobdefinition (IWS, Automic) nennt das Skript; Zeitplan und Abhängigkeiten trägt der Job im Ablauf.
    definitions = {_upper(job.name) for job in found if (job.meta_json or {}).get("definition")}
    if definitions:
        in_flow = (
            db.query(CodeEntity)
            .filter(
                CodeEntity.project_id == entity.project_id,
                CodeEntity.type == "sched_job",
                func.upper(CodeEntity.name).in_(definitions),
            )
            .limit(50)
            .all()
        )
        known = {job.id for job in found}
        found = [
            job
            for job in in_flow
            if job.id not in known
            and not (job.meta_json or {}).get("definition")
            and access(job.source_id)
        ] + [job for job in found if not (job.meta_json or {}).get("definition")] or found
    block: dict = {"unit": entity.name}
    if via:
        block["started_from"] = via[:MAX_LIST]
    if not units:
        block["unknown"] = (
            "Kein Startpunkt im Index (JCL EXEC PGM=…, Skript mit java …) startet diese Einheit."
        )
        return block
    if not found:
        block["unknown"] = (
            f"Kein Scheduler-Export im Index startet {', '.join(sorted(names)) or entity.name}; "
            "Zeitplan und Vorgänger sind daher nicht belegt."
        )
        return block
    block["scheduled_as"] = [job_schedule(db, user, job, access=access) for job in found[:limit]]
    if len(found) > limit:
        block["more"] = len(found) - limit
    return block


def prefer_schedule(
    pool: list[CodeEntity], candidates: list[CodeEntity], *, asked: bool
) -> list[CodeEntity]:
    """Bei einer Zeitplan-Frage der Scheduler-Job (oder Ablauf) gleichen Namens; Jobs im Ablauf vor Jobdefinitionen."""
    choice = pool
    if asked:
        scheduled = [e for e in candidates if e.type in {"sched_job", "sched_flow"}]
        if scheduled:
            choice = scheduled
    if choice and all(e.type in SCHED_TYPES for e in choice):
        in_flow = [e for e in choice if not (e.meta_json or {}).get("definition")]
        return in_flow or choice
    return choice


def schedule_evidence(db: Session, user: User, entity: CodeEntity, *, asked: bool) -> dict | None:
    """Baustein „schedule“: am Scheduler-Job immer, an Programm und JCL nur bei einer Zeitplan-Frage."""
    if entity.type == "sched_job":
        return job_schedule(db, user, entity)
    if entity.type == "sched_flow":
        return flow_schedule(db, user, entity)
    if not asked or entity.type in SCHED_TYPES:
        return None
    if (
        entity.type in JCL_TYPES
        or entity.type == "shell_script"
        or role_of(entity.type) in {"container", "routine"}
    ):
        return jobs_for(db, user, entity)
    return None
