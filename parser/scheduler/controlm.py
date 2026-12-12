"""Control-M: XML-Export der Planungsdefinitionen (``DEFTABLE``) und JSON der Automation API.

XML: Folder (``FOLDER``, ``SMART_FOLDER``, ältere ``SCHED_TABLE``/``SMART_TABLE``) enthalten ``JOB``-Elemente mit
Zeitfenster (``TIMEFROM``/``TIMETO``), Tagen, Kalendern, Ein-/Ausgangsbedingungen (``INCOND``/``OUTCOND``) und
Reaktionen (``ON``/``DO…``). ``MEMNAME`` ist auf z/OS das JCL-Member, auf verteilten Systemen eine Skriptdatei in
``MEMLIB``.

JSON (Automation API): Objekte mit ``"Type": "Folder"``; Jobs ``"Type": "Job:…"``, Abhängigkeiten über
``WaitForEvents``/``AddEvents`` und ``Flow``-Objekte mit ``Sequence``.
"""

from __future__ import annotations

import json
import re

from .model import Dependency, Export, Flow, Job
from .xmltree import Node, parse_xml

_FOLDERS = {
    "FOLDER",
    "SMART_FOLDER",
    "SCHED_TABLE",
    "SMART_TABLE",
    "TABLE",
    "SCHED_GROUP",
    "SUB_FOLDER",
}
_FOLDER_NAMES = ("FOLDER_NAME", "TABLE_NAME", "GROUP_NAME", "JOBNAME")
_SCHEDULE = {
    "TIMEFROM": "from_time",
    "TIMETO": "to_time",
    "DAYS": "days",
    "WEEKDAYS": "weekdays",
    "DAYSCAL": "calendar",
    "WEEKSCAL": "week_calendar",
    "CONFCAL": "confirm_calendar",
    "DATE": "dates",
    "CYCLIC": "cyclic",
    "INTERVAL": "interval",
    "CYCLIC_INTERVAL_SEQUENCE": "interval_sequence",
    "CYCLIC_TIMES_SEQUENCE": "times_sequence",
    "TIMEZONE": "timezone",
}
_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_JOB_META = {
    "APPLICATION": "application",
    "SUB_APPLICATION": "sub_application",
    "DESCRIPTION": "description",
    "NODEID": "host",
    "RUN_AS": "run_as",
    "OWNER": "owner",
    "TASKTYPE": "job_type",
    "PRIORITY": "priority",
    "CRITICAL": "critical",
    "CMDLINE": "command",
    "MAXRERUN": "max_rerun",
}


def _schedule(attrs: dict[str, str]) -> dict:
    schedule = {key: attrs[name] for name, key in _SCHEDULE.items() if attrs.get(name)}
    if schedule.get("days") and schedule.get("weekdays") and attrs.get("DAYS_AND_OR"):
        schedule["days_and_or"] = "and" if attrs["DAYS_AND_OR"].upper() in {"A", "AND"} else "or"
    if schedule.get("cyclic") == "0":
        schedule.pop("cyclic")
        schedule.pop("interval", None)
    months = [month for month in _MONTHS if attrs.get(month) == "1"]
    if months and len(months) < 12:
        schedule["months"] = months
    return schedule


def _rule_calendars(node: Node) -> list[str]:
    names = []
    for child in node.walk():
        if child.tag in {"RULE_BASED_CALENDARS", "RULE_BASED_CALENDAR"} and child.attrs.get("NAME"):
            names.append(child.attrs["NAME"])
    return names


def _sign(value: str | None) -> str:
    return "-" if (value or "").upper() in {"-", "DEL", "DELETE"} else "+"


def _job(node: Node) -> Job:
    attrs = node.attrs
    name = attrs.get("JOBNAME") or attrs.get("MEMNAME") or f"JOB@{node.line}"
    meta = {key: attrs[attr] for attr, key in _JOB_META.items() if attrs.get(attr)}
    member, library = attrs.get("MEMNAME"), attrs.get("MEMLIB")
    task = (attrs.get("TASKTYPE") or "").lower()
    if member and task not in {"command", "dummy"}:
        if attrs.get("NODEID") or (
            library and ("/" in library or "\\" in library or ":" in library)
        ):
            separator = "\\" if library and "\\" in library else "/"
            folder = library.rstrip("/\\") if library else ""
            meta["script"] = f"{folder}{separator}{member}" if folder else member
        else:
            meta.update({"member": member, "library": library})
    job = Job(
        name=name, line=node.line, end_line=node.end_line, meta=meta, schedule=_schedule(attrs)
    )
    calendars = _rule_calendars(node)
    if calendars:
        job.schedule["rule_calendars"] = calendars
    for child in node.children:
        if child.tag == "INCOND" and child.attrs.get("NAME"):
            job.waits_for.append(
                (
                    child.attrs["NAME"],
                    child.line,
                    {"date": child.attrs.get("ODATE"), "and_or": child.attrs.get("AND_OR")},
                )
            )
        elif child.tag == "OUTCOND" and child.attrs.get("NAME"):
            job.sets.append(
                (
                    child.attrs["NAME"],
                    child.line,
                    {"sign": _sign(child.attrs.get("SIGN")), "when": "ok"},
                )
            )
        elif child.tag == "ON":
            job.on_failure.extend(_reaction(child, job))
    return job


