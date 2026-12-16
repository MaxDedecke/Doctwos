"""
parser/connectors/git.py
=========================
Connector für Git-Repositories (AP-3, Plan §7) — monorepo-tauglich, resumable.

Ablauf:
    1. Bare-Mirror unter /repos/bare/<fingerprint>.git anlegen/aktualisieren
       (geteilt über alle Wissensquellen desselben Repos), Worktree unter
       /repos/wt/ks_<source_id>/ anlegen oder per reset --hard FETCH_HEAD
       aktualisieren (§7.1/7.2, parser/git_utils.py).
    2. Geänderte Dateien bestimmen: beim allerersten Sync per `git ls-files`
       (voller Baum), danach per `git diff --name-status` gegen den zuletzt
       gesehenen Commit (source.sync_cursor).
    3. Vor dem Einbetten: Blob-SHA gegen SourceScanFile.content_hash prüfen —
       unverändert seit dem letzten (ggf. abgebrochenen) Sync = überspringen.
       Das ist der günstigste Resume-Mechanismus (NF-004): git kennt den
       Content-Hash über den Blob-SHA bereits, kein erneutes Hashen nötig.
    4. Chunking + Embedding parallel (Semaphore), DB-Schreiben sequenziell.
       Nach jedem persistierten Dokument wird SourceScanFile im selben Commit
       aktualisiert — ein Abbruch mitten im Lauf lässt den nächsten Sync exakt
       dort fortsetzen.
"""

import asyncio
import functools
import inspect
import json
import logging
import os
import time
import uuid
from collections import defaultdict
from concurrent.futures.process import BrokenProcessPool
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Iterable

import redis
from sqlalchemy import and_, func
from sqlalchemy.orm import aliased

import git_utils
from codena_models.local_git import (
    WATCHED_ROOT,
    is_local_git_url,
    local_git_path,
    local_repository_kind,
    within_watched_root,
)
import parse_pool
from git_utils import MAX_READ_BYTES, SIZE_SKIP_REASON
from core.model import ParseResult, classify_completeness
from core.dependency_fingerprints import DependencyFingerprints, analysis_is_current
from codena_models.inference_admission import track_admission_wait
from core.language_detection import (
    DEFAULT_LANGUAGE_EXTENSIONS,
    SCHEDULER_SNIFF_LANGUAGES,
    detect_language,
)
from scheduler.detect import SNIFF_SUFFIXES as SCHEDULER_SUFFIXES
from core.failure_location import describe_failure
from core.source_decoder import (
    SourceDecodeError,
    decode_legacy_source,
    decode_source,
    fallback_diagnostic,
    looks_like_text,
)
from cobol import copybook as copybook_mod
from cobol.copybook import CopybookIndex
from cobol.profile import BuildProfile, ProfileFragment, SourceColumns, resolve_profile
from core.registry import STRUCTURE_PARSERS
from structure_persist import persist_parse_result, rehome_shared_java_container
from connectors.errors import SOURCE_CONTENT, classify_exception
from connectors.base import BaseConnector, Document
from core.sync_lock import SyncLock
from connectors.finalize import finalize_source
from db import REPOS_ROOT
from java.modules import is_build_excluded as _is_java_build_excluded
from java.modules import module_from_path
from codena_models.database import (
    CodeEdge,
    CodeEntity,
    DocumentChunk,
    JobCenterDismissal,
    KnowledgeSource,
    SourceScanFile,
)
from insight_review import mark_source_insights_outdated
from ollama_client import (
    EMBED_BATCH_MAX_CHUNKS,
    embedding_batch_slots,
    ensure_model_pulled,
    get_embeddings_batch,
    get_embedding,
    get_embedding_input_budget,
    is_gpu_accelerated,
)
from code_parser import CodeParser, fit_chunks_to_utf8_budget
from chunk_reindex import reindex_chunks_preserving_links
from tasks.edge_resolver import resolve_global_edges
from codena_models.repo_stats import compute_worktree_stats
from tasks.file_edges import refresh_code_file_edges
from tasks.shared import get_authenticated_url
from core import config

logger = logging.getLogger(__name__)
redis_client = redis.from_url(config.REDIS_URL)

# F-016: grobe Dateiklassifikation fürs generische Chunking (CodeParser ist
# language-agnostisch, siehe code_parser.py — das Feld landet nur informativ
# in metadata_json). Die eigentliche Strukturanalyse wird anschließend über
# STRUCTURE_PARSERS anhand der automatisch erkannten Sprache gewählt.
_DEFAULT_EXTENSIONS: dict[str, set[str]] = {
    **{language: set(suffixes) for language, suffixes in DEFAULT_LANGUAGE_EXTENSIONS.items()},
    "cobol": {".cbl", ".cob", ".cobol"},
    "copybook": {".cpy", ".copy", ".dcl"},
    "jcl": {".jcl", ".proc", ".prc", ".sdf", ".sdfp", ".enter"},
}
_JAVA_MODULE_METADATA_NAMES = {
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "gradle.properties",
}


def _delete_file_entities(db, *, source_id: int, file_path: str) -> None:
    """Delete one file's entities without cascading shared Java containers.

    Java package/module entities are shared across files, but their legacy
    ``file_path`` stores the first file that created them.  Deleting that file
    must therefore move the container to another surviving Java entity before
    deleting file-owned declarations; otherwise the self-referential CASCADE
    removes the package and declarations from unchanged files as well.
    """
    # Keep incoming references as explicit unresolved evidence.  PostgreSQL's
    # FK cascade would otherwise erase a caller edge together with a deleted
    # target before the unchanged caller gets reparsed, making a deletion look
    # like it never had a relationship at all.
    file_entity_ids = [
        entity_id
        for (entity_id,) in db.query(CodeEntity.id)
        .filter(CodeEntity.source_id == source_id, CodeEntity.file_path == file_path)
        .all()
    ]
    if file_entity_ids:
        db.query(CodeEdge).filter(CodeEdge.dst_entity_id.in_(file_entity_ids)).update(
            {CodeEdge.dst_entity_id: None, CodeEdge.resolution: "unresolved"},
            synchronize_session=False,
        )

    shared_types = ("package", "module")
    shared = (
        db.query(CodeEntity)
        .filter(
            CodeEntity.source_id == source_id,
            CodeEntity.file_path == file_path,
            CodeEntity.type.in_(shared_types),
        )
        .all()
    )

    for container in shared:
        if not rehome_shared_java_container(db, container, dying_file_path=file_path):
            db.execute(CodeEntity.__table__.delete().where(CodeEntity.id == container.id))
    db.execute(
        CodeEntity.__table__.delete().where(
            CodeEntity.source_id == source_id,
            CodeEntity.file_path == file_path,
        )
    )
    db.expire_all()


# O-074: anders als folder.py/webdav.py (SUPPORTED_EXTENSIONS-Allowlist) hatte
# GitConnector gar keine Dateityp-Filterung -- jede Datei im Repo wurde mit
# open(path, "r", errors="ignore") als Text gelesen, auch Bilder/Archive/
# Binärformate. Ergebnis (live an einem echten Bestand nachvollzogen): die
# Rohbytes "dekodieren" zu Steuerzeichen-Datenmüll, der dann durch bge-m3
# geschickt wird -- verschwendet Rechenzeit UND verschmutzt den Vektorindex
# mit Rauschen, das später als falscher Suchtreffer auftauchen kann. Diese
# Sperrliste deckt bekannte Formate ab, die byteweise als Text gelesen
# garantiert keinen sinnvollen Inhalt ergeben. PDF/DOCX/XLSX/PPTX sind
# bewusst mit drin: hier fehlt (anders als bei folder.py/webdav.py/dem
# lokalen Upload-Pfad) jede Extraktionsfunktion für dieses Format -- lieber
# ehrlich überspringen als denselben Datenmüll erzeugen. Eine geteilte
# Extraktion (analog zu O-031s extract_pdf_pages) wäre der bessere
# Folgeschritt, kein Ersatz für diese Sperrliste.
_SKIPPED_BINARY_EXTENSIONS = {
    # Bilder
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".ico",
    ".webp",
    ".tif",
    ".tiff",
    # Archive/komprimierte Formate
    ".zip",
    ".tar",
    ".gz",
    ".tgz",
    ".bz2",
    ".rar",
    ".7z",
    ".jar",
    ".war",
    # Ausführbare/kompilierte Dateien
    ".exe",
    ".dll",
    ".so",
    ".bin",
    ".class",
    ".pyc",
    ".o",
    # Office-Binärformate ohne geteilte Extraktionsfunktion in diesem Connector
    ".pdf",
    ".docx",
    ".doc",
    ".xlsx",
    ".xls",
    ".pptx",
    ".ppt",
}

# O-074 (Ergänzung): eine reine Endungssperre erfasst z. B. eine EBCDIC-
# Mainframe-Datei wie AWS.M2.CARDDEMO.ACCTDATA.PS nicht -- ".PS" sieht wie
# eine normale Textdatei aus, der Byteinhalt ist aber kein UTF-8 und
# "dekodiert" mit errors="ignore" zu genau demselben Steuerzeichen-Datenmüll
# wie ein Bild (live an diesem Fund beobachtet, siehe O-072s Notiz zu
# GitConnector._save_document_chunks). Anteil an nicht druckbaren
# Steuerzeichen (Whitespace ausgenommen), ab dem eine ansonsten gültige
# UTF-8-Datei als Datenmüll statt als Text gilt.
_MAX_CONTROL_CHAR_RATIO = 0.05


