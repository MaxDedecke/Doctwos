"""Shared registry for source structure parsers used by Git ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol

from assembler.parse import parse_assembler_file
from bms.parse import parse_bms_file
from cobol.parse import parse_copybook, parse_program
from cobol.prepare import prepare_copybook_index
from core.analysis_fingerprint import COBOL_PARSER_VERSION
from core.analysis_fingerprint import grammar_fingerprint as cobol_grammar_fingerprint
from core.model import ParseResult
from java.fingerprint import grammar_fingerprint as java_grammar_fingerprint
from java.parse import parse_java_file
from jcl.parse import parse_jcl_file
from maven.parse import parse_maven_pom
from markup.parse import parse_xml_document
from markup.jsp_html import parse_jsp_or_html
from resources.asciidoc import parse_asciidoc_file
from resources.asciidoc_prepare import prepare_asciidoc_source, configuration_fingerprint
from resources.configuration import parse_configuration
from resources.groovy import parse_groovy_file
from resources.javascript import parse_javascript_file
from resources.csd import parse_csd_file
from resources.properties import parse_properties_file
from resources.sqlscript import parse_sql_file
from scheduler.parse import parse_scheduler_file
from shell.parse import parse_shell_file
from utm.kdcdef import parse_kdcdef_file
from xslt.parse import parse_xslt_file


class StructureParser(Protocol):
    def __call__(
        self, text: str, path: str, *, prepared_source: Any = None, **kwargs: Any
    ) -> ParseResult: ...


PrepareSourceHook = Callable[[str, dict[str, set[str]], dict[str, Any]], Any]
GrammarFingerprint = Callable[[], str]


@dataclass(frozen=True)
class ParserEntry:
    parse: StructureParser
    prepare_source: PrepareSourceHook | None = None
    root_entity_types: tuple[str, ...] = ()
    parser_version: str = "1"
    grammar_fingerprint: GrammarFingerprint | None = None


def _parse_cobol(
    text: str, path: str, *, prepared_source: Any = None, **kwargs: Any
) -> ParseResult:
    """Adapt the COBOL parser's historical ``copybook_index`` argument."""
    return parse_program(text, path, copybook_index=prepared_source, **kwargs)


def _parse_copybook(
    text: str, path: str, *, prepared_source: Any = None, **kwargs: Any
) -> ParseResult:
    return parse_copybook(text, path, copybook_index=prepared_source, **kwargs)


def _parse_java(text: str, path: str, *, prepared_source: Any = None, **kwargs: Any) -> ParseResult:
    """Adapt the generic registry schema to Java's source-only parser."""
    return parse_java_file(
        text,
        path,
        max_diagnostics=kwargs.get("max_diagnostics", 50),
    )


STRUCTURE_PARSERS: dict[str, ParserEntry] = {
    "configuration": ParserEntry(
        parse=parse_configuration,
        root_entity_types=("configuration_file",),
        parser_version="configuration-structure-1",
    ),
    "jcl": ParserEntry(
        parse=parse_jcl_file,
        root_entity_types=("jcl_file",),
        parser_version="jcl-structure-7",
    ),
    "cobol": ParserEntry(
        parse=_parse_cobol,
        prepare_source=prepare_copybook_index,
        root_entity_types=("program",),
        parser_version=f"cobol-structure-{COBOL_PARSER_VERSION}",
        grammar_fingerprint=cobol_grammar_fingerprint,
    ),
    "copybook": ParserEntry(
        parse=_parse_copybook,
        prepare_source=prepare_copybook_index,
        root_entity_types=("copybook",),
        parser_version=f"cobol-structure-{COBOL_PARSER_VERSION}",
        grammar_fingerprint=cobol_grammar_fingerprint,
    ),
    "java": ParserEntry(
        parse=_parse_java,
        root_entity_types=("compilation_unit",),
        parser_version="java-structure-19",
        grammar_fingerprint=java_grammar_fingerprint,
    ),
    "maven": ParserEntry(
        parse=parse_maven_pom,
        root_entity_types=("maven_project",),
        parser_version="maven-structure-2",
    ),
    "xslt": ParserEntry(
        parse=parse_xslt_file,
        root_entity_types=("xslt_stylesheet",),
        parser_version="xslt-structure-1",
    ),
    # XML gets a deliberately small document-root parser so XSLT's static
    # READS_XML relationships can point at a navigable entity.  Vocabulary-
    # specific semantics remain the responsibility of future parsers.
    "xml": ParserEntry(
        parse=parse_xml_document,
        root_entity_types=("xml_document",),
        parser_version="xml-schemas-5",
    ),
    "html": ParserEntry(
        parse=parse_jsp_or_html,
        root_entity_types=("html_document",),
        parser_version="html-structure-3",
    ),
    "jsp": ParserEntry(
        parse=parse_jsp_or_html, root_entity_types=("jsp_page",), parser_version="jsp-structure-3"
    ),
    "csd": ParserEntry(
        parse=parse_csd_file,
        root_entity_types=("csd_file",),
        parser_version="csd-structure-1",
    ),
    "kdcdef": ParserEntry(
        parse=parse_kdcdef_file,
        root_entity_types=("kdcdef_file",),
        parser_version="kdcdef-structure-1",
    ),
    "bms": ParserEntry(
        parse=parse_bms_file,
        root_entity_types=("bms_mapset",),
        parser_version="bms-structure-2",
    ),
    "assembler": ParserEntry(
        parse=parse_assembler_file,
        root_entity_types=("asm_source",),
        parser_version="assembler-structure-1",
    ),
    "properties": ParserEntry(
        parse=parse_properties_file,
        root_entity_types=("properties_file",),
        parser_version="properties-structure-1",
    ),
    "groovy": ParserEntry(
        parse=parse_groovy_file,
        root_entity_types=("groovy_file",),
        parser_version="groovy-structure-1",
    ),
    "javascript": ParserEntry(
        parse=parse_javascript_file,
        root_entity_types=("javascript_file",),
        parser_version="javascript-structure-1",
    ),
    "sql": ParserEntry(
        parse=parse_sql_file,
        root_entity_types=("sql_script",),
        parser_version="sql-structure-2",
    ),
    "scheduler": ParserEntry(
        parse=parse_scheduler_file,
        root_entity_types=("sched_export",),
        parser_version="scheduler-structure-1",
    ),
    "asciidoc": ParserEntry(
        parse=parse_asciidoc_file,
        prepare_source=prepare_asciidoc_source,
        root_entity_types=("asciidoc_document",),
        parser_version="asciidoc-structure-2",
        grammar_fingerprint=configuration_fingerprint,
    ),
    "shell": ParserEntry(
        parse=parse_shell_file,
        root_entity_types=("shell_script",),
        parser_version="shell-structure-3",
    ),
}