def _reaction(node: Node, job: Job) -> list[dict]:
    """``ON … CODE=NOTOK``: was beim Abbruch geschieht; ``DOCOND`` setzt Bedingungen auch im Fehlerfall."""
    code = node.attrs.get("CODE") or ""
    actions: list[dict] = []
    for action in node.children:
        attrs = action.attrs
        if action.tag == "DOCOND" and attrs.get("NAME"):
            job.sets.append(
                (
                    attrs["NAME"],
                    action.line,
                    {"sign": _sign(attrs.get("SIGN")), "when": code or "on"},
                )
            )
            actions.append(
                {"code": code, "action": "condition", "name": attrs["NAME"], "line": action.line}
            )
        elif action.tag == "DOFORCEJOB":
            actions.append(
                {
                    "code": code,
                    "action": "force_job",
                    "name": attrs.get("NAME") or attrs.get("JOBNAME"),
                    "flow": attrs.get("TABLE_NAME") or attrs.get("FOLDER_NAME"),
                    "line": action.line,
                }
            )
        elif action.tag.startswith("DO"):
            label = attrs.get("ACTION") or attrs.get("DEST") or attrs.get("NAME")
            actions.append(
                {"code": code, "action": action.tag[2:].lower(), "name": label, "line": action.line}
            )
    return actions


def _folders(node: Node, flows: list[Flow], outer: dict) -> None:
    for child in node.children:
        if child.tag in _FOLDERS:
            attrs = child.attrs
            name = next(
                (attrs[key] for key in _FOLDER_NAMES if attrs.get(key)), f"FOLDER@{child.line}"
            )
            flow = Flow(
                name=name,
                line=child.line,
                end_line=child.end_line,
                meta={
                    key: value
                    for key, value in {
                        "datacenter": attrs.get("DATACENTER") or outer.get("datacenter"),
                        "library": attrs.get("FOLDER_DSN") or attrs.get("TABLE_DSN"),
                        "application": attrs.get("APPLICATION"),
                        "description": attrs.get("DESCRIPTION"),
                        "parent_folder": outer.get("folder"),
                    }.items()
                    if value
                },
                schedule=_schedule(attrs),
            )
            calendars = [
                c.attrs["NAME"]
                for c in child.all("RULE_BASED_CALENDAR", "RULE_BASED_CALENDARS")
                if c.attrs.get("NAME")
            ]
            if calendars:
                flow.schedule["rule_calendars"] = calendars
            flow.jobs = [_job(job) for job in child.all("JOB")]
            for incond in child.all("INCOND"):
                if incond.attrs.get("NAME"):
                    for job in flow.jobs:
                        job.waits_for.append(
                            (incond.attrs["NAME"], incond.line, {"from": "folder"})
                        )
            flows.append(flow)
            _folders(child, flows, {"datacenter": flow.meta.get("datacenter"), "folder": name})


def parse_controlm_xml(source: str) -> Export:
    root = parse_xml(source)
    export = Export(scheduler="controlm", format="controlm-xml")
    _folders(root if root.tag == "DEFTABLE" else Node("", {}, 1, children=[root]), export.flows, {})
    return export


# ---------------------------------------------------------------- JSON (Automation API)

_KEY = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')


def _key_lines(source: str) -> list[tuple[str, int, int]]:
    """Alle Objektschlüssel in Textreihenfolge mit Zeile und Textposition."""
    result = []
    line, last = 1, 0
    index = 0
    while index < len(source):
        char = source[index]
        if char == '"':
            match = _KEY.match(source, index)
            if match:
                line += source.count("\n", last, index)
                last = index
                result.append((json.loads(f'"{match.group(1)}"'), line, index))
                index = match.end()
                continue
            end = index + 1
            while end < len(source) and source[end] != '"':
                end += 2 if source[end] == "\\" else 1
            index = end + 1
            continue
        index += 1
    return result


def _object_end_line(source: str, start: int) -> int:
    depth, index, in_string = 0, source.find("{", start), False
    if index < 0:
        return source.count("\n", 0, start) + 1
    while index < len(source):
        char = source[index]
        if in_string:
            if char == "\\":
                index += 1
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source.count("\n", 0, index) + 1
        index += 1
    return source.count("\n") + 1


def _events(value: dict) -> list[str]:
    events = value.get("Events") or []
    names = []
    for item in events:
        if isinstance(item, dict):
            name = item.get("Event") or item.get("Name")
            if name:
                names.append(name)
            for key in ("Or", "And"):
                names.extend(_events({"Events": item.get(key) or []}))
        elif isinstance(item, str):
            names.append(item)
    return names


