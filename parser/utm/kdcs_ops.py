"""Bedeutung eines openUTM-KDCS-Aufrufs, unabhängig von der Sprache des Teilprogramms.

COBOL (``CALL "KDCS" USING KCPAC``) und Assembler (``ZCALL KDCS,KCPAA``) füllen denselben Parameterbereich: die
Operation in ``KCOP``, die Modifikation in ``KCOM``, in ``KCRN`` Folge-TAC, Ziel, TLS- oder Speichername und in
``KCMF`` das Format. Welche Felder für welche Operation etwas benennen, steht hier; die Sprachparser lesen nur die
Werte aus dem Programmtext. Feld- und Operationsnamen: openUTM-Handbuch „Anwendungen programmieren mit KDCS“.
"""

from __future__ import annotations

KDCS_ENTRY = "KDCS"
TRACKED_FIELDS = frozenset({"KCOP", "KCOM", "KCRN", "KCMF"})

# KCOPC/KCOPA: symbolische Namen der Operationen; SIGN heißt dort SGN.
OPERATIONS = frozenset(
    {
        "APRO",
        "CTRL",
        "DADM",
        "DGET",
        "DPUT",
        "FGET",
        "FPUT",
        "GTDA",
        "INFO",
        "INIT",
        "LPUT",
        "MCOM",
        "MGET",
        "MPUT",
        "PADM",
        "PEND",
        "PGWT",
        "PTDA",
        "QCRE",
        "QREL",
        "RSET",
        "SGET",
        "SIGN",
        "SPUT",
        "SREL",
        "UNLK",
    }
)
_OPERATION_ALIASES = {"SGN": "SIGN"}

# PEND-Varianten, bei denen KCRN den Folge-TAC nennt.
PEND_WITH_FOLLOW_UP = frozenset({"PR", "PA", "PS", "SP", "FC", "KP", "RE"})
# Speicherbereich nach Modifikation von SGET/SPUT/SREL.
_STORAGE_KIND = {"GB": "GSSB", "US": "ULS", "LB": "LSSB"}
# Richtung des Nachrichten- oder Datenbereichs: openUTM liest ihn oder schreibt hinein.
AREA_READ = frozenset({"MPUT", "FPUT", "DPUT", "PTDA", "SPUT", "LPUT", "MCOM", "PADM", "DADM"})
AREA_WRITTEN = frozenset({"MGET", "FGET", "DGET", "GTDA", "SGET", "INFO", "INIT"})


def operation_name(text: str | None) -> str | None:
    """Operation aus einem KCOPC-/KCOPA-Namen oder Literal, sonst None."""
    if not text:
        return None
    name = _OPERATION_ALIASES.get(text.strip().upper(), text.strip().upper())
    return name if name in OPERATIONS else None


def resource_fields(operation: str | None, modifier: str | None) -> list[tuple[str, str]]:
    """``(Ressourcenart, Feld)`` je benannter Ressource: ``("TAC", "KCRN")`` für ``PEND PR``."""
    fields: list[tuple[str, str]] = []
    if operation in {"MGET", "MPUT", "FPUT", "DPUT", "FGET"}:
        fields.append(("FORMAT", "KCMF"))
    if operation == "PEND" and modifier in PEND_WITH_FOLLOW_UP:
        fields.append(("TAC", "KCRN"))
    elif operation in {"FPUT", "DPUT", "MCOM"}:
        fields.append(("DESTINATION", "KCRN"))  # LTERM, asynchroner TAC, Queue oder Vorgangs-ID
    elif operation == "APRO":
        fields.append(("LTAC", "KCRN"))
    elif operation in {"GTDA", "PTDA"}:
        fields.append(("TLS", "KCRN"))
    elif operation in {"SGET", "SPUT", "SREL"} and modifier in _STORAGE_KIND:
        fields.append((_STORAGE_KIND[modifier], "KCRN"))
    elif operation in {"DGET", "QCRE", "QREL"}:
        fields.append(("QUEUE", "KCRN"))
    return fields


def area_direction(operation: str | None) -> str | None:
    """``read``, wenn openUTM den Bereich liest (MPUT), ``written``, wenn es hineinschreibt (MGET)."""
    if operation in AREA_READ:
        return "read"
    if operation in AREA_WRITTEN:
        return "written"
    return None
