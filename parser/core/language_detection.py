"""Deterministic programming-language detection for repository ingestion.

File extensions are the primary signal because they are stable, cheap to
evaluate before parsing, and can therefore participate in the resumable
analysis fingerprint. The mapping deliberately contains language labels, not
parser implementations: languages without a structure parser still get
useful metadata and generic code chunking.
"""

from __future__ import annotations

import os
import re

from scheduler.detect import SNIFF_SUFFIXES as _SCHEDULER_SUFFIXES
from scheduler.detect import sniff_format as _sniff_scheduler
from jcl.bs2000 import looks_like_bs2000_procedure
from utm.kdcdef import looks_like_kdcdef


# Keep this mapping intentionally conservative. The labels describe the
# detected source family; they do not promise that a structure parser exists.
# XML-like resources remain distinct language labels so the registry can apply
# the smallest safe structure parser available (XSLT/XML in O-247, HTML/JSP in
# O-249) without pretending that every vocabulary has full semantic support.
DEFAULT_LANGUAGE_EXTENSIONS: dict[str, set[str]] = {
    "asciidoc": {".adoc", ".asciidoc"},
    "assembler": {".asm", ".hlasm", ".mlc", ".mac"},
    "configuration": {".yaml", ".yml", ".json", ".ini", ".cfg", ".conf"},
    "c": {".c", ".h"},
    "cpp": {".cc", ".cpp", ".cxx", ".hxx", ".hpp"},
    "csharp": {".cs"},
    "dart": {".dart"},
    "go": {".go"},
    "groovy": {".groovy", ".gradle"},
    "html": {".html", ".htm", ".xhtml"},
    "java": {".java"},
    "javascript": {".js", ".jsx", ".mjs", ".cjs"},
    "kotlin": {".kt", ".kts"},
    "lua": {".lua"},
    "perl": {".pl", ".pm"},
    "php": {".php"},
    "powershell": {".ps1", ".psm1", ".psd1"},
    "python": {".py", ".pyw"},
    "r": {".r", ".rmd"},
    "ruby": {".rb", ".rake", ".gemspec"},
    "rust": {".rs"},
    "scala": {".scala", ".sc"},
    "shell": {".sh", ".bash", ".zsh", ".fish"},
    "swift": {".swift"},
    "typescript": {".ts", ".tsx", ".mts", ".cts"},
    "sql": {".sql", ".ddl"},
    "terraform": {".tf", ".tfvars"},
    "jsp": {".jsp", ".jspx", ".jspf", ".tag", ".tagx"},
    "properties": {".properties"},
    "csd": {".csd"},
    "kdcdef": {".kdcdef", ".kdc"},
    "bms": {".bms"},
    "xml": {".xml", ".xsd", ".wsdl", ".xjb"},
    "xslt": {".xsl", ".xslt"},
}


# Sprachen, deren Dateien ein Scheduler-Export sein können (Inhaltsblick in detect_language).
SCHEDULER_SNIFF_LANGUAGES = frozenset({"text", "xml", "configuration"})

_SHELL_INTERPRETERS = {
    "ash",
    "bash",
    "busybox",
    "csh",
    "dash",
    "fish",
    "ksh",
    "mksh",
    "sh",
    "tcsh",
    "zsh",
}
_SHEBANG_MAX_BYTES = 4096
_SHEBANG_MAX_LINES = 8


def _looks_like_shell_shebang(content: str | bytes | None) -> bool:
    """Recognize a shell shebang without executing or fully reading a file."""
    if content is None:
        return False
    if isinstance(content, bytes):
        content = content[:_SHEBANG_MAX_BYTES].decode("ascii", errors="ignore")
    first_line = content[:_SHEBANG_MAX_BYTES].splitlines()[:_SHEBANG_MAX_LINES]
    if not first_line or not first_line[0].startswith("#!"):
        return False
    command = first_line[0][2:].strip()
    # Support both /bin/bash and /usr/bin/env -S bash -e forms. Only the
    # interpreter basename is considered; arguments cannot turn another
    # executable into a shell.
    command = re.sub(r"^/usr/bin/env(?:\s+-S)?\s+", "", command)
    interpreter = os.path.basename(command.split()[0]) if command else ""
    return interpreter in _SHELL_INTERPRETERS


_COBOL_SNIFF_MAX_BYTES = 8192
_COBOL_PROGRAM_MARKER = re.compile(
    r"(?im)^(?:[^\n]{6}|\s*)\s*(?:IDENTIFICATION|ID)\s+DIVISION\s*\.|"
    r"^(?:[^\n]{6}|\s*)\s*PROGRAM-ID\s*\."
)
_COBOL_DATA_LINE = re.compile(
    r"(?im)^(?:[^\n]{6}|\s*)\s*(?:0?[1-9]|[1-4][0-9]|66|77|88)\s+[A-Z0-9][A-Z0-9-]*"
    r"(?:\s+(?:PIC|PICTURE|USAGE|COMP[-A-Z0-9]*|OCCURS|REDEFINES|VALUE|BINARY)\b|\s*\.)"
)
_COBOL_PROCEDURE_MARKER = re.compile(r"(?im)\bPROCEDURE\s+DIVISION\b")


