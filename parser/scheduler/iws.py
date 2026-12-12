"""IBM Workload Scheduler: Composer-Export (verteilt) und Batch-Loader-Anweisungen (IWS für z/OS, früher OPC).

Composer::

    SCHEDULE MASTER#PAYROLL_DAILY
    ON RUNCYCLE RC1 "FREQ=DAILY;INTERVAL=1"
    AT 0200
    FOLLOWS MASTER#ACCOUNTS.@
    :
    MASTER#PAY1
    MASTER#PAY2 AS P2
     FOLLOWS PAY1
    END

Jobdefinitionen (``$JOBS`` oder ``cpu#name`` mit ``SCRIPTNAME``/``DOCOMMAND``) liefern das Skript.

Batch-Loader (z/OS): ``ADSTART ADID(…)`` beginnt eine Application, ``ADRUN`` beschreibt Laufzyklen, ``ADOP`` einen
Arbeitsgang (``JOBN`` = JCL-Member), ``ADDEP`` seinen Vorgänger (``PREOPNO``, optional ``PREADID``).
"""

from __future__ import annotations

import re

from .model import Dependency, Export, Flow, Job

# ------------------------------------------------------------------ Composer (verteilt)

_SCHEDULE = re.compile(r"(?i)^\s*SCHEDULE\s+(\S+)")
_END = re.compile(r"(?i)^\s*END\s*$")
_COLON = re.compile(r"^\s*:\s*$")
_JOB_LINE = re.compile(r"^(\S+?)(?:\s+AS\s+(\S+))?(?:\s+(.*))?$", re.IGNORECASE)
_STREAM_KEYS = {
    "ON",
    "EXCEPT",
    "AT",
    "UNTIL",
    "DEADLINE",
    "SCHEDTIME",
    "EVERY",
    "FOLLOWS",
    "DESCRIPTION",
    "CARRYFORWARD",
    "LIMIT",
    "PRIORITY",
    "NEEDS",
    "OPENS",
    "PROMPT",
    "DRAFT",
    "VARTABLE",
    "TIMEZONE",
    "TZ",
    "MATCHING",
    "VALIDFROM",
    "VALIDTO",
    "ONUNTIL",
    "KEYSCHED",
    "KEYJOB",
    "CONFIRMED",
    "FREEDAYS",
    "JOIN",
    "ENDJOIN",
}
_DEFINITION_KEYS = {
    "SCRIPTNAME",
    "DOCOMMAND",
    "STREAMLOGON",
    "DESCRIPTION",
    "TASKTYPE",
    "RECOVERY",
    "INTERACTIVE",
    "RCCONDSUCC",
    "TASK",
    "OUTPUTCOND",
    "SUCCOUTPUTCOND",
}


def _strip_name(text: str) -> tuple[str | None, str]:
    """``CPU#NAME`` → (``CPU``, ``NAME``)."""
    if "#" in text:
        cpu, name = text.split("#", 1)
        return cpu or None, name
    return None, text


