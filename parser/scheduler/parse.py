"""Einstieg des Scheduler-Parsers: Format am Inhalt erkennen, lesen, in Entitäten und Kanten überführen."""

from __future__ import annotations

from xml.parsers.expat import ExpatError

from core.model import ParseDiagnostic, ParseResult

from .automic import parse_automic_xml
from .ca7 import parse_ca7_listing
from .controlm import parse_controlm_json, parse_controlm_xml
from .detect import sniff_format
from .iws import parse_batch_loader, parse_composer
from .model import Export, to_result

_READERS = {
    "controlm-xml": parse_controlm_xml,
    "controlm-json": parse_controlm_json,
    "automic-xml": parse_automic_xml,
    "iws-composer": parse_composer,
    "iws-zos-batchloader": parse_batch_loader,
    "ca7-ljob": parse_ca7_listing,
}


def parse_scheduler_file(source: str, path: str, **_: object) -> ParseResult:
    kind = sniff_format(source)
    if kind is None and source.lstrip().startswith("<"):
        kind = "automic-xml" if "<uc-export" in source[:65536] else "controlm-xml"
    if kind is None:
        kind = "iws-zos-batchloader" if "ADSTART" in source[:65536] else "iws-composer"
    try:
        export = parse_ca7_listing(source, path) if kind == "ca7-ljob" else _READERS[kind](source)
    except (ExpatError, ValueError) as error:
        line = getattr(error, "lineno", 1) or 1
        export = Export(scheduler=kind.split("-")[0], format=kind)
        export.diagnostics.append(
            ParseDiagnostic(
                code="SCHEDULER_UNREADABLE",
                severity="error",
                phase="parser",
                message=f"Scheduler-Export ({kind}) nicht lesbar: {error}",
                line=line,
                column=0,
            )
        )
    return to_result(export, source, path)