def _json_when(value: dict) -> dict:
    keys = {
        "FromTime": "from_time",
        "ToTime": "to_time",
        "WeekDays": "weekdays",
        "MonthDays": "days",
        "Months": "months",
        "Schedule": "schedule",
        "Days": "days",
    }
    when = {target: value[key] for key, target in keys.items() if value.get(key)}
    calendars = value.get("RuleBasedCalendars")
    if isinstance(calendars, dict):
        names = calendars.get("Included") or [
            key for key in calendars if key not in {"Included", "Excluded", "Relationship"}
        ]
        if names:
            when["rule_calendars"] = names
    for key in ("WeekDaysCalendar", "MonthDaysCalendar", "Calendar"):
        if value.get(key):
            when["calendar"] = value[key]
    return when


def parse_controlm_json(source: str) -> Export:
    data = json.loads(source)
    export = Export(scheduler="controlm", format="controlm-json")
    keys = _key_lines(source)
    cursor = 0

    def locate(name: str) -> tuple[int, int]:
        nonlocal cursor
        for index in range(cursor, len(keys)):
            if keys[index][0] == name:
                cursor = index + 1
                return keys[index][1], _object_end_line(source, keys[index][2])
        return 1, 1

    def folder(name: str, value: dict, outer: str | None) -> None:
        line, end = locate(name)
        flow = Flow(
            name=name,
            line=line,
            end_line=end,
            meta={
                k: v
                for k, v in {
                    "datacenter": value.get("ControlmServer"),
                    "application": value.get("Application"),
                    "description": value.get("Description"),
                    "parent_folder": outer,
                }.items()
                if v
            },
        )
        export.flows.append(flow)
        sequences: list[tuple[list[str], int]] = []
        for key, item in value.items():
            if not isinstance(item, dict):
                continue
            kind = str(item.get("Type") or "")
            if kind.startswith("Job:"):
                flow.jobs.append(job(key, item, kind))
            elif kind in {"Folder", "SubFolder", "SimpleFolder"}:
                folder(key, item, name)
            elif kind == "Flow":
                flow_line, _ = locate(key)
                sequences.append((list(item.get("Sequence") or []), flow_line))
            elif key == "When":
                locate(key)
                flow.schedule = _json_when(item)
        by_name = {j.name: j for j in flow.jobs}
        for sequence, line in sequences:
            for before, after in zip(sequence, sequence[1:]):
                if after in by_name:
                    by_name[after].after.append(
                        Dependency(line=line, job=before, meta={"via": "flow"})
                    )

    def job(name: str, value: dict, kind: str) -> Job:
        line, end = locate(name)
        meta = {
            k: v
            for k, v in {
                "job_type": kind,
                "description": value.get("Description"),
                "application": value.get("Application"),
                "sub_application": value.get("SubApplication"),
                "host": value.get("Host"),
                "run_as": value.get("RunAs"),
                "command": value.get("Command"),
            }.items()
            if v
        }
        member = value.get("MemberName") or value.get("ZOSMemberName") or value.get("Member")
        library = value.get("MemberLibrary") or value.get("Library")
        if member and "z/OS" in kind:
            meta.update({"member": member, "library": library})
        elif value.get("FileName"):
            path = value.get("FilePath") or ""
            meta["script"] = (
                f"{path.rstrip('/')}/{value['FileName']}" if path else value["FileName"]
            )
        result = Job(name=value.get("JobName") or name, line=line, end_line=end, meta=meta)
        if result.name != name:
            result.alias = name
        for key, item in value.items():
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("Type") or "")
            if item_type == "WaitForEvents":
                event_line, _ = locate(key)
                for event in _events(item):
                    result.waits_for.append((event, event_line, {}))
            elif item_type == "AddEvents":
                event_line, _ = locate(key)
                for event in _events(item):
                    result.sets.append((event, event_line, {"sign": "+", "when": "ok"}))
            elif item_type == "DeleteEvents":
                event_line, _ = locate(key)
                for event in _events(item):
                    result.sets.append((event, event_line, {"sign": "-"}))
            elif key == "When":
                locate(key)
                result.schedule = _json_when(item)
            elif item_type == "If" or item_type.startswith("If:"):
                if_line, _ = locate(key)
                status = item.get("CompletionStatus") or item.get("Code") or ""
                for action_key, action in item.items():
                    if isinstance(action, dict) and action.get("Type"):
                        result.on_failure.append(
                            {
                                "code": status,
                                "action": str(action["Type"]),
                                "name": action_key,
                                "line": if_line,
                            }
                        )
                        if action["Type"] in {"Event:Add", "AddEvents"}:
                            for event in _events(action) or [action.get("Event")]:
                                if event:
                                    result.sets.append(
                                        (event, if_line, {"sign": "+", "when": status})
                                    )
        return result

    for key, value in data.items() if isinstance(data, dict) else []:
        if isinstance(value, dict) and str(value.get("Type") or "") in {
            "Folder",
            "SimpleFolder",
            "SubFolder",
        }:
            folder(key, value, None)
    return export
