"""Automic (UC4) Automation Engine: XML-Export ``<uc-export>``.

Workflows (``JOBP``) enthalten Aufgaben (``task`` mit ``Object``, ``OType``, ``Lnr``) und deren Vorgänger
(``pre Lnr=…``); ``START``/``END`` sind Platzhalter. Jobs (``JOBS``, ``JOBS_UNIX``, ``JOBS_MVS`` …) tragen Host,
Login und Skript. Zeitpläne (``JSCH``) starten Workflows oder Jobs zu Zeiten und Kalendern.
"""

from __future__ import annotations

import re

from .model import Dependency, Export, Flow, Job
from .xmltree import Node, parse_xml

_PLACEHOLDERS = {"START", "END", "<START>", "<END>"}
_TIME_ATTRS = re.compile(r"(?i)time|start|period|calendar|cale|kalender|erl|latest|earliest|ert")
_JOB_TAG = re.compile(r"^JOBS(?:_[A-Z0-9]+)?$")


def _title(node: Node) -> str | None:
    header = node.find("XHEADER")
    title = header.find("Title") if header is not None else None
    return title.text.strip() if title is not None and title.text.strip() else None


def _tasks(node: Node) -> list[Node]:
    return [child for child in node.walk() if child.tag == "task"]


def _task_name(task: Node) -> str:
    return task.attrs.get("Object") or task.attrs.get("Name") or ""


def _calendars(task: Node) -> list[str]:
    names = []
    for child in task.walk():
        for key in ("CaleName", "CalName", "Calendar", "CaleKeyName"):
            if child is not task and child.attrs.get(key):
                names.append(child.attrs[key])
    return names


def _times(task: Node) -> dict:
    return {
        key: value
        for key, value in task.attrs.items()
        if value and _TIME_ATTRS.search(key) and key not in {"Lnr", "Object", "OType"}
    }


def _workflow(node: Node) -> Flow:
    name = node.attrs.get("name") or f"JOBP@{node.line}"
    flow = Flow(name=name, line=node.line, end_line=node.end_line)
    title = _title(node)
    if title:
        flow.meta["description"] = title
    by_number: dict[str, Node] = {}
    for task in _tasks(node):
        if task.attrs.get("Lnr"):
            by_number[task.attrs["Lnr"]] = task
    for task in _tasks(node):
        name = _task_name(task)
        if (
            not name
            or name.upper() in _PLACEHOLDERS
            or (task.attrs.get("OType") or "").upper() in _PLACEHOLDERS
        ):
            continue
        alias = task.attrs.get("Alias") or None
        job = Job(
            name=name,
            line=task.line,
            end_line=task.end_line,
            alias=alias if alias and alias != name else None,
            meta={
                k: v
                for k, v in {
                    "job_type": task.attrs.get("OType"),
                    "host": task.attrs.get("HostDst"),
                }.items()
                if v
            },
            schedule={
                k: v for k, v in {**_times(task), "calendars": _calendars(task)}.items() if v
            },
        )
        for pre in task.walk():
            if pre.tag != "pre":
                continue
            other = by_number.get(pre.attrs.get("Lnr") or "")
            other_name = _task_name(other) if other is not None else ""
            if not other_name or other_name.upper() in _PLACEHOLDERS:
                continue
            other_alias = other.attrs.get("Alias") or None
            job.after.append(
                Dependency(
                    line=pre.line,
                    job=other_alias if other_alias and other_alias != other_name else other_name,
                    meta={
                        k: v
                        for k, v in {
                            "state": pre.attrs.get("PreTaskState") or pre.attrs.get("State")
                        }.items()
                        if v
                    },
                )
            )
        flow.jobs.append(job)
    return flow


def _job_definition(node: Node) -> Job:
    name = node.attrs.get("name") or f"JOBS@{node.line}"
    job = Job(
        name=name,
        line=node.line,
        end_line=node.end_line,
        definition=True,
        meta={"job_type": node.tag},
    )
    title = _title(node)
    if title:
        job.meta["description"] = title
    for child in node.walk():
        if child.tag in {"HostDst", "Host"} and child.text.strip():
            job.meta.setdefault("host", child.text.strip())
        elif child.tag in {"Login", "LoginDst"} and child.text.strip():
            job.meta.setdefault("run_as", child.text.strip())
        elif child.tag == "MSCRI" and child.text.strip():
            job.meta.setdefault("script_head", child.text.strip()[:400])
    return job


def _schedule(node: Node) -> Flow:
    name = node.attrs.get("name") or f"JSCH@{node.line}"
    flow = Flow(name=name, line=node.line, end_line=node.end_line, kind="schedule")
    title = _title(node)
    if title:
        flow.meta["description"] = title
    for task in _tasks(node):
        target = _task_name(task)
        if target and target.upper() not in _PLACEHOLDERS:
            meta = {k: v for k, v in {**_times(task), "calendars": _calendars(task)}.items() if v}
            flow.starts.append((target, task.line, meta))
    return flow


def parse_automic_xml(source: str) -> Export:
    root = parse_xml(source)
    export = Export(scheduler="automic", format="automic-xml")
    for node in root.children:
        if node.tag == "JOBP":
            export.flows.append(_workflow(node))
        elif node.tag == "JSCH":
            export.flows.append(_schedule(node))
        elif _JOB_TAG.match(node.tag):
            export.definitions.append(_job_definition(node))
    return export
