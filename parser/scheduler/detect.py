"""Erkennt Scheduler-Exporte am Inhalt: Endungen (.xml, .json, .txt oder keine) sagen hier nichts."""

from __future__ import annotations

import re

SNIFF_BYTES = 8192
SNIFF_SUFFIXES = frozenset(
    {
        "",
        ".xml",
        ".json",
        ".txt",
        ".dat",
        ".def",
        ".controlm",
        ".ctm",
        ".ca7",
        ".iws",
        ".uc4",
        ".opc",
    }
)

_CONTROLM_XML = re.compile(
    r"<\s*DEFTABLE\b|<\s*(?:SMART_)?FOLDER\b[^>]*\bFOLDER_NAME=|<\s*SCHED_TABLE\b[^>]*\bTABLE_NAME="
)
_AUTOMIC_XML = re.compile(r"<\s*uc-export\b")
_CONTROLM_JSON = re.compile(r'"Type"\s*:\s*"(?:Simple)?Folder"')
_CONTROLM_JSON_JOB = re.compile(r'"Type"\s*:\s*"Job:')
_IWS_SCHEDULE = re.compile(r"(?im)^\s*SCHEDULE\s+\S+")
_IWS_END = re.compile(r"(?im)^\s*END\s*$")
_IWS_COLON = re.compile(r"(?m)^\s*:\s*$")
_IWS_JOBDEF = re.compile(
    r"(?im)^\S+#\S+\s*\n(?:[ \t]+\S.*\n)*?[ \t]+(?:SCRIPTNAME|DOCOMMAND|TASK)\b"
)
_CA7_LJOB = re.compile(r"(?im)^\s*1?LJOB,JOB=[^,\s]+")
_ZOS_LOADER = re.compile(r"(?m)^\s*ADSTART\b[^\n]*\bADID\(")


def sniff_format(content: str | bytes | None) -> str | None:
    """Formatkennung (``controlm-xml``, ``controlm-json``, ``automic-xml``, ``iws-composer``,
    ``iws-zos-batchloader``, ``ca7-ljob``) oder ``None``."""
    if content is None:
        return None
    if isinstance(content, bytes):
        content = content[:SNIFF_BYTES].decode("latin-1")
    head = content[:SNIFF_BYTES]
    stripped = head.lstrip("﻿ \t\r\n")
    if stripped.startswith("<"):
        if _AUTOMIC_XML.search(head):
            return "automic-xml"
        if _CONTROLM_XML.search(head):
            return "controlm-xml"
        return None
    if stripped.startswith("{"):
        if _CONTROLM_JSON.search(head) and _CONTROLM_JSON_JOB.search(head):
            return "controlm-json"
        return None
    if _CA7_LJOB.search(head):
        return "ca7-ljob"
    if _ZOS_LOADER.search(head):
        return "iws-zos-batchloader"
    if _IWS_SCHEDULE.search(head) and (_IWS_COLON.search(head) or _IWS_END.search(head)):
        return "iws-composer"
    if _IWS_JOBDEF.search(head):
        return "iws-composer"
    return None