def _unquote(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


def _follows(value: str, line: int) -> list[Dependency]:
    """``FOLLOWS [cpu#]stream.job | [cpu#]stream.@ | job [, …] [previous|sameday|relative …]``."""
    result = []
    for part in value.split(","):
        token = part.strip().split()
        if not token:
            continue
        _cpu, ref = _strip_name(token[0].split("::")[-1])
        modifiers = " ".join(token[1:]).lower() or None
        meta = {"modifier": modifiers} if modifiers else {}
        if "." in ref:
            stream, job = ref.split(".", 1)
            if job == "@":
                result.append(Dependency(line=line, flow=stream, meta=meta))
            else:
                result.append(Dependency(line=line, flow=stream, job=job, meta=meta))
        else:
            result.append(Dependency(line=line, job=ref, meta=meta))
    return result


def _apply(target_schedule: dict, deps: list[Dependency], key: str, value: str, line: int) -> None:
    value = value.strip()
    if key == "FOLLOWS":
        deps.extend(_follows(value, line))
    elif key == "ON":
        target_schedule.setdefault("run_cycles", []).append(value)
    elif key == "EXCEPT":
        target_schedule.setdefault("except", []).append(value)
    elif key in {"AT", "SCHEDTIME"}:
        target_schedule["at"] = value.split()[0] if value else value
    elif key in {
        "UNTIL",
        "DEADLINE",
        "EVERY",
        "TIMEZONE",
        "TZ",
        "PRIORITY",
        "LIMIT",
        "VALIDFROM",
        "VALIDTO",
    }:
        target_schedule[key.lower()] = value
    elif key == "CARRYFORWARD":
        target_schedule["carryforward"] = True
    elif key in {"NEEDS", "OPENS", "PROMPT"}:
        target_schedule.setdefault(key.lower(), []).append(_unquote(value))


def parse_composer(source: str) -> Export:
    export = Export(scheduler="iws", format="iws-composer")
    lines = source.splitlines()
    flow: Flow | None = None
    in_jobs = False
    job: Job | None = None
    definition: Job | None = None

    def close_job(line: int) -> None:
        nonlocal job, definition
        if job is not None:
            job.end_line = max(job.end_line, line)
        if definition is not None:
            definition.end_line = max(definition.end_line, line)
        job = definition = None

    for number, raw in enumerate(lines, start=1):
        text = raw.rstrip()
        stripped = text.strip()
        if not stripped or stripped.startswith("#") and not re.match(r"^\S+#\S", stripped):
            continue
        if stripped.upper() == "$JOBS":
            continue
        match = _SCHEDULE.match(text)
        if match:
            close_job(number - 1)
            _cpu, name = _strip_name(match.group(1))
            flow = Flow(
                name=name, line=number, end_line=number, meta={"workstation": _cpu} if _cpu else {}
            )
            export.flows.append(flow)
            in_jobs = False
            continue
        if flow is not None and _END.match(text):
            close_job(number - 1)
            flow.end_line = number
            flow = None
            continue
        if flow is not None and _COLON.match(text):
            in_jobs = True
            continue
        keyword, _, rest = stripped.partition(" ")
        keyword = keyword.upper()
        indented = text[:1].isspace()
        if flow is not None and not in_jobs:
            if keyword in _STREAM_KEYS:
                if keyword == "DESCRIPTION":
                    flow.meta["description"] = _unquote(rest)
                else:
                    _apply(flow.schedule, flow.after, keyword, rest, number)
            continue
        if flow is not None and in_jobs:
            if (
                job is not None
                and (indented or keyword in _STREAM_KEYS)
                and keyword in _STREAM_KEYS
            ):
                if keyword == "DESCRIPTION":
                    job.meta["description"] = _unquote(rest)
                else:
                    _apply(job.schedule, job.after, keyword, rest, number)
                job.end_line = number
                continue
            match = _JOB_LINE.match(stripped)
            if match:
                close_job(number - 1)
                cpu, name = _strip_name(match.group(1))
                job = Job(name=name, line=number, end_line=number, alias=match.group(2))
                if cpu:
                    job.meta["workstation"] = cpu
                trailing = (match.group(3) or "").strip()
                if trailing:
                    key, _, value = trailing.partition(" ")
                    if key.upper() in _STREAM_KEYS:
                        _apply(job.schedule, job.after, key.upper(), value, number)
                flow.jobs.append(job)
            continue
        # Jobdefinitionen außerhalb von SCHEDULE … END
        if not indented and "#" in keyword and keyword not in _DEFINITION_KEYS:
            close_job(number - 1)
            cpu, name = _strip_name(stripped.split()[0])
            definition = Job(name=name, line=number, end_line=number, definition=True)
            if cpu:
                definition.meta["workstation"] = cpu
            export.definitions.append(definition)
            continue
        if definition is not None and keyword in _DEFINITION_KEYS:
            definition.end_line = number
            if keyword == "SCRIPTNAME":
                definition.meta["script"] = _unquote(rest).split()[0] if _unquote(rest) else None
                definition.meta["command"] = _unquote(rest)
            elif keyword == "DOCOMMAND":
                definition.meta["command"] = _unquote(rest)
            elif keyword == "STREAMLOGON":
                definition.meta["run_as"] = rest.strip()
            elif keyword == "DESCRIPTION":
                definition.meta["description"] = _unquote(rest)
            elif keyword == "TASKTYPE":
                definition.meta["job_type"] = rest.strip()
            elif keyword == "RECOVERY":
                definition.on_failure.append(
                    {"code": "ABEND", "action": rest.strip().lower(), "line": number}
                )
            continue
    close_job(len(lines))
    for definition in export.definitions:
        if definition.meta.get("script") is None:
            definition.meta.pop("script", None)
    return export


# ------------------------------------------------------------------ Batch-Loader (z/OS)

_STATEMENT = re.compile(r"^\s*(AD[A-Z]{2,6})\b(.*)$")
_PARAM = re.compile(r"([A-Z][A-Z0-9]*)\(((?:'[^']*'|[^()]|\([^()]*\))*)\)")


def _statements(source: str):
    current = None
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), source, flags=re.S)
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw[:72] if len(raw) > 72 and raw[72:].strip().isdigit() else raw
        match = _STATEMENT.match(line)
        if match:
            if current:
                yield current
            current = {
                "name": match.group(1),
                "text": match.group(2),
                "line": number,
                "end": number,
            }
        elif current and line.strip():
            current["text"] += " " + line.strip()
            current["end"] = number
    if current:
        yield current


