"""Broadcom CA-7: Jobliste aus ``LJOB,JOB=…,LIST=ALL``.

Je Job ein Block mit Kopfzeile (Jobname, JCL-ID, JCL-Member, System), Jobinformation (``JCLLIB``, „DONT SCHEDULE
BEFORE“) und Abschnitten. ``TRIGGERED JOBS`` nennt Jobs, die nach dem Ende dieses Jobs ausgelöst werden
(``JOB=Y SCHID=…``); ``REQUIREMENTS``/``PREDECESSORS`` nennt Vorgänger (``JOB=…``) und Datasets (``DSN=…``). Derselbe
Job kann mehrfach gelistet sein; seine Angaben werden zusammengeführt. CA-7 kennt keine Ordner: Ablauf ist das
System (Spalte ``SYSTEM-NAME``), sonst der Dateiname.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .model import Dependency, Export, Flow, Job

_COMMAND = re.compile(r"^\s*1?LJOB,JOB=([^,\s]+)", re.I)
_SECTION = re.compile(r"^\s*-{5,}\s+([A-Z][A-Z /-]*?)\s+-{5,}\s*$")
_JOB_REF = re.compile(r"\bJOB=([A-Z0-9@#$]+)")
_PARAM = re.compile(r"\b([A-Z]+)=(\S*)")
_DSN = re.compile(r"\bDSN=(\S+)")
_NOT_BEFORE = re.compile(r"DONT\s+SCHEDULE\s+BEFORE\s+(\d+)\s+AT\s+(\d+)")
_JCLLIB = re.compile(r"\bJCLLIB=(\S+)")
_OWNER = re.compile(r"\bOWNER=\s*(\S+)")
_PREDECESSOR_SECTIONS = ("REQUIREMENT", "PREDECESSOR")


def parse_ca7_listing(source: str, path: str = "") -> Export:
    export = Export(scheduler="ca7", format="ca7-ljob")
    lines = source.splitlines()
    jobs: dict[str, Job] = {}
    order: list[str] = []
    systems: set[str] = set()
    current: Job | None = None
    extending = False
    section = ""
    header_next = False

    def job(name: str, line: int) -> Job:
        key = name.upper()
        if key not in jobs:
            jobs[key] = Job(name=name, line=line, end_line=line)
            order.append(key)
        return jobs[key]

    for number, raw in enumerate(lines, start=1):
        command = _COMMAND.match(raw)
        if command:
            known = jobs.get(command.group(1).upper())
            # Nur der erste eigene Block eines Jobs bestimmt seine Zeilen; spätere Blöcke ergänzen Angaben.
            extending = known is None or bool(known.meta.pop("listed_only", None))
            current = job(command.group(1), number)
            if extending:
                current.line = current.end_line = number
            section = ""
            continue
        if current is None:
            continue
        match = _SECTION.match(raw)
        if match:
            section = match.group(1).strip().upper()
            continue
        stripped = raw.strip()
        if stripped.startswith("NAME") and "MEMBER" in stripped:
            header_next = True
            continue
        if header_next and stripped:
            header_next = False
            tokens = stripped.split()
            if len(tokens) >= 4 and tokens[0].upper() == current.name.upper():
                current.meta["member"] = tokens[2]
                current.meta["system"] = tokens[3]
                systems.add(tokens[3])
                if extending:
                    current.end_line = max(current.end_line, number)
            continue
        if not stripped:
            continue
        if extending:
            current.end_line = max(current.end_line, number)
        if section == "JOB INFORMATION":
            library = _JCLLIB.search(stripped)
            if library:
                current.meta["library"] = library.group(1)
            owner = _OWNER.search(stripped)
            if owner and owner.group(1) != "*NONE*":
                current.meta["owner"] = owner.group(1)
            not_before = _NOT_BEFORE.search(stripped)
            if not_before:
                current.schedule["not_before"] = f"{not_before.group(1)} {not_before.group(2)}"
        elif section.startswith("TRIGGERED"):
            ref = _JOB_REF.search(stripped)
            if ref:
                params = dict(_PARAM.findall(stripped))
                triggered = jobs.get(ref.group(1).upper())
                if triggered is None:
                    triggered = job(ref.group(1), number)
                    triggered.meta["listed_only"] = "trigger"
                meta = {"via": "trigger"}
                meta.update(
                    {
                        k.lower(): v
                        for k, v in params.items()
                        if k in {"SCHID", "QTM", "LEADTM"} and v
                    }
                )
                triggered.after.append(Dependency(line=number, job=current.name, meta=meta))
                if params.get("SCHID"):
                    ids = triggered.schedule.setdefault("schedule_ids", [])
                    if params["SCHID"] not in ids:
                        ids.append(params["SCHID"])
        elif section.startswith(_PREDECESSOR_SECTIONS):
            ref = _JOB_REF.search(stripped)
            if ref and ref.group(1).upper() != current.name.upper():
                current.after.append(
                    Dependency(line=number, job=ref.group(1), meta={"via": "requirement"})
                )
            dsn = _DSN.search(stripped)
            if dsn:
                datasets = current.meta.setdefault("requires_datasets", [])
                if dsn.group(1) not in datasets:
                    datasets.append(dsn.group(1))
    name = next(iter(systems)) if len(systems) == 1 else PurePosixPath(path).stem or "CA7"
    flow = Flow(
        name=name,
        line=1,
        end_line=max(1, len(lines)),
        meta={"note": "CA-7 ohne Ordner: Ablauf = System"},
    )
    for key in order:
        item = jobs[key]
        seen: set[tuple] = set()
        unique = []
        for dep in item.after:
            marker = (dep.job.upper() if dep.job else None, dep.meta.get("schid"))
            if marker not in seen:
                seen.add(marker)
                unique.append(dep)
        item.after = unique
        flow.jobs.append(item)
    export.flows.append(flow)
    return export