def _looks_like_text(raw: bytes) -> bool:
    """True, wenn `raw` sinnvoll als Text embedd-bar ist: gültiges UTF-8
    UND kein ungewöhnlich hoher Anteil an Steuerzeichen danach. EBCDIC (und
    andere Nicht-UTF-8-Kodierungen) fallen bereits beim strikten Decode
    durch; ein paar vereinzelte Steuerzeichen in echtem Text (z. B. Form
    Feed in alten COBOL-Quellen) bleiben unter der Schwelle toleriert."""
    if not raw:
        return True
    try:
        text, _ = decode_source(raw)
    except SourceDecodeError:
        return False
    return looks_like_text(text, _MAX_CONTROL_CHAR_RATIO)


# AP-4: Sprachen mit einem Eintrag in STRUCTURE_PARSERS (O-077) bekommen eine
# echte Strukturanalyse (parser/cobol/) statt des generischen CodeParser-
# Zeilenchunkings.


async def _run_prepare_hooks(
    wt: str,
    extensions: dict[str, set[str]],
    profiles_by_path: dict[str, BuildProfile | None] | None = None,
    language_by_path: dict[str, str] | None = None,
) -> dict[str, Any]:
    """O-079: ruft für jede Sprache mit Registry-Eintrag deren optionalen
    `prepare_source()`-Hook einmal auf, bevor die erste Datei dieser Sprache
    geparst wird -- generisch über STRUCTURE_PARSERS (core/registry.py),
    ohne dass dieser Connector weiß, was ein Hook tut oder wie er heißt.
    Vorher rief fetch_documents() dafür `_build_copybook_index()` fest
    verdrahtet auf, eine COBOL-spezifische Voranalyse mitten im sonst
    sprachneutralen Connector-Code.

    Mehrere Sprachen können sich denselben Hook teilen (COBOL/Copybook teilen
    sich `prepare_copybook_index` für den quellenweiten Copybook-Index) --
    der läuft dann trotzdem nur einmal, nicht pro Sprache."""
    prepared: dict[str, Any] = {}
    results_by_hook: dict[int, Any] = {}
    for lang, entry in STRUCTURE_PARSERS.items():
        hook = entry.prepare_source
        if hook is None:
            continue
        key = id(hook)
        if key not in results_by_hook:
            hook_kwargs = {}
            if "language_by_path" in inspect.signature(hook).parameters:
                hook_kwargs["language_by_path"] = language_by_path
            results_by_hook[key] = await asyncio.to_thread(
                functools.partial(hook, wt, extensions, profiles_by_path or {}, **hook_kwargs)
            )
        prepared[lang] = results_by_hook[key]
    return prepared


# Nur der Fetch/Worktree-Schritt läuft unter diesem Lock, nicht das komplette
# Einbetten — sonst blockiert ein langer Embed-Lauf jeden anderen Sync
# desselben Bare-Mirrors unnötig lange.
_GIT_FETCH_LOCK_SECONDS = 600


# Sprachen, deren Quellen häufig als Windows-ANSI statt UTF-8 vorliegen.
_LEGACY_ENCODING_LANGUAGES = frozenset({"cobol", "copybook", "jcl", "bms", "assembler", "kdcdef"})


_CLASSIFY_HEAD_BYTES = 8192
# Unbekannte Endungen bekommen einen Inhaltsblick: BS2000-Elemente heißen `P.NACHTLAUF` (Endung `.nachtlauf`).
# Ausgenommen sind Formate, die nie Quelltext sind.
_NO_SNIFF_SUFFIXES = frozenset(
    {
        ".md",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".webp",
        ".bmp",
        ".zip",
        ".jar",
        ".war",
        ".ear",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".tar",
        ".class",
        ".lock",
        ".log",
        ".csv",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".odt",
        ".ods",
        ".odp",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".bin",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".o",
        ".a",
        ".pyc",
        ".mp3",
        ".mp4",
        ".mov",
        ".avi",
        ".wav",
        ".iso",
        ".dat",
        ".db",
        ".sqlite",
    }
)


def _resolve_language_paths(spaces: dict, extensions: dict[str, set[str]]) -> list[tuple[str, str]]:
    """``spaces.language_paths``: Verzeichnispräfix -> Sprachlabel für Dateien, deren
    Endung nichts aussagt (Mainframe-Exporte nennen Members oft nur beim Namen).
    Längster Präfix zuerst; unbekannte Labels werden ignoriert."""
    raw = spaces.get("language_paths") if isinstance(spaces, dict) else None
    if not isinstance(raw, dict):
        return []
    known = set(extensions) | set(STRUCTURE_PARSERS)
    rules = [
        (prefix.strip("/"), label)
        for prefix, label in raw.items()
        if isinstance(prefix, str)
        and isinstance(label, str)
        and label in known
        and prefix.strip("/")
    ]
    return sorted(rules, key=lambda rule: len(rule[0]), reverse=True)


def _classify_paths(
    wt: str,
    paths: Iterable[str],
    extensions: dict[str, set[str]],
    language_paths: list[tuple[str, str]],
) -> dict[str, str]:
    """Sprache jeder Datei, einmal je Sync und vor dem Fingerprint.

    Reihenfolge: Endung, dann Pfadregel, dann (nur bei endungslosen Dateien) ein
    begrenzter Inhaltsblick. Dieselbe Antwort gilt für Profil, Copybook-Index,
    Fingerprint und Parser, damit sie nicht auseinanderlaufen."""
    result: dict[str, str] = {}
    for path in paths:
        language = classify_extension(path, extensions)
        ruled = False
        if language == "text":
            for prefix, label in language_paths:
                if path.startswith(prefix + "/"):
                    language, ruled = label, True
                    break
        suffix = os.path.splitext(path)[1].lower()
        if not ruled and (
            (language == "text" and suffix not in _NO_SNIFF_SUFFIXES)
            or (language in SCHEDULER_SNIFF_LANGUAGES and suffix in SCHEDULER_SUFFIXES)
        ):
            try:
                with open(os.path.join(wt, path), "rb") as handle:
                    head = handle.read(_CLASSIFY_HEAD_BYTES)
            except OSError:
                head = None
            language = classify_extension(path, extensions, content=head)
        result[path] = language
    return result


def _resolve_extension_config(spaces: dict) -> dict[str, set[str]]:
    """Konfigurierbar über CODENA_LANGUAGE_EXTENSIONS (Worker-weiter Default)
    und optional spaces.language_extensions (überschreibt pro Wissensquelle).
    Beide erwarten ein Mapping aus Sprachlabeln auf Dateiendungen. Die
    eingebauten Standard-Endungen decken gängige Programmiersprachen ab;
    die Konfiguration dient nur noch für kundenspezifische Endungen oder
    bewusste Overrides.

    O-078: der Schlüssel hieß bis 06.09.2026 `cobol_extensions`, obwohl
    `classify_extension()`/`_DEFAULT_EXTENSIONS` selbst nichts COBOL-
    Spezifisches tun (reine Endung-zu-Label-Zuordnung). Der alte Schlüssel
    wird als Fallback weitergelesen, damit bestehende Wissensquellen mit
    gespeicherter Alt-Konfiguration nicht brechen."""
    cfg = dict(_DEFAULT_EXTENSIONS)

    raw_env = os.environ.get("CODENA_LANGUAGE_EXTENSIONS") or os.environ.get(
        "CODENA_COBOL_EXTENSIONS"
    )
    if raw_env:
        try:
            cfg.update({k: set(v) for k, v in json.loads(raw_env).items()})
        except Exception:
            logger.warning("CODENA_LANGUAGE_EXTENSIONS ist kein gültiges JSON, ignoriere.")

    override = None
    if isinstance(spaces, dict):
        override = spaces.get("language_extensions") or spaces.get("cobol_extensions")
    if override:
        cfg.update({k: set(v) for k, v in override.items()})

    return {k: {e.lower() for e in exts} for k, exts in cfg.items()}


def classify_extension(
    path: str, extensions: dict[str, set[str]], content: str | bytes | None = None
) -> str:
    """Backward-compatible name for the repository language detector."""
    return detect_language(path, extensions, content=content)


_NAME_MARKER = "?"


def _name_state(name: str, copybook_index: CopybookIndex | None, copybook_hashes: dict) -> str:
    """Stand eines Copybook-Namens: leer, solange kein gleichnamiges Copybook existiert,
    sonst Pfade samt Hash aller Kandidaten. Ändert sich das, ändert sich die Auflösung."""
    candidates = (copybook_index or {}).get(name, [])
    return ",".join(sorted(f"{path}:{copybook_hashes.get(path, '')}" for path in candidates))