def sniff_cobol_family(content: str | bytes | None) -> str | None:
    """Erkennt endungslose COBOL-Programme und Copybooks am Inhalt.

    Bewusst konservativ: ein Programm braucht einen ``IDENTIFICATION DIVISION``-
    oder ``PROGRAM-ID``-Kopf; ein Copybook mindestens drei Datenbeschreibungszeilen,
    die den überwiegenden Teil der nicht leeren, nicht kommentierten Zeilen
    ausmachen, und keinen Programmkopf. Alles andere bleibt ``None``.
    """
    if content is None:
        return None
    if isinstance(content, bytes):
        content = content[:_COBOL_SNIFF_MAX_BYTES].decode("latin-1")
    head = content[:_COBOL_SNIFF_MAX_BYTES]
    if _COBOL_PROGRAM_MARKER.search(head):
        return "cobol"
    if _COBOL_PROCEDURE_MARKER.search(head):
        return None
    lines = [
        line
        for line in head.splitlines()
        if line.strip() and not (len(line) > 6 and line[6] in "*/") and not line.lstrip()[:1] == "*"
    ]
    data_lines = sum(1 for line in lines if _COBOL_DATA_LINE.match(line))
    if data_lines >= 3 and data_lines / max(len(lines), 1) >= 0.6:
        return "copybook"
    return None


_ASSEMBLER_SECTION = re.compile(
    r"(?im)^(?:[A-Z@#$][A-Z0-9@#$_]{0,62})?[ \t]+(?:CSECT|RSECT|DSECT|START|MACRO|ZSTRT|@ENTR)(?:[ \t]|$)"
)
_ASSEMBLER_INSTRUCTION = re.compile(
    r"(?im)^(?:[A-Z@#$][A-Z0-9@#$_]{0,62})?[ \t]+(?:STM|LM|BALR|BASR|BR|USING|DS|DC|EQU|MVC|LA|L|ST)[ \t]+\S"
)


def sniff_assembler(content: str | bytes | None) -> str | None:
    """Erkennt endungslose Assembler-Member (HLASM-Spaltenformat) am Inhalt.

    Bewusst konservativ: ein Abschnitts- oder Makrobeginn (``CSECT``/``DSECT``/``START``/``MACRO``) und mindestens
    drei typische Anweisungen; COBOL-Merkmale schließen Assembler aus.
    """
    if content is None:
        return None
    if isinstance(content, bytes):
        content = content[:_COBOL_SNIFF_MAX_BYTES].decode("latin-1")
    head = content[:_COBOL_SNIFF_MAX_BYTES]
    if _COBOL_PROGRAM_MARKER.search(head) or _COBOL_PROCEDURE_MARKER.search(head):
        return None
    if not _ASSEMBLER_SECTION.search(head):
        return None
    return "assembler" if len(_ASSEMBLER_INSTRUCTION.findall(head)) >= 3 else None


def sniff_bs2000(content: str | bytes | None) -> str | None:
    """``kdcdef`` für eine openUTM-Generierung, ``jcl`` für eine BS2000-Prozedur (SDF/ISP), sonst None."""
    if content is None:
        return None
    if isinstance(content, bytes):
        content = content[:_COBOL_SNIFF_MAX_BYTES].decode("latin-1")
    head = content[:_COBOL_SNIFF_MAX_BYTES]
    if looks_like_kdcdef(head):
        return "kdcdef"
    if looks_like_bs2000_procedure(head):
        return "jcl"
    return None


def detect_language(
    path: str,
    extensions: dict[str, set[str]] | None = None,
    content: str | bytes | None = None,
) -> str:
    """Return the normalized language label for ``path``.

    ``extensions`` is the resolved source configuration. It is merged by the
    caller from these defaults, worker-level configuration and optional
    per-source overrides, so legacy custom extensions continue to work.
    Unknown extensions intentionally return ``text``. If a file has no
    extension, a bounded shebang check can identify shell scripts without
    executing them and a bounded content check recognizes COBOL members.
    """

    configured = extensions or DEFAULT_LANGUAGE_EXTENSIONS
    # Maven descriptors are XML files syntactically, but their build
    # semantics matter for the source graph. Keep them distinguishable so a
    # dedicated static parser can inspect them without executing Maven.
    if os.path.basename(path).lower() == "pom.xml":
        return "maven"
    suffix = os.path.splitext(path)[1].lower()
    language = next((label for label, suffixes in configured.items() if suffix in suffixes), "text")
    # Scheduler-Exporte heißen .xml, .json, .txt oder haben keine Endung; nur ihr Inhalt verrät sie.
    if (
        content is not None
        and suffix in _SCHEDULER_SUFFIXES
        and language in SCHEDULER_SNIFF_LANGUAGES
        and _sniff_scheduler(content)
    ):
        return "scheduler"
    if language != "text":
        return language
    if not suffix and _looks_like_shell_shebang(content):
        return "shell"
    # BS2000-Bibliothekselemente tragen oft nur einen Namen oder eine Typendung (``.txt``, ``P.NAME`` liest sich
    # als Endung ``.NAME``); KDCDEF und SDF-Prozeduren verraten sich am Inhalt.
    bs2000 = sniff_bs2000(content)
    if bs2000:
        return bs2000
    if not suffix:
        return sniff_cobol_family(content) or sniff_assembler(content) or "text"
    return "text"
