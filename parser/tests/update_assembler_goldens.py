"""Regenerate the checked-in assembler ParseResult snapshots (entities and edges)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PARSER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PARSER_DIR))

from assembler.parse import parse_assembler_file  # noqa: E402
from core.model import ParseResult  # noqa: E402

CORPUS = Path(__file__).resolve().parent / "assembler_corpus"
FIXTURE_ROOT = CORPUS / "fixtures"
GOLDEN_ROOT = CORPUS / "golden"
SUFFIXES = (".asm", ".mac")


def fixtures() -> list[Path]:
    return sorted(p for p in FIXTURE_ROOT.rglob("*") if p.suffix.lower() in SUFFIXES)


def parse(fixture: Path) -> ParseResult:
    relative = fixture.relative_to(FIXTURE_ROOT).as_posix()
    return parse_assembler_file(fixture.read_text(encoding="utf-8"), relative)


def snapshot(result: ParseResult) -> dict:
    return {
        "errors": result.errors,
        "entities": [
            {
                "type": entity.type,
                "name": entity.name,
                "qualified_name": entity.qualified_name,
                "parent_qualified_name": entity.parent_qualified_name,
                "start_line": entity.start_line,
                "end_line": entity.end_line,
                "meta": entity.meta,
            }
            for entity in result.entities
        ],
        "edges": [
            {
                "type": edge.type,
                "src": edge.src_name,
                "dst": edge.dst_name,
                "resolution": edge.resolution,
                "lines": [edge.src_start_line, edge.src_end_line],
                "meta": edge.meta,
            }
            for edge in result.edges
        ],
    }


def golden_path(fixture: Path) -> Path:
    return GOLDEN_ROOT / fixture.relative_to(FIXTURE_ROOT).with_suffix(fixture.suffix + ".json")


def main() -> None:
    for fixture in fixtures():
        target = golden_path(fixture)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(snapshot(parse(fixture)), indent=2, ensure_ascii=False)
        target.write_text(payload + "\n", encoding="utf-8")
        print(target.relative_to(CORPUS))


if __name__ == "__main__":
    main()