def _fingerprint_libraries(
    path: str,
    language: str,
    existing: SourceScanFile | None,
    copybook_hashes: dict[str, str],
    copybook_index: CopybookIndex | None,
    search_order: tuple[str, ...] = (),
) -> dict[str, str] | None:
    """O-137: präzise statt konservative Bibliotheks-Menge für den Analyse-Fingerprint.

    Eine Datei hängt von den Copybooks ab, die sie (transitiv) einbindet, und von den
    Namen, deren Auflösung vom Bestand abhängt (``?NAME``: fehlt oder mehrdeutig).
    Ein nicht auflösbarer Name wie ein Systemmember (DFHAID, SQLCA) macht den
    Fingerprint deshalb nicht mehr bestandsweit; er ändert sich nur, wenn ein
    gleichnamiges Copybook auftaucht.

    - Copybook-Dateien: die Kette aus dem Pass-0-Index (``dependency_state()``).
    - Programme: deren COPY-Ziele sind ohne Parse unbekannt, es gilt die beim LETZTEN
      Parse entdeckte Menge (``SourceScanFile.copybook_dependencies``). Ohne sie
      (neue Datei) bleibt es konservativ: der gesamte Copybook-Bestand.
    """
    if language not in {"cobol", "copybook"}:
        return None

    if language == "copybook" and copybook_index is not None:
        visited, names = copybook_mod.dependency_state([path], copybook_index, search_order)
        precise = {p: copybook_hashes[p] for p in visited if p in copybook_hashes}
        precise.update(
            {
                f"{_NAME_MARKER}{name}": _name_state(name, copybook_index, copybook_hashes)
                for name in names
            }
        )
        return precise

    if language == "cobol" and existing is not None and existing.copybook_dependencies is not None:
        # Ein seither gelöschtes Copybook fehlt in copybook_hashes - der
        # damit andere Fingerprint-Wert (statt KeyError) löst korrekt einen
        # Reparse aus, der die veraltete Abhängigkeit dann bereinigt.
        return {
            dependency: (
                _name_state(dependency[len(_NAME_MARKER) :], copybook_index, copybook_hashes)
                if dependency.startswith(_NAME_MARKER)
                else copybook_hashes.get(dependency, "")
            )
            for dependency in existing.copybook_dependencies
        }

    return copybook_hashes


def _discover_copybook_dependencies(
    result: ParseResult,
    copybook_index: CopybookIndex | None,
    search_order: tuple[str, ...] = (),
) -> set[str] | None:
    """O-137: die (transitiv) tatsächlich verwendete Abhängigkeitsmenge dieser gerade
    geparsten Datei: Copybook-Pfade plus ``?NAME`` für Namen, deren Auflösung vom
    Bestand abhängt. ``None`` nur ohne Copybook-Index."""
    if copybook_index is None:
        return None
    direct_paths: list[str] = []
    names: set[str] = set()
    for edge in result.edges:
        if edge.type != "COPY":
            continue
        followed, name = copybook_mod.dependencies_of(edge, copybook_index, search_order)
        direct_paths.extend(followed)
        if name is not None:
            names.add(name)
    visited, nested_names = copybook_mod.dependency_state(
        direct_paths, copybook_index, search_order
    )
    return visited | {f"{_NAME_MARKER}{name}" for name in names | nested_names}


def _analysis_dependency_paths(db, source_id: int) -> dict[str, set[str]]:
    """Return persisted file-to-file analysis dependencies for one source.

    The resolver stores resource targets in edge metadata, while code and
    resource edges may also already have a concrete ``dst_entity_id``. Using
    both forms means a changed, deleted, or moved target invalidates its
    unchanged caller on the next sync instead of leaving a stale edge behind.
    Uses targeted SQL joins and projections instead of loading all source
    entities and edges into Python memory.
    """
    SrcEntity = aliased(CodeEntity)
    DstEntity = aliased(CodeEntity)
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    dialect_name = getattr(bind, "name", "postgresql")
    if dialect_name == "sqlite":
        target_from_meta = func.nullif(
            func.json_extract(CodeEdge.meta_json, "$.target_file_path"), ""
        )
    else:
        target_from_meta = func.nullif(
            func.json_extract_path_text(CodeEdge.meta_json, "target_file_path"), ""
        )

    target_path_expr = func.coalesce(target_from_meta, DstEntity.file_path)

    rows = (
        db.query(SrcEntity.file_path, target_path_expr)
        .select_from(CodeEdge)
        .join(
            SrcEntity,
            and_(
                SrcEntity.id == CodeEdge.src_entity_id,
                SrcEntity.source_id == CodeEdge.source_id,
            ),
        )
        .outerjoin(
            DstEntity,
            and_(
                DstEntity.id == CodeEdge.dst_entity_id,
                DstEntity.source_id == CodeEdge.source_id,
            ),
        )
        .filter(
            CodeEdge.source_id == source_id,
            SrcEntity.file_path.isnot(None),
            SrcEntity.file_path != "",
            target_path_expr.isnot(None),
            target_path_expr != "",
            target_path_expr != SrcEntity.file_path,
        )
        .distinct()
        .all()
    )

    dependencies: dict[str, set[str]] = defaultdict(set)
    for source_path, target_path in rows:
        dependencies[source_path].add(target_path)
    return dependencies


def _java_module_metadata_paths(
    path: str, current_paths: set[str], module_info_paths: tuple[str, ...] | None = None
) -> set[str]:
    """Find checked-in build/module descriptors affecting a Java source file.

    This is intentionally path-based and conservative: Codena does not run a
    Maven/Gradle build or resolve external dependencies. A module descriptor
    or build file changing is nevertheless enough reason to reparse the Java
    sources in that module.
    """
    module = module_from_path(path)
    module_root = "" if module in (None, ".") else module.strip("/")
    prefixes = [""]
    if module_root:
        parts = module_root.split("/")
        prefixes.extend("/".join(parts[:index]) for index in range(1, len(parts) + 1))

    dependencies: set[str] = set()
    for prefix in prefixes:
        for name in _JAVA_MODULE_METADATA_NAMES:
            candidate = f"{prefix}/{name}" if prefix else name
            if candidate in current_paths:
                dependencies.add(candidate)

    if module_info_paths is None:
        module_info_paths = tuple(
            candidate for candidate in current_paths if candidate.endswith("/module-info.java")
        )
    for candidate in module_info_paths:
        if not module_root or candidate.startswith(module_root + "/"):
            dependencies.add(candidate)
    return dependencies


_PROFILE_FIELDS = {
    "compiler_family",
    "compiler_version",
    "source_format",
    "source_columns",
    "encoding",
    "debug_mode",
    "literal_delimiter",
    "defines",
    "copy_search_order",
}


def _profile_fragment(raw: object) -> ProfileFragment | None:
    """Konvertiert die bereits gespeicherte Git-Quellenkonfiguration in ein
    O-121-Fragment. Eine Bedienoberfläche oder ein Importformat gehört weiter
    zu O-151; der Connector liest hier nur den bestehenden JSON-Konfigurations-
    container ``spaces.build_profile``.
    """
    if not isinstance(raw, dict):
        return None
    values = {key: value for key, value in raw.items() if key in _PROFILE_FIELDS}
    if not values:
        return None
    if isinstance(values.get("copy_search_order"), list):
        values["copy_search_order"] = tuple(values["copy_search_order"])
    if isinstance(values.get("source_columns"), dict):
        try:
            values["source_columns"] = SourceColumns(**values["source_columns"])
        except (TypeError, ValueError):
            # O-151 verantwortet die Konfigurationsoberfläche und ihre
            # Diagnose. Bis dahin darf ungültiges gespeichertes JSON keinen
            # Importabbruch verursachen; es wirkt schlicht nicht als Layout.
            values.pop("source_columns")
    return ProfileFragment(**values)


def _resolve_document_profile(spaces: dict, path: str) -> BuildProfile | None:
    """Löst das effektive O-121-Profil einer Git-Datei auf.

    ``build_profile.source`` gilt für das ganze Repository;
    ``build_profile.paths`` kann Verzeichnispräfixe gezielt übersteuern. Das
    ist absichtlich nur ein Lesekontrakt für die vorhandene JSON-Konfiguration
    (keine neue Einstellungsoberfläche, O-151). Bei überlappenden Präfixen
    gewinnt der längste, also spezifischste Pfad.
    """
    config = spaces.get("build_profile") if isinstance(spaces, dict) else None
    if not isinstance(config, dict):
        return None

    source = _profile_fragment(config.get("source", config))
    path_fragment = None
    path_configs = config.get("paths")
    if isinstance(path_configs, dict):
        normalized_path = path.strip("/")
        matches = [
            (prefix.strip("/"), raw)
            for prefix, raw in path_configs.items()
            if isinstance(prefix, str)
            and (
                normalized_path == prefix.strip("/")
                or normalized_path.startswith(prefix.strip("/") + "/")
            )
        ]
        if matches:
            _, raw = max(matches, key=lambda item: len(item[0]))
            path_fragment = _profile_fragment(raw)

    profile, _ = resolve_profile(source=source, path=path_fragment)
    return profile


def _reuse_unchanged_embeddings(
    chunks: list[dict], old_chunks: list[DocumentChunk], embedding_model: str | None = None
) -> list[dict]:
    """Übernimmt Vektoren textgleicher Vorgänger-Chunks und gibt nur die
    verbleibenden Inhalte zum neuen Embedding zurück (O-122)."""
    reusable = {
        chunk.content: chunk.embedding
        for chunk in old_chunks
        if chunk.embedding is not None
        and (embedding_model is None or getattr(chunk, "embedding_model", None) == embedding_model)
    }
    for chunk in chunks:
        if chunk["content"] in reusable:
            chunk["embedding"] = reusable[chunk["content"]]
    return [chunk for chunk in chunks if "embedding" not in chunk]


