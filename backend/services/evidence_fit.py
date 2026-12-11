"""Belegpaket auf das Zeichenbudget kürzen, ohne die Hauptquelle und die antwortenden Bausteine zuerst zu opfern."""

import json
import re


def _shrink_largest_source(entry: dict) -> bool:
    """Cut the last fifth of the longest expanded/helper/chain source (whole lines, at least 4 kept)."""
    parts = [
        p
        for key in ("expanded", "helper_methods", "callee_chain")
        for p in entry.get(key) or []
        if (p.get("source") or {}).get("text")
    ]
    if not parts:
        return False
    target = max(parts, key=lambda p: len(p["source"]["text"]))
    lines = target["source"]["text"].splitlines()
    if len(lines) <= 4:
        return False
    keep = max(4, int(len(lines) * 0.8))
    target["source"]["text"] = "\n".join(lines[:keep])
    target["source"]["truncated"] = True
    return True


def _shrink_primary_source(entry: dict, floor: int) -> bool:
    """Cut the last fifth of the unit's own source (at least ``floor`` lines kept); the rest stays readable from
    ``next_start_line``."""
    source = entry.get("source")
    if not isinstance(source, dict) or not source.get("text"):
        return False
    lines = source["text"].splitlines()
    if len(lines) <= floor:
        return False
    keep = max(floor, int(len(lines) * 0.8))
    source["text"] = "\n".join(lines[:keep])
    source["truncated"] = True
    last = re.match(r"\s*(\d+)", lines[keep - 1])
    if last:
        source["end_line"] = int(last.group(1))
        source["next_start_line"] = int(last.group(1)) + 1
    return True


def _cut_includes(entry: dict, keep: int) -> bool:
    block = entry.get("includes")
    if not block or not any(
        len(block.get(key) or []) > keep for key in ("resolved", "external", "unresolved")
    ):
        return False
    for key in ("resolved", "external", "unresolved"):
        del (block.get(key) or [])[keep:]
    block["truncated"] = True
    return True


def fit_evidence(evidence: list[dict], limit: int) -> None:
    """Shrink an evidence pack in steps until it fits.

    Order: redundant extras first (a control-flow block makes ``callees`` and ``callee_chain`` redundant), then lists,
    then the primary source down to 30 lines, and last of all the evidence blocks (includes, shared files, control
    flow, data origin, database) that answer the question directly. Whatever is still too large afterwards falls to the
    generic cut, which would drop whole blocks."""

    def size() -> int:
        return len(json.dumps(evidence, ensure_ascii=False))

    def trim_sites(entry: dict) -> bool:
        trimmed = False
        for site in entry.get("call_sites") or []:
            if isinstance(site, dict) and len(site.get("text") or "") > 700:
                site["text"] = site["text"][:700]
                trimmed = True
        return trimmed

    def trim_includes(entry: dict) -> bool:
        block = entry.get("includes")
        if not block or not any(
            len(block[key]) > 14 for key in ("resolved", "external", "unresolved")
        ):
            return False
        for key in ("resolved", "external", "unresolved"):
            del block[key][14:]
        block["truncated"] = True
        return True

    def trim_shared(entry: dict) -> bool:
        files = (entry.get("shared_files") or {}).get("files")
        if not files:
            return False
        for item in files:
            if len(item["users"]) > 4:
                item["more_users"] = item.get("more_users", 0) + len(item["users"]) - 4
                del item["users"][4:]
                return True
        if len(files) > 2:
            files.pop()
            return True
        return False

    def trim_database(entry: dict) -> bool:
        block = entry.get("database")
        if not isinstance(block, dict):
            return False
        for key, keep in (
            ("columns", 15),
            ("reads", 8),
            ("used_by", 8),
            ("writes", 10),
            ("mapped_by", 6),
            ("tables", 6),
            ("unresolved_columns", 5),
        ):
            items = block.get(key)
            if isinstance(items, list) and len(items) > keep:
                block[f"more_{key}"] = block.get(f"more_{key}", 0) + len(items) - keep
                del items[keep:]
                return True
        for table in block.get("tables") or []:
            for key in ("writes", "reads", "mapped"):
                items = table.get(key)
                if isinstance(items, list) and len(items) > 6:
                    del items[6:]
                    table["truncated"] = True
                    return True
        return False

    def trim_schedule(entry: dict) -> bool:
        block = entry.get("schedule")
        if not isinstance(block, dict):
            return False
        for item in [block, *(block.get("scheduled_as") or [])]:
            failure = item.get("if_it_fails")
            if isinstance(failure, dict) and len(failure.get("stops") or []) > 12:
                failure["more"] = True
                del failure["stops"][12:]
                return True
            for key, keep in (("jobs", 15), ("before", 8), ("after", 8), ("jcl_steps", 5)):
                items = item.get(key)
                if isinstance(items, list) and len(items) > keep:
                    item[f"more_{key}"] = item.get(f"more_{key}", 0) + len(items) - keep
                    del items[keep:]
                    return True
        scheduled = block.get("scheduled_as")
        if isinstance(scheduled, list) and len(scheduled) > 2:
            block["more"] = block.get("more", 0) + len(scheduled) - 2
            del scheduled[2:]
            return True
        return False

    def trim_flow(entry: dict) -> bool:
        flow = (entry.get("control_flow") or {}).get("flow")
        if not flow or len(flow) <= 6:
            return False
        flow.pop()
        return True

    steps = [
        lambda e: e.pop("other_matches", None),
        _shrink_largest_source,
        lambda e: e.get("control_flow") and (e.pop("callees", None) or e.pop("callee_chain", None)),
        trim_sites,
        lambda e: (
            e.__setitem__("data_access", e["data_access"][:6])
            if len(e.get("data_access") or []) > 6
            else None
        ),
        lambda e: (
            e.__setitem__("used_by", e["used_by"][:8]) if len(e.get("used_by") or []) > 8 else None
        ),
        lambda e: (
            e.__setitem__("callers", e["callers"][:3]) if len(e.get("callers") or []) > 3 else None
        ),
        lambda e: (
            e.__setitem__("callees", e["callees"][:6]) if len(e.get("callees") or []) > 6 else None
        ),
        lambda e: e.get("call_sites") and len(e["call_sites"]) > 1 and e["call_sites"].pop(),
        lambda e: e.pop("call_sites", None),
        lambda e: e.pop("data_access", None),
        lambda e: e.get("expanded") and len(e["expanded"]) > 1 and e["expanded"].pop(),
        lambda e: (
            e.get("helper_methods") and len(e["helper_methods"]) > 1 and e["helper_methods"].pop()
        ),
        lambda e: e.pop("helper_methods", None),
        lambda e: e.pop("callees", None),
        lambda e: e.pop("callee_chain", None),
        lambda e: e.get("data_origin") and len(e["data_origin"]) > 5 and e["data_origin"].pop(),
        lambda e: (
            e.__setitem__("used_by", e["used_by"][:3]) if len(e.get("used_by") or []) > 3 else None
        ),
        lambda e: _shrink_primary_source(e, 30),
        trim_database,
        trim_schedule,
        trim_shared,
        trim_includes,
        trim_flow,
        lambda e: e.pop("used_by", None),
        lambda e: _cut_includes(e, 6),
        lambda e: _shrink_primary_source(e, 12),
        lambda e: _cut_includes(e, 3),
    ]
    for step in steps:
        for entry in reversed(evidence):
            for _ in range(8):
                if size() <= limit:
                    return
                if not step(entry):
                    break