def _params(text: str) -> dict[str, str]:
    return {key: value.strip().strip("'") for key, value in _PARAM.findall(text)}


def parse_batch_loader(source: str) -> Export:
    export = Export(scheduler="iws_zos", format="iws-zos-batchloader")
    flow: Flow | None = None
    operation: Job | None = None
    for statement in _statements(source):
        params = _params(statement["text"])
        name = statement["name"]
        if name == "ADSTART":
            flow = Flow(
                name=params.get("ADID") or f"APPL@{statement['line']}",
                line=statement["line"],
                end_line=statement["end"],
                meta={
                    k: v
                    for k, v in {
                        "description": params.get("DESCR"),
                        "owner": params.get("OWNER"),
                        "calendar": params.get("CALENDAR"),
                        "status": params.get("ADSTAT"),
                        "group": params.get("GROUP"),
                    }.items()
                    if v
                },
            )
            if params.get("CALENDAR"):
                flow.schedule["calendar"] = params["CALENDAR"]
            export.flows.append(flow)
            operation = None
        elif flow is None:
            continue
        elif name == "ADRUN":
            cycle = {
                k: v
                for k, v in {
                    "period": params.get("PERIOD"),
                    "rule": params.get("RULE") or params.get("ADRULE"),
                    "input_arrival": params.get("IAT"),
                    "deadline": params.get("DLDAY")
                    and f"+{params['DLDAY']} {params.get('DLTIME', '')}".strip(),
                    "type": params.get("TYPE"),
                    "valid_from": params.get("VALFROM"),
                    "valid_to": params.get("VALTO"),
                    "description": params.get("DESC") or params.get("DESCR"),
                    "offsets": params.get("OFFDAY") or params.get("RD"),
                }.items()
                if v
            }
            flow.schedule.setdefault("run_cycles", []).append(cycle)
            flow.end_line = statement["end"]
        elif name == "ADOP":
            number = params.get("OPNO", "").lstrip("0") or "0"
            job_name = params.get("JOBN") or f"{params.get('WSID', 'OP')}.{number}"
            operation = Job(
                name=job_name,
                line=statement["line"],
                end_line=statement["end"],
                operation=number,
                meta={
                    k: v
                    for k, v in {
                        "workstation": params.get("WSID"),
                        "description": params.get("DESC") or params.get("DESCR"),
                        "duration": params.get("DURATION"),
                        "member": params.get("JOBN"),
                    }.items()
                    if v
                },
            )
            if params.get("IAT") or params.get("DEADLINE"):
                operation.schedule.update(
                    {
                        k: v
                        for k, v in {
                            "input_arrival": params.get("IAT"),
                            "deadline": params.get("DEADLINE"),
                        }.items()
                        if v
                    }
                )
            flow.jobs.append(operation)
            flow.end_line = statement["end"]
        elif name == "ADDEP" and operation is not None:
            predecessor = (params.get("PREOPNO") or "").lstrip("0") or "0"
            other = params.get("PREADID")
            operation.after.append(
                Dependency(
                    line=statement["line"],
                    flow=other if other and other != flow.name else None,
                    operation=predecessor,
                    meta={
                        k: v
                        for k, v in {
                            "workstation": params.get("PREWSID"),
                            "description": params.get("DESC"),
                        }.items()
                        if v
                    },
                )
            )
            operation.end_line = statement["end"]
            flow.end_line = statement["end"]
    return export