@asynccontextmanager
async def _git_fetch_lock(fingerprint: str, log=None):
    """Verhindert paralleles Fetch/Worktree-Setup auf demselben Bare-Mirror,
    wenn zwei Wissensquellen (verschiedene Branches) desselben Repos
    gleichzeitig synchronisieren. Anders als beim Sync-Lock ist Überspringen
    hier keine Option — der Fetch muss passieren — daher blockierendes Warten
    statt Verzicht."""
    lock_key = f"lock:git_fetch:{fingerprint}"
    owner = uuid.uuid4().hex
    waited = 0
    announced = False
    while not redis_client.set(lock_key, owner, nx=True, ex=_GIT_FETCH_LOCK_SECONDS):
        if not announced and log:
            log("Bare-Mirror wird gerade von einer anderen Wissensquelle aktualisiert, warte…")
            announced = True
        if waited >= _GIT_FETCH_LOCK_SECONDS:
            raise TimeoutError(
                f"Bare-Mirror-Lock für {fingerprint} nach {_GIT_FETCH_LOCK_SECONDS}s nicht frei geworden."
            )
        await asyncio.sleep(1)
        waited += 1
    try:
        yield
    finally:
        current = redis_client.get(lock_key)
        if current == owner.encode("utf-8"):
            redis_client.delete(lock_key)


class GitConnector(BaseConnector):
    """
    Connector für Git-Repositories. Bare-Mirror + Worktree statt Flat-Clone
    (F-019, monorepo-tauglich), resumable über SourceScanFile (NF-004).
    """

    def __init__(self, source_id: int) -> None:
        super().__init__(source_id)
        self._new_commit: str | None = None
        # O-079: pro Sprache das Ergebnis ihres optionalen prepare_source-
        # Hooks (STRUCTURE_PARSERS[lang], core/registry.py), gefüllt in
        # fetch_documents() bevor die erste Datei geparst wird. Für COBOL/
        # Copybook ist das der quellenweite Copybook-Index (Pass 0, AP-4),
        # den copybook.scan() zur COPY-Auflösung braucht -- dieser Connector
        # muss das aber nicht wissen, er reicht das Ergebnis nur durch.
        self._prepared_by_lang: dict[str, Any] = {}
        # O-122: `fetch_documents()` bestimmt das aufgelöste Profil zusammen
        # mit dem Resume-Fingerprint. Beim später parallel laufenden Parse
        # wird genau dieses Objekt verwendet, statt die Konfiguration erneut
        # (und potenziell anders) zu lesen.
        self._profiles_by_path: dict[str, BuildProfile | None] = {}
        self._language_by_path: dict[str, str] = {}
        # O-137: aktueller Copybook-Pfad -> Git-Blob-SHA, gefüllt in
        # fetch_documents() - _save_document_chunks() braucht das, um die
        # dort neu entdeckte Abhängigkeitsmenge in Blob-SHAs statt nur
        # Pfade umzuwandeln (siehe _discover_copybook_dependencies()).
        self._copybook_hashes: dict[str, str] = {}
        # Prozess-Pool für CPU-gebundenes Strukturparsen (parse_pool.py). Nur
        # sync() schaltet ihn ein; direkte _embed_document()-Aufrufe (Tests)
        # parsen weiter im Thread. Angelegt wird er lazy beim ersten Parse,
        # weil _prepared_by_lang erst in fetch_documents() befüllt wird.
        self._parse_workers = 0
        self._parse_pool = None
        self._parse_pool_lock = asyncio.Lock()
        self._parse_isolation_lock = asyncio.Lock()

    async def _get_parse_pool(self):
        if self._parse_pool is None and self._parse_workers > 1:
            async with self._parse_pool_lock:
                if self._parse_pool is None and self._parse_workers > 1:
                    pool = None
                    try:
                        pool = parse_pool.create_pool(self._parse_workers, self._prepared_by_lang)
                        # Start-Check: ohne ihn würde ein nicht startbarer Pool jede
                        # Datei still auf den Text-Fallback schicken.
                        await asyncio.get_running_loop().run_in_executor(pool, parse_pool._ping)
                        self._parse_pool = pool
                    except Exception as exc:
                        self._log(
                            f"Parse-Prozess-Pool nicht startbar ({type(exc).__name__}: {exc}) "
                            "— nutze Thread-Parsing."
                        )
                        self._parse_workers = 0
                        if pool is not None:
                            pool.shutdown(wait=False, cancel_futures=True)
        return self._parse_pool

    async def _parse_structure(self, entry, lang: str, doc, parse_kwargs: dict[str, Any]):
        pool = await self._get_parse_pool()
        if pool is None:
            return await asyncio.to_thread(
                entry.parse, doc["content"], doc["storage_key"], **parse_kwargs
            )
        try:
            return await self._parse_in_pool(pool, lang, doc, parse_kwargs)
        except parse_pool.ParseTimeout:
            if self._parse_pool is pool:
                self._parse_pool = None
            raise
        except BrokenProcessPool:
            # Stirbt ein Prozess (Speicher-Kill), scheitern alle laufenden Dateien des Pools, ohne
            # dass erkennbar wäre, welche es war. Nie im Hauptprozess nachparsen: Die Giftdatei
            # nähme sonst den ganzen Worker mit. Der nächste Aufruf legt einen neuen Pool an.
            if self._parse_pool is pool:
                self._parse_pool = None
            pool.shutdown(wait=False)
            return await self._parse_isolated(lang, doc, parse_kwargs)

    @staticmethod
    async def _parse_in_pool(pool, lang: str, doc, parse_kwargs: dict[str, Any]):
        args = (lang, doc["content"], doc["storage_key"], parse_kwargs.get("profile"))
        return await parse_pool.parse(pool, *args)

    async def _parse_isolated(self, lang: str, doc, parse_kwargs: dict[str, Any]):
        """Parst eine Datei allein in einem eigenen Prozess, damit nur die Schuldige scheitert."""
        async with self._parse_isolation_lock:
            self._log(f"Parse-Prozess abgestürzt — prüfe '{doc['title']}' einzeln.")
            pool = parse_pool.create_pool(1, self._prepared_by_lang)
            try:
                return await self._parse_in_pool(pool, lang, doc, parse_kwargs)
            except BrokenProcessPool as exc:
                raise RuntimeError(
                    "Parser-Prozess beim Parsen dieser Datei beendet, vermutlich Speicherlimit"
                ) from exc
            finally:
                pool.shutdown(wait=False)

    async def _embed_document(self, doc: Document, semaphore: asyncio.Semaphore):
        async with semaphore:
            # O-072: bis zu EMBED_CONCURRENCY Dateien laufen gleichzeitig,
            # aber vorher loggte nur "fertig"/"Fehler" pro Datei -- aus dem
            # Sync-Log allein ließ sich nie ablesen, an welcher Datei gerade
            # tatsächlich gearbeitet wird, nur wie viele noch offen sind.
            self._log(f"Embedding gestartet für '{doc['title']}'.")
            lang = doc.get("extra_meta", {}).get("language", "text")

            parse_start = time.monotonic()
            parse_result: ParseResult | None = None
            entry = STRUCTURE_PARSERS.get(lang)
            if entry is not None and not doc["extra_meta"].get("deleted"):
                # F-020…034: struktur-bewusstes Parsen statt generischem
                # Zeilenchunking - parse_program()/parse_copybook() (und jeder
                # weitere STRUCTURE_PARSERS-Eintrag, O-077) sind rein
                # in-memory (E-6), deshalb in einen Thread ausgelagert wie
                # das generische Chunking auch (CPU-gebunden, würde sonst den
                # Event-Loop blockieren). prepared_source ist das Ergebnis von
                # entry.prepare_source() (O-079), sofern die Sprache einen
                # Hook hat -- sonst None.
                profile = self._profiles_by_path.get(doc["storage_key"])
                parse_kwargs = {"prepared_source": self._prepared_by_lang.get(lang)}
                # Registry-Einträge sind bewusst auch für künftige, nicht
                # COBOL-spezifische Strukturparser offen (O-077). Nur ein
                # tatsächlich konfiguriertes COBOL-Profil wird deshalb als
                # zusätzlicher Parser-Eingabewert übergeben.
                if profile is not None:
                    parse_kwargs["profile"] = profile
                try:
                    parse_result = await self._parse_structure(entry, lang, doc, parse_kwargs)
                    if doc["extra_meta"].get("encoding_fallback"):
                        parse_result.diagnostics.append(
                            fallback_diagnostic(doc["extra_meta"].get("encoding"))
                        )
                    chunks = [
                        {
                            "content": c.content,
                            "start_line": c.start_line,
                            "end_line": c.end_line,
                            "meta": c.meta,
                        }
                        for c in parse_result.chunks
                    ]
                except Exception as exc:
                    # A malformed or not-yet-supported construct in one file
                    # must never abort the repository-wide async task batch.
                    # Preserve searchable source text and expose the structural
                    # gap as a per-file partial result for a later reindex.
                    error_msg = f"Strukturparser fehlgeschlagen: {describe_failure(exc)}"
                    doc["extra_meta"]["parse_status"] = "partial"
                    doc["extra_meta"]["parse_error"] = error_msg
                    self._log(f"{error_msg} in '{doc['title']}', nutze Textfallback.")
                    logger.warning(
                        "Strukturparser fehlgeschlagen für '%s' (%s)",
                        doc["title"],
                        lang,
                        exc_info=exc,
                    )
                    parser = CodeParser(lang)
                    chunks = await asyncio.to_thread(
                        parser.chunk_file, doc["content"], chunk_size=config.CHUNK_SIZE
                    )
            else:
                parser = CodeParser(lang)
                chunks = await asyncio.to_thread(
                    parser.chunk_file, doc["content"], chunk_size=config.CHUNK_SIZE
                )

            # Auch Strukturparser liefern überlange Abschnitte (generierter Code, Base64 in einer
            # Zeile). Über dem Budget schlüge die Einbettung fehl, die Datei fiele aus dem Index.
            chunks = fit_chunks_to_utf8_budget(
                chunks, get_embedding_input_budget(self.embedding_model)
            )

            parse_duration_ms = int((time.monotonic() - parse_start) * 1000)
            chunk_count = len(chunks)

            # O-122: Ein Profil- oder Bibliothekswechsel kann die Struktur
            # ändern, obwohl einzelne indexierbare Textpassagen identisch
            # bleiben. Diese Vektoren werden aus den bisherigen Chunks
            # wiederverwendet; nur wirklich neuer Inhalt geht an das
            # Embedding-Modell.
            old_chunks: list[DocumentChunk] = []
            if doc["extra_meta"].get("analysis_fingerprint"):
                old_chunks = (
                    self.db.query(DocumentChunk)
                    .filter(
                        DocumentChunk.source_id == self.source_id,
                        DocumentChunk.file_path == doc["storage_key"],
                    )
                    .all()
                )
            to_embed = _reuse_unchanged_embeddings(chunks, old_chunks, self.embedding_model)
            embed_batch_size = len(to_embed)
            embeddings = []
            admission_wait_ms = 0
            if to_embed:
                # O-314: Große Text-/Datenartefakte in begrenzte, faire Batches
                # unterteilen, damit einzelne Dateien mit vielen Chunks nicht
                # minutenlang Inferenz-Slots blockieren. Zwischen den Batches
                # wird kurz an die Event-Loop abgegeben (0.05s Pause), damit
                # wartende Chat-Anfragen oder andere Dateien einen Inferenz-Slot
                # erhalten können.
                fair_batch_size = int(
                    os.getenv("EMBED_FAIR_BATCH_SIZE", str(EMBED_BATCH_MAX_CHUNKS or 20))
                )
                with track_admission_wait() as wait_times:
                    try:
                        for offset in range(0, len(to_embed), fair_batch_size):
                            batch = to_embed[offset : offset + fair_batch_size]
                            batch_embeddings = await get_embeddings_batch(
                                [c["content"] for c in batch], model=self.embedding_model
                            )
                            embeddings.extend(batch_embeddings)
                            if offset + fair_batch_size < len(to_embed):
                                await asyncio.sleep(0.05)
                    except Exception as e:
                        # str(e) ist bei httpx.TimeoutException & Co. oft leer -- der
                        # Exception-Typname macht die Meldung erst brauchbar (sonst
                        # nur "Embedding-Fehler für X: " ohne jeden Hinweis, was
                        # schiefging). Datei ist trotzdem nicht verloren: chunks
                        # bleiben ohne "embedding"-Feld, reindex_chunks_preserving_links
                        # embedded sie unten einzeln nach (langsamer, aber vollständig).
                        self._log(f"Embedding-Fehler für '{doc['title']}': {type(e).__name__}: {e}")
                admission_wait_ms = sum(wait_times) if wait_times else 0

            for chunk, embedding in zip(to_embed, embeddings):
                chunk["embedding"] = embedding

            # O-314: Granulare Metriken je Datei festhalten
            doc["extra_meta"]["metrics"] = {
                "parse_duration_ms": parse_duration_ms,
                "chunk_count": chunk_count,
                "embed_batch_size": embed_batch_size,
                "admission_wait_ms": admission_wait_ms,
            }

            return doc, chunks, parse_result

    async def _save_document_chunks(
        self, doc: Document, chunks: list[dict], parse_result: ParseResult | None = None
    ) -> int:
        def build_chunk(chunk, embedding):
            return DocumentChunk(
                project_id=self.source.project_id,
                source_id=self.source.id,
                file_path=doc["storage_key"],
                content=chunk["content"],
                start_line=chunk["start_line"],
                end_line=chunk["end_line"],
                embedding=embedding,
                embedding_model=self.embedding_model,
                metadata_json={
                    **doc["extra_meta"],
                    "url": doc["url"],
                    "title": doc["title"],
                    "source_type": doc["source_type"],
                    "embedding_model": self.embedding_model,
                    **(chunk.get("meta") or {}),
                },
            )

        async def embed_content(content):
            return await get_embedding(content, model=self.embedding_model)

        def on_embed_error(chunk, e):
            # Without this, a chunk that fails the per-chunk fallback embed
            # inside reindex_chunks_preserving_links (get_embedding has no
            # retry, unlike the batch path above) was dropped in complete
            # silence -- the file still logged as "'X' indexiert (0 Chunks)",
            # indistinguishable from a genuinely empty file like .gitkeep.
            # Found via a real CardDemo import: an EBCDIC data file's batch
            # embed failed (logged), the fallback then failed for every one
            # of its chunks too, and none of that showed up anywhere.
            # Keep the previous file revision intact when even one chunk is
            # missing. The outer rollback records an error and permits retry.
            raise RuntimeError(
                f"Embedding unvollständig: Embedding-Fehler für '{doc['title']}' "
                f"(Chunk übersprungen): {type(e).__name__}: {e}"
            ) from e

        path = doc["storage_key"]
        try:
            # Finish asynchronous fallback work before changing any DB rows.
            # Concurrent embedding tasks log through the same session and can
            # commit it; yielding halfway through a replacement is not atomic.
            for chunk in chunks:
                if "embedding" not in chunk:
                    try:
                        embedding = await embed_content(chunk["content"])
                        if not embedding:
                            raise ValueError("Embedding-Modell lieferte leeren Vektor")
                        chunk["embedding"] = embedding
                    except Exception as exc:
                        on_embed_error(chunk, exc)
            # Ab hier bis zum Commit schreibt nur diese Datei: kein Zwischen-Commit
            # durch parallele Log-Zeilen (siehe BaseConnector._file_write).
            with self._file_write():
                count = await reindex_chunks_preserving_links(
                    self.db,
                    source_id=self.source.id,
                    file_path=path,
                    chunks=chunks,
                    build_chunk=build_chunk,
                    embed_content=embed_content,
                    on_embed_error=on_embed_error,
                )

                # NF-004: SourceScanFile wird im selben Commit wie die Chunks
                # aktualisiert — bricht der Sync danach ab, überspringt der Resume-Check
                # in fetch_documents() diese Datei beim nächsten Anlauf.
                if doc["extra_meta"].get("deleted"):
                    self.db.query(SourceScanFile).filter(
                        SourceScanFile.source_id == self.source_id,
                        SourceScanFile.file_path == path,
                    ).delete()
                    # Entities dieser Datei sind wirklich weg (nicht nur reparst) -
                    # CASCADE auf eingehende Kanten aus anderen Dateien ist hier
                    # korrekt, anders als beim Reparse-Fall in structure_persist.py.
                    # Java-Package-/Module-Entities sind allerdings dateiübergreifend
                    # geteilt und werden deshalb vor dem Löschen umgehängt.
                    _delete_file_entities(self.db, source_id=self.source_id, file_path=path)
                else:
                    content_hash = doc["extra_meta"]["content_hash"]
                    fingerprint = doc["extra_meta"].get("analysis_fingerprint")

                    language = doc["extra_meta"].get("language", "text")
                    encoding = doc["extra_meta"].get("encoding")
                    parse_status = doc["extra_meta"].get("parse_status", "text_fallback")
                    parse_error = doc["extra_meta"].get(
                        "parse_error",
                        f"Sprache '{language}' hat keinen Strukturparser; als Text indexiert.",
                    )
                    if parse_result is not None:
                        # O-120: `errors == []` allein hieß bisher "ok" -- das
                        # übersah die O-119-Diagnosen (z.B. ein ANTLR-Syntaxfehler,
                        # der `errors` nie erreicht) und behandelte den F-029-
                        # Textfallback (keine PROCEDURE DIVISION) wie einen
                        # gewöhnlichen Fehlerfall statt wie eine eigene, dritte
                        # Kategorie. `classify_completeness()` bewertet stattdessen
                        # errors + diagnostics + den Fallback-Chunk-Marker
                        # gemeinsam (siehe core/model.py für die vier Werte).
                        parse_status, reasons = classify_completeness(parse_result)
                        parse_error = "; ".join(reasons) or None
                        persist_parse_result(
                            self.db,
                            project_id=self.source.project_id,
                            source_id=self.source_id,
                            file_path=path,
                            content_hash=content_hash,
                            result=parse_result,
                        )
                        # O-137: die gerade entdeckte (transitive) Copybook-
                        # Abhängigkeit dieser Datei für den NÄCHSTEN Sync
                        # merken, damit dessen Fingerprint-Vergleich präzise
                        # statt konservativ eingrenzen kann (siehe
                        # _fingerprint_libraries()). None (nicht eindeutig
                        # auflösbar) bleibt bewusst None statt {} - das ist der
                        # Unterschied zwischen "keine Abhängigkeiten" und
                        # "unbekannt, konservativ bleiben".
                        save_profile = self._profiles_by_path.get(path)
                        dependency_paths = _discover_copybook_dependencies(
                            parse_result,
                            self._prepared_by_lang.get("cobol"),
                            save_profile.copy_search_order if save_profile is not None else (),
                        )
                        copybook_dependencies = (
                            {p: self._copybook_hashes.get(p, "") for p in dependency_paths}
                            if dependency_paths is not None
                            else None
                        )

                    existing = (
                        self.db.query(SourceScanFile)
                        .filter(
                            SourceScanFile.source_id == self.source_id,
                            SourceScanFile.file_path == path,
                        )
                        .first()
                    )
                    if existing:
                        existing.content_hash = content_hash
                        existing.analysis_fingerprint = fingerprint
                        existing.language = language
                        existing.encoding = encoding
                        if parse_result is not None:
                            existing.parse_status = parse_status
                            existing.parse_error = parse_error
                            existing.copybook_dependencies = copybook_dependencies
                    else:
                        self.db.add(
                            SourceScanFile(
                                source_id=self.source_id,
                                file_path=path,
                                content_hash=content_hash,
                                analysis_fingerprint=fingerprint,
                                parse_status=parse_status,
                                parse_error=parse_error,
                                language=language,
                                encoding=encoding,
                                copybook_dependencies=(
                                    copybook_dependencies if parse_result is not None else None
                                ),
                            )
                        )

                self.db.commit()
            return count

        except Exception as e:
            # F-029 gilt auch für DB-seitige Persistenzfehler (z.B. ein
            # Constraint-Verstoß durch einen Parser-Grenzfall), nicht nur für
            # nicht-lesbare Dateien: eine einzelne Datei darf nie den
            # gesamten Sync mitreißen. Ohne den Rollback hier bliebe die
            # Session nach einem fehlgeschlagenen flush() "vergiftet" - jeder
            # weitere Query/Commit in diesem Sync-Lauf würde mit derselben
            # "transaction has been rolled back"-Meldung fehlschlagen.
            self.db.rollback()
            error_msg = str(e)
            doc["extra_meta"]["index_error"] = error_msg
            self._log(f"Fehler bei '{doc['title']}', Datei übersprungen: {error_msg}")

            if not doc["extra_meta"].get("deleted"):
                content_hash = doc["extra_meta"].get("content_hash", "")
                fingerprint = doc["extra_meta"].get("analysis_fingerprint")
                existing = (
                    self.db.query(SourceScanFile)
                    .filter(
                        SourceScanFile.source_id == self.source_id,
                        SourceScanFile.file_path == path,
                    )
                    .first()
                )
                if existing:
                    existing.content_hash = content_hash
                    existing.analysis_fingerprint = fingerprint
                    existing.parse_status = "error"
                    existing.parse_error = error_msg
                    existing.language = doc["extra_meta"].get("language", "text")
                    existing.encoding = doc["extra_meta"].get("encoding")
                else:
                    self.db.add(
                        SourceScanFile(
                            source_id=self.source_id,
                            file_path=path,
                            content_hash=content_hash,
                            analysis_fingerprint=fingerprint,
                            parse_status="error",
                            parse_error=error_msg,
                            language=doc["extra_meta"].get("language", "text"),
                            encoding=doc["extra_meta"].get("encoding"),
                        )
                    )
                self.db.commit()

            return 0

    def _record_skip(
        self,
        path: str,
        content_hash: str,
        fingerprint: str,
        reason: str,
        *,
        language: str = "text",
        encoding: str | None = None,
    ) -> None:
        """O-120: eine Datei, die wegen `_SKIPPED_BINARY_EXTENSIONS`, der
        Größengrenze oder fehlgeschlagener UTF-8-Erkennung nie an
        `_save_document_chunks()` geht, hinterließ bisher NUR eine
        `self._log()`-Zeile -- kein SourceScanFile-Eintrag, also unsichtbar
        für Diagnosebericht/Editor/API. Damit fehlte "übersprungen" als
        eigener, abfragbarer Status komplett (siehe core/model.py::
        AnalysisStatus). Contentbezogener Hash ist an dieser Stelle im
        `to_process`-Loop bereits bekannt, macht die Datei damit auch
        resumable wie jede embedded Datei.
        """
        existing = (
            self.db.query(SourceScanFile)
            .filter(SourceScanFile.source_id == self.source_id, SourceScanFile.file_path == path)
            .first()
        )
        if existing:
            existing.content_hash = content_hash
            existing.analysis_fingerprint = fingerprint
            existing.parse_status = "skipped"
            existing.parse_error = reason
            existing.language = language
            existing.encoding = encoding
        else:
            self.db.add(
                SourceScanFile(
                    source_id=self.source_id,
                    file_path=path,
                    content_hash=content_hash,
                    analysis_fingerprint=fingerprint,
                    parse_status="skipped",
                    parse_error=reason,
                    language=language,
                    encoding=encoding,
                )
            )
        self.db.commit()

    async def fetch_documents(self, force_reindex: bool = False) -> AsyncIterator[Document]:
        spaces = self.source.spaces or {}
        if isinstance(spaces, str):
            try:
                spaces = json.loads(spaces)
            except Exception:
                spaces = {}

        requested_branch = self.source.branch or spaces.get("branch")
        sparse_paths = spaces.get("sparse_paths")
        extensions = _resolve_extension_config(spaces)

        if not self.source.repo_fingerprint:
            self.source.repo_fingerprint = git_utils.compute_repo_fingerprint(self.source.url)
            self.db.commit()
        fingerprint = self.source.repo_fingerprint

        local = is_local_git_url(self.source.url)
        if local:
            path = within_watched_root(local_git_path(self.source.url))
            if path is None or local_repository_kind(path) is None:
                raise FileNotFoundError(
                    f"Kein Repository unter {local_git_path(self.source.url)} (unterhalb von {WATCHED_ROOT}). "
                    "Wurde die Kopie verschoben oder gelöscht?"
                )
        auth_url = get_authenticated_url(self.source.url, self.source.username, self.source.token)
        branch = (
            requested_branch
            or await asyncio.to_thread(git_utils.remote_default_branch, auth_url)
            or "main"
        )
        bare = git_utils.bare_path(REPOS_ROOT, fingerprint)
        wt = git_utils.worktree_path(REPOS_ROOT, self.source_id)

        async with _git_fetch_lock(fingerprint, log=self._log):
            await asyncio.to_thread(
                git_utils.ensure_bare_mirror, REPOS_ROOT, fingerprint, auth_url, self._log
            )
            await asyncio.to_thread(git_utils.fetch_branch, bare, branch, self._log, local)

            worktree_is_new = not os.path.isdir(wt)
            if worktree_is_new:
                await asyncio.to_thread(
                    git_utils.ensure_worktree, bare, wt, branch, sparse_paths, self._log
                )
            else:
                await asyncio.to_thread(git_utils.reset_worktree_to_branch, wt, branch)

        current_hashes = await asyncio.to_thread(git_utils.list_tracked_files, wt)
        excluded_java_paths = {
            path for path in current_hashes if _is_java_build_excluded(path, extensions)
        }
        if excluded_java_paths:
            self._log(
                f"{len(excluded_java_paths)} Java-Datei(en) aus Build-/IDE-Verzeichnissen werden ignoriert."
            )
        language_by_path = await asyncio.to_thread(
            _classify_paths,
            wt,
            current_hashes,
            extensions,
            _resolve_language_paths(spaces, extensions),
        )
        self._language_by_path = language_by_path
        profiles_by_path = {
            path: _resolve_document_profile(spaces, path)
            for path in current_hashes
            if language_by_path[path] in {"cobol", "copybook"}
        }

        # O-079: registry-deklarierte Vorlauf-Hooks statt eines fest
        # benannten _build_copybook_index()-Aufrufs - für COBOL/Copybook
        # baut das (wie zuvor) bei jedem Sync über den vollen Baum den
        # Copybook-Index (Pass 0, Plan §6.4/E-2), siehe
        # cobol/prepare.py::prepare_copybook_index.
        self._prepared_by_lang = await _run_prepare_hooks(
            wt, extensions, profiles_by_path, language_by_path
        )

        new_commit = await asyncio.to_thread(git_utils.current_commit, wt)
        self._new_commit = new_commit
        cursor = self.source.sync_cursor or {}
        old_commit = cursor.get("last_commit")

        # O-122: Der bisherige Resume-Schlüssel bestand nur aus dem Blob-SHA.
        # Ein unveränderter Git-Commit durfte deshalb sofort zurückkehren,
        # obwohl ein Profil-, Parser- oder Copybook-Wechsel dasselbe Programm
        # anders analysieren kann. Der Git-Index ist billig zu lesen; wir
        # vergleichen daher bei jedem Lauf pro materialisierter Datei den
        # vollständigen Analyse-Fingerprint. Unveränderte Eingaben bleiben
        # weiterhin ohne Datei-I/O, Parse oder Embedding inkrementell.
        existing_records = {
            r.file_path: r
            for r in self.db.query(SourceScanFile)
            .filter(SourceScanFile.source_id == self.source_id)
            .all()
        }
        # Excluded build/vendor files are deliberately journaled as skipped
        # below. They first pass through the deletion path so stale chunks and
        # entities cannot remain searchable, then receive a visible skip row.
        deleted_paths = sorted((set(existing_records) - set(current_hashes)) | excluded_java_paths)

        if worktree_is_new or not old_commit:
            self._log("Vollständige Ersteinlesung des Worktrees…")
        elif force_reindex:
            self._log("Vollständige Neu-Analyse erzwungen; alle Dateien werden erneut verarbeitet…")
        elif old_commit == new_commit:
            self._log("Repository unverändert; prüfe Analyse-Fingerprints…")

        copybook_hashes = {
            path: blob_sha
            for path, blob_sha in current_hashes.items()
            if language_by_path[path] == "copybook"
        }
        self._copybook_hashes = copybook_hashes
        analysis_dependencies = _analysis_dependency_paths(self.db, self.source_id)

        # Resumability (NF-004) bleibt erhalten, jetzt aber über sämtliche
        # Analyse-Eingaben. O-137: statt IMMER der gesamten Copybook-Sammlung
        # (konservativ, kann nie einen COPY-Aufrufer übersehen, invalidiert
        # dafür aber jede Datei bei JEDER Copybook-Änderung) grenzt
        # _fingerprint_libraries() dort präzise ein, wo das sicher möglich
        # ist - Details dort.
        # O-176: `language` MUSS hier mit durchgereicht werden. Vor O-122 stand
        # dieselbe Klassifikation direkt in der Verarbeitungsschleife unten (als
        # `lang`); O-122 zog sie für die Fingerprint-Berechnung hierher vor, ohne
        # sie an `to_process` weiterzugeben -- die Verarbeitungsschleife griff
        # seither auf denselben Schleifenvariablennamen `language` zu, der dort
        # nie neu zugewiesen wurde und deshalb den Wert der ALPHABETISCH LETZTEN
        # Datei aus dieser Schleife trug (Python kennt keine Block-Scopes).
        # Live an CardDemo beobachtet: letzte sortierte Datei war
        # 'scripts/upld_module.sh' -> 'text', wodurch jede COBOL-/Copybook-Datei
        # im Repo mit `language="text"` embedded wurde -- STRUCTURE_PARSERS.get()
        # traf nie, `parse_result` blieb None, persist_parse_result() lief nie,
        # macht code_entities/code_edges für JEDEN Git-Sync seit O-122 leer
        # (0 Zeilen bestandsweit bestätigt, nicht nur bei CardDemo).
        copybook_index = self._prepared_by_lang.get("cobol")
        to_process: list[tuple[str, str, str, str]] = []
        excluded_fingerprints: dict[str, tuple[str, str, str]] = {}
        self._profiles_by_path.clear()
        fingerprint_inputs: dict[str, dict[str, Any]] = {}
        module_info_paths = tuple(
            path for path in current_hashes if path.endswith("/module-info.java")
        )
        for path, blob_sha in sorted(current_hashes.items()):
            language = language_by_path[path]
            profile = profiles_by_path.get(path)
            parser_entry = STRUCTURE_PARSERS.get(language)
            dependencies = {
                f"module:{dependency}": current_hashes[dependency]
                for dependency in _java_module_metadata_paths(
                    path, current_hashes, module_info_paths
                )
            }
            fingerprint_inputs[path] = {
                "source_revision": blob_sha,
                "profile": profile,
                "parser_version": (
                    parser_entry.parser_version if parser_entry else "generic-chunker-2"
                ),
                "grammar_version": (
                    parser_entry.grammar_fingerprint()
                    if parser_entry and parser_entry.grammar_fingerprint
                    else "not-applicable"
                ),
                "libraries": _fingerprint_libraries(
                    path,
                    language,
                    existing_records.get(path),
                    copybook_hashes,
                    copybook_index,
                    profile.copy_search_order if profile is not None else (),
                ),
                "dependencies": dependencies,
                "embedding_model": self.embedding_model,
            }
            if os.path.splitext(path)[1].lower() == ".properties":
                fingerprint_inputs[path]["decoder_policy"] = (
                    "properties-utf8-then-iso-8859-1-v1"
                    if profile is None or not profile.encoding
                    else f"properties-explicit-{profile.encoding}-v1"
                )
        self._dependency_fingerprints = DependencyFingerprints(
            fingerprint_inputs, current_hashes, analysis_dependencies
        )

        for path, blob_sha in sorted(current_hashes.items()):
            content_hash = git_utils.blob_content_hash(blob_sha)
            language = language_by_path[path]
            fingerprint = self._dependency_fingerprints.for_path(path)
            if path in excluded_java_paths:
                excluded_fingerprints[path] = (content_hash, fingerprint, language)
                continue
            if not force_reindex and analysis_is_current(existing_records.get(path), fingerprint):
                continue
            self._profiles_by_path[path] = profiles_by_path.get(path)
            to_process.append((path, content_hash, fingerprint, language))

        total = len(to_process) + len(deleted_paths)
        self.source.total_files = total
        self.db.commit()

        # O-075: parsed_files/progress werden NICHT hier gesetzt -- das würde nur
        # zählen, was gelesen und in die Embedding-Pipeline eingereiht wurde,
        # nicht was tatsächlich fertig embedded/gespeichert ist. Reines Einlesen
        # ist schnell (lokaler Datenträger); sobald es durch ist, bliebe die
        # Anzeige für den ganzen restlichen (oft langen) Embedding-Nachlauf
        # eingefroren, obwohl im Hintergrund echt weitergearbeitet wird -- live
        # am CardDemo-Import beobachtet. Die tatsächliche Fortschrittsmeldung
        # sitzt jetzt in sync()s Abschluss-Verarbeitung (`for t in done:`), wo
        # ein Dokument wirklich fertig ist.
        for path in deleted_paths:
            yield Document(
                title=os.path.basename(path),
                content="",
                url=None,
                source_type="Git",
                storage_key=path,
                extra_meta={"language": "text", "branch": branch, "deleted": True},
            )

        for path in sorted(excluded_java_paths):
            content_hash, fingerprint, language = excluded_fingerprints[path]
            reason = "Build-/IDE-Verzeichnis ausgeschlossen; nicht als Quellcode indexiert."
            self._log(f"[SKIP] '{path}' {reason}")
            self._record_skip(
                path,
                content_hash,
                fingerprint,
                reason,
                language=language,
            )

        for path, content_hash, analysis_fp, language in to_process:
            if os.path.splitext(path)[1].lower() in _SKIPPED_BINARY_EXTENSIONS:
                reason = "Binärformat ohne Textextraktion, wird nicht embedded."
                self._log(f"[SKIP] '{path}' ist ein {reason}")
                self._record_skip(path, content_hash, analysis_fp, reason, language="binary")
                continue
            full_path = os.path.join(wt, path)
            try:
                file_size = os.path.getsize(full_path)
            except OSError:
                continue
            if file_size > MAX_READ_BYTES:
                self._log(f"[SKIP] '{path}' {SIZE_SKIP_REASON}")
                self._record_skip(
                    path, content_hash, analysis_fp, SIZE_SKIP_REASON, language=language
                )
                continue
            try:
                with open(full_path, "rb") as f:
                    raw = f.read(MAX_READ_BYTES)
            except Exception as e:
                self._log(f"Fehler beim Lesen von '{path}': {e}")
                continue
            profile = profiles_by_path.get(path)
            try:
                configured_encoding = profile.encoding if profile is not None else None
                is_properties = os.path.splitext(path)[1].lower() == ".properties"
                if language in _LEGACY_ENCODING_LANGUAGES:
                    content, codec = decode_legacy_source(raw, configured_encoding)
                else:
                    content, codec = decode_source(
                        raw,
                        configured_encoding,
                        fallback_encoding=(
                            "iso-8859-1" if is_properties and not configured_encoding else None
                        ),
                    )
                encoding_fallback = (
                    language in _LEGACY_ENCODING_LANGUAGES
                    and not configured_encoding
                    and codec != "utf-8"
                )
            except SourceDecodeError as error:
                hint = " (vermutlich Binärdaten)" if error.suspected_binary else ""
                reason = f"{error}{hint}, wird nicht embedded."
                self._log(f"[SKIP] '{path}' ist {reason}")
                self._record_skip(path, content_hash, analysis_fp, reason, language=language)
                continue
            # The bounded content signal completes extension-based detection
            # for extensionless shell scripts without executing them.
            language = self._language_by_path.get(path) or classify_extension(
                path, extensions, content=content
            )
            if not looks_like_text(content, _MAX_CONTROL_CHAR_RATIO):
                reason = (
                    f"kein sinnvoller {codec}-Text (zu viele Steuerzeichen), wird nicht embedded."
                )
                self._log(f"[SKIP] '{path}' ist {reason}")
                self._record_skip(
                    path,
                    content_hash,
                    analysis_fp,
                    reason,
                    language=language,
                    encoding=codec,
                )
                continue
            # O-175: looks_like_text() lässt leeren Inhalt bewusst durch (siehe
            # test_looks_like_text_accepts_empty_content) -- eine 0-Byte-Datei ist
            # kein Datenmüll, nur ohne Inhalt. folder.py/webdav.py überspringen so
            # etwas bereits ("[SKIP] Kein Textinhalt"), GitConnector tat das nicht
            # und ließ das Dokument bis zu _process_document()/_save_document_chunks()
            # durchlaufen, wo chunk_file("") eine leere Chunk-Liste liefert -- sichtbar
            # nur als irreführendes "indexiert (0 Chunks)" im Sync-Log, ohne den
            # skipped-Status aus O-120. Live an CardDemos 0-Byte-Marker-Dateien unter
            # scripts/markers/ beobachtet (CUSTFILE, CVTRA02Y, READCUST, ...).
            if not content.strip():
                reason = "leer (keine Textinhalte), wird nicht embedded."
                self._log(f"[SKIP] '{path}' ist {reason}")
                self._record_skip(
                    path,
                    content_hash,
                    analysis_fp,
                    reason,
                    language=language,
                    encoding=codec,
                )
                continue

            yield Document(
                title=os.path.basename(path),
                content=content,
                url=None,
                source_type="Git",
                storage_key=path,
                extra_meta={
                    "language": language,
                    "branch": branch,
                    "content_hash": content_hash,
                    "analysis_fingerprint": analysis_fp,
                    "encoding": codec,
                    "encoding_fallback": encoding_fallback,
                },
            )

    async def sync(self, force_reindex: bool = False) -> None:
        """
        Orchestriert Chunking und Embedding parallel (Semaphore), DB-Schreiben
        sequenziell. Der Git-Fetch/Worktree-Schritt selbst läuft unter einem
        eigenen, engeren Lock (siehe _git_fetch_lock) innerhalb von
        fetch_documents().
        """
        lock = SyncLock(self.source_id)
        if not lock.acquire():
            logger.warning(
                f"[Connector] Sync für KnowledgeSource {self.source_id} läuft bereits (Lock aktiv), überspringe."
            )
            return

        pending_tasks: set[asyncio.Task] = set()
        try:
            self.source = (
                self.db.query(KnowledgeSource).filter(KnowledgeSource.id == self.source_id).first()
            )
            if not self.source:
                logger.error(f"[Connector] KnowledgeSource {self.source_id} nicht gefunden.")
                return
            had_previous_sync = self.source.last_synced_at is not None
            self.embedding_model = self.source.embedding_model or config.EMBED_MODEL

            self._sync_start_time = datetime.now(timezone.utc)
            self.source.sync_status = "syncing"
            self.source.parse_started_at = self._sync_start_time
            self.source.progress = 0
            self.source.parsed_files = 0
            self.source.progress_message = "Initialisiere…"
            self.source.last_error = None
            self.source.error_kind = None
            self.source.sync_log = ""
            # Ein früher ausgeblendeter Job muss im Job-Center wieder erscheinen,
            # auch wenn der Sync nicht über die API angestoßen wurde (Zeitplan, Beat).
            self.db.query(JobCenterDismissal).filter(
                JobCenterDismissal.kind == "source",
                JobCenterDismissal.job_id == self.source_id,
            ).delete(synchronize_session=False)
            self.db.commit()

            self._log(
                f"Starte Sync für '{self.source.name}' "
                f"(ID: {self.source_id}, Typ: {self.source.type})…"
            )
            self._log(f"Stelle sicher, dass Embedding-Modell '{self.embedding_model}' bereit ist…")
            await ensure_model_pulled(self.embedding_model)

            # O-071: CPU-only-Ollama rechnet Batches intern sequentiell --
            # EMBED_CONCURRENCY parallele Anfragen stauen sich dort nur und
            # laufen in Timeout/Fallback-Schleifen. GPU-Installationen
            # O-314: Embedding-Nebenläufigkeit an die Batch-Slots des Endpunkts (Profil-Limit
            # abzüglich Chat-Reserve) anpassen, damit Batch-Anfragen sich nicht aufstauen.
            available_batch_slots = await embedding_batch_slots(self.embedding_model)
            if await is_gpu_accelerated(self.embedding_model):
                embed_concurrency = min(config.EMBED_CONCURRENCY, available_batch_slots)
            else:
                embed_concurrency = min(
                    config.EMBED_CONCURRENCY,
                    config.EMBED_CONCURRENCY_CPU_ONLY,
                    available_batch_slots,
                )
                self._log(
                    f"Ollama läuft CPU-only — drossle Embedding-Nebenläufigkeit auf {embed_concurrency} "
                    f"(statt {config.EMBED_CONCURRENCY})."
                )
            semaphore = asyncio.Semaphore(embed_concurrency)
            self._parse_workers = min(parse_pool.default_workers(), embed_concurrency)
            self._log(
                f"Strukturparsing: {max(self._parse_workers, 1)} Prozess(e), "
                f"{embed_concurrency} Dateien parallel."
            )

            async def doc_producer():
                async for doc in self.fetch_documents(force_reindex=force_reindex):
                    task = asyncio.create_task(self._embed_document(doc, semaphore))
                    yield task

            total_chunks = 0
            processed = 0
            failed_files = 0

            async def finish(t):
                nonlocal total_chunks, processed, failed_files
                doc, chunks, parse_result = await t
                chunk_count = await self._save_document_chunks(doc, chunks, parse_result)
                total_chunks += chunk_count
                processed += 1
                self.has_changes = True
                if not doc["extra_meta"].get("index_error"):
                    metrics = doc.get("extra_meta", {}).get("metrics")
                    metric_suffix = (
                        f", Parse: {metrics['parse_duration_ms']}ms, "
                        f"Embed-Batch: {metrics['embed_batch_size']}, "
                        f"Admission-Wartezeit: {metrics['admission_wait_ms']}ms"
                        if metrics
                        else ""
                    )
                    self._log(f"'{doc['title']}' indexiert ({chunk_count} Chunks{metric_suffix}).")
                else:
                    failed_files += 1
                # O-075: parsed_files/progress hier setzen, nicht beim
                # Einreihen (siehe fetch_documents()) -- das bildet ab,
                # wie viele Dateien wirklich fertig sind, statt nur
                # eingelesen, und friert dadurch nicht ein, während im
                # Hintergrund noch an den letzten (oft langsamen)
                # Dateien gearbeitet wird.
                self.source.parsed_files = processed
                self._update_progress(
                    processed,
                    self.source.total_files,
                    f"{processed} von {self.source.total_files} Dateien fertig",
                )

            async def drain_finished():
                # Schon fertige Tasks sofort verbuchen, nicht erst ab 50 offenen:
                # sonst zeigt ein Repo mit weniger Dateien bis zum Ende keinen
                # Fortschritt, und große COBOL-Dateien halten alle Ergebnisse zurück.
                nonlocal pending_tasks
                finished = {t for t in pending_tasks if t.done()}
                pending_tasks -= finished
                for t in finished:
                    await finish(t)

            async for task in doc_producer():
                pending_tasks.add(task)
                await drain_finished()

                if len(pending_tasks) >= 50:
                    done, pending_tasks = await asyncio.wait(
                        pending_tasks, return_when=asyncio.FIRST_COMPLETED
                    )
                    for t in done:
                        await finish(t)

            while pending_tasks:
                done, pending_tasks = await asyncio.wait(
                    pending_tasks, timeout=30, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done:
                    await finish(t)

            if failed_files:
                await asyncio.to_thread(resolve_global_edges, self.db, self.source_id)
            else:
                await finalize_source(self, resolve_global_edges, _analysis_dependency_paths)
            file_edges = await asyncio.to_thread(
                refresh_code_file_edges, self.db, self.source.project_id
            )
            if file_edges is not None:
                self._log(f"Graph-Übersicht: {file_edges} Dateikante(n) im Grundgerüst berechnet.")
            self.source.repo_stats = await asyncio.to_thread(
                compute_worktree_stats, git_utils.worktree_path(REPOS_ROOT, self.source_id)
            )

            # sync_cursor erst nach erfolgreichem Durchlauf vorrücken, damit ein
            # Abbruch den nächsten Sync exakt denselben Diff neu berechnen lässt
            # (der Resume-Check in fetch_documents() überspringt dann alles
            # bereits persistierte).
            if self._new_commit and not failed_files:
                self.source.sync_cursor = {"last_commit": self._new_commit}
            if not failed_files:
                self.source.indexed_at = self._sync_start_time

            self.source.last_synced_at = self._sync_start_time
            self.source.sync_status = "error" if failed_files else "completed"
            self.source.error_kind = SOURCE_CONTENT if failed_files else None
            self.source.last_error = (
                f"{failed_files} Datei(en) konnten nicht indexiert werden."
                if failed_files
                else None
            )
            self.source.parse_finished_at = datetime.now(timezone.utc)
            self.source.progress = 100
            self.source.progress_message = (
                self.source.last_error or "Synchronisierung abgeschlossen"
            )
            if self.has_changes and had_previous_sync and not failed_files:
                escalated = mark_source_insights_outdated(self.db, self.source)
                if escalated:
                    self._log(
                        f"{escalated} Erkenntnis(se) wegen Quellenänderung zur Prüfung markiert."
                    )
            self.db.commit()
            self._log(
                f"Sync abgeschlossen — {processed} Dokument(e), {total_chunks} Chunks gesamt."
            )

        except Exception as e:
            error_msg = str(e)
            self._log(f"Kritischer Fehler beim Sync: {error_msg}")
            if self.source:
                self.source.sync_status = "error"
                self.source.last_error = error_msg
                self.source.error_kind = classify_exception(e)
                self.db.commit()
        finally:
            # Noch wartende Dateien dürfen nach dem Abbruch nicht weiter in die geschlossene Session
            # schreiben.
            for task in pending_tasks:
                task.cancel()
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
            if self._parse_pool is not None:
                self._parse_pool.shutdown(wait=False, cancel_futures=True)
                self._parse_pool = None
            self._flush_log(final=True)
            self.db.close()
            lock.release()
