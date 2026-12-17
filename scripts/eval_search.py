#!/usr/bin/env python3
"""Prüft die versionierten Such-Erwartungen (O-277) gegen eine laufende Codena-Instanz über MCP.

    CODENA_MCP_TOKEN=codena_mcp_... python3 scripts/eval_search.py [--url http://localhost:8000/mcp]

Exit-Code 1, sobald eine Erwartung verfehlt wird. Ein Treffer zählt, wenn Qualified Name und Datei
innerhalb der ersten `top` Ergebnisse stehen; Negativfälle müssen leer bleiben.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import requests

CASES = Path(__file__).resolve().parent.parent / "backend" / "tests" / "fixtures" / "eval_search_cases.json"


class Mcp:
    def __init__(self, url: str, token: str):
        self.url = url
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        response, _ = self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "eval-search", "version": "1"}})
        self.session = response.headers.get("mcp-session-id")
        requests.post(self.url, headers=self._headers(), json={"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=30)

    def _headers(self):
        return {**self.headers, **({"mcp-session-id": self.session} if getattr(self, "session", None) else {})}

    def _rpc(self, method, params, request_id=1):
        response = requests.post(self.url, headers=self._headers(), json={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}, timeout=120)
        response.raise_for_status()
        body = response.text
        if body.startswith("event"):
            body = next(line[5:] for line in body.splitlines() if line.startswith("data:"))
        return response, json.loads(body)

    def call(self, name, arguments):
        _, payload = self._rpc("tools/call", {"name": name, "arguments": arguments}, 2)
        result = payload.get("result") or {}
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        text = next((item.get("text") for item in result.get("content", []) if item.get("text")), "")
        try:
            return json.loads(text)
        except ValueError:
            return {"error": text}


def evaluate(case, response):
    expect = case["expect"]
    if "error" in response:
        return False, f"Fehler: {str(response['error'])[:120]}"
    rows = list(response.get("results") or response.get("candidates") or [])
    # research_project mit mehreren Symbolen: die Auflösung je Symbol steht in `matches`.
    for match in response.get("matches") or []:
        rows.extend(item for item in match.get("candidates") or [] if item not in rows)
    if "resolution" in expect and response.get("resolution") != expect["resolution"]:
        return False, f"resolution={response.get('resolution')!r}, erwartet {expect['resolution']!r}"
    if expect.get("empty"):
        return (not rows), f"{len(rows)} Treffer, erwartet 0" if rows else "leer"
    passage = expect.get("passage")
    if passage:
        for rank, row in enumerate(rows[: passage["top"]], start=1):
            if row.get("file_path") == passage["file"] and passage["contains"] in (row.get("content") or ""):
                return True, f"Rang {rank}"
        return False, f"Passage {passage['contains']!r} in {passage['file']} nicht in den ersten {passage['top']} Treffern"
    if "absent" in expect:
        found = [row.get("file_path") for row in rows if expect["absent"].lower() in (row.get("content") or "").lower()]
        return (not found), f"{expect['absent']!r} fälschlich belegt in {found}" if found else f"{expect['absent']!r} nirgends belegt"
    hit = expect.get("hit")
    if hit:
        for rank, row in enumerate(rows[: hit["top"]], start=1):
            location = row.get("location") or row.get("file_path") or ""
            if row.get("qualified_name") == hit["qualified_name"] and location.startswith(hit["file"]):
                return True, f"Rang {rank}"
        return False, f"{hit['qualified_name']} nicht in den ersten {hit['top']} Treffern"
    return True, "ok"


def resolve_entity(client, project_id, name):
    response = client.call("research_project", {"project_id": project_id, "query": name})
    candidates = response.get("candidates") or []
    exact = [item for item in candidates if item.get("qualified_name") == name]
    return (exact or candidates)[0]["id"] if (exact or candidates) else None


def evaluate_evidence(client, project_id, fact):
    """Bausteine des Beweispakets (answer_context): Einbindungen, Kontrollfluss, Datenherkunft; je Sprache dasselbe."""
    pack = client.call("answer_context", {"project_id": project_id, "symbols": fact["symbols"], "topic": fact["topic"]})
    if "error" in pack:
        return False, f"Fehler: {str(pack['error'])[:100]}"
    entries = pack.get("evidence") or []
    block, expect = fact["block"], fact["expect"]
    if block == "documents":
        # Dokumentstellen hängen am Paket, nicht an einer Einheit (E-31).
        passages = (pack.get("documents") or {}).get("passages") or []
        if expect.get("absent"):
            return not passages, f"{len(passages)} Dokumentstellen" + (f" ({passages[0]['cite']})" if passages else "")
        hit = next((p for p in passages if p["cite"].startswith(expect["cite"])), None)
        return hit is not None, hit["cite"] if hit else f"{expect['cite']} fehlt ({[p['cite'] for p in passages][:4]})"
    if not entries or block not in entries[0]:
        return False, f"Baustein {block!r} fehlt im Paket"
    data = entries[0][block]
    if block == "includes":
        item = next((x for x in data.get(expect["group"], []) if x["name"].endswith(expect["name"])), None)
        if item is None:
            return False, f"{expect['name']} nicht in {expect['group']}"
        ok = item.get("line") == expect["line"] if "line" in expect else True
        return ok, f"{item['kind']} {item['name'].rsplit('.', 1)[-1]} Zeile {item['line']} ({expect['group']})"
    if block == "control_flow":
        for flow in data["flow"]:
            if not flow["routine"].endswith(expect["routine"]):
                continue
            step = next((c for c in flow["calls"] if c["to"] == expect["to"] and c["line"] == expect["line"]), None)
            if step is None:
                continue
            if "then" in expect and not any(t["to"] == expect["then"] for t in step.get("then", [])):
                return False, f"{expect['to']}: Folgeschritt {expect['then']} fehlt"
            return step["status"] == expect.get("status", "resolved"), f"{expect['to']} Zeile {step['line']} {step['status']}"
        return False, f"{expect['routine']} -> {expect['to']} Zeile {expect['line']} fehlt"
    if block == "data_origin":
        for step in data:
            if step["cite"].endswith(expect["cite"]) and (expect.get("operation") is None or step["operation"] == expect["operation"]):
                return True, f"{step['operation']} {step['cite'].rsplit('/', 1)[-1]}"
        return False, f"Schritt {expect['cite']} fehlt ({[x['cite'].rsplit('/', 1)[-1] for x in data][:5]})"
    if block == "shared_files":
        for item in data.get("files", []):
            if not item["file"].endswith(expect["file"]):
                continue
            users = {user["unit"]: user for user in item["users"]}
            other = users.get(expect["unit"])
            if other is None:
                return False, f"{expect['unit']} fehlt bei {item['file']} ({sorted(users)[:5]})"
            ok = other["access"] == expect["access"] and other["cite"].endswith(expect["cite"])
            return ok, f"{other['unit']} {other['access']} {other['cite'].rsplit('/', 1)[-1]}"
        return False, f"{expect['file']} fehlt ({[x['file'] for x in data.get('files', [])][:4]})"
    if block == "database":
        return _evaluate_database(data, expect)
    if block == "schedule":
        return _evaluate_schedule(data, expect)
    return False, f"unbekannter Baustein {block!r}"


def _evaluate_schedule(data, expect):
    """Scheduler-Job (direkt oder über das Programm unter ``scheduled_as``): Fundstelle, Vorgänger, Nachfolger."""
    jobs = data.get("scheduled_as") or [data]
    job = next((item for item in jobs if item.get("job") == expect["job"]), None)
    if job is None:
        return False, f"Job {expect['job']} fehlt ({[item.get('job') for item in jobs][:5]}; {data.get('unknown', '')})"
    if not (job.get("defined_at") or "").endswith(expect["cite"]):
        return False, f"Fundstelle {job.get('defined_at')!r}, erwartet {expect['cite']}"
    for key, group in (("after", job.get("after") or []), ("before", job.get("before") or [])):
        if key in expect and expect[key] not in {item.get("job") for item in group}:
            return False, f"{key}: {expect[key]} fehlt ({[item.get('job') for item in group][:5]})"
    if "stops" in expect and expect["stops"] not in {item.get("job") for item in (job.get("if_it_fails") or {}).get("stops", [])}:
        return False, f"Abbruch: {expect['stops']} fehlt"
    return True, f"{job['job']} {job['defined_at'].rsplit('/', 1)[-1]}"


def _evaluate_database(data, expect):
    """Spalte (writes/reads mit unit) oder Einheit (tables[].writes/reads/mapped mit table und column)."""
    if "defined_at" in expect and not (data.get("defined_at") or "").endswith(expect["defined_at"]):
        return False, f"Definition {data.get('defined_at')!r}, erwartet {expect['defined_at']}"
    group = expect["group"]
    if "unit" in expect:
        items = [item for item in data.get(group, []) if item["unit"].endswith(expect["unit"])]
    else:
        items = [
            item
            for table in data.get("tables", [])
            if table["table"].rsplit(".", 1)[-1] == expect["table"]
            for item in table.get(group, [])
            if item["column"] == expect["column"]
        ]
    hit = next((item for item in items if item["cite"].endswith(expect["cite"])), None)
    if hit is None:
        return False, f"{group}: {expect['cite']} fehlt ({[item['cite'].rsplit('/', 1)[-1] for item in items][:5]})"
    return True, f"{group} {hit['cite'].rsplit('/', 1)[-1]}"


def evaluate_fact(client, project_id, fact):
    if fact["kind"] == "evidence":
        return evaluate_evidence(client, project_id, fact)
    if fact["kind"] == "search":
        arguments = {"project_id": project_id, "query": fact["query"], "limit": 10}
        return evaluate(fact, client.call(fact["tool"], arguments))
    if fact["kind"] == "source_line":
        low, high = max(1, fact["line"] - 1), fact["line"] + 1
        response = client.call("explain_symbol", {"project_id": project_id, "symbol": fact["symbol"], "start_line": low, "end_line": high})
        text = (response.get("source") or {}).get("text", "") if isinstance(response, dict) else ""
        wanted = [row for row in text.splitlines() if row.startswith(f"{fact['line']}:")]
        if not wanted:
            return False, f"Zeile {fact['line']} nicht geliefert ({str(response.get('error', ''))[:80] if isinstance(response, dict) else ''})"
        return fact["contains"] in wanted[0], wanted[0].strip()[:100]
    if fact["kind"] in {"annotation", "return_expression"}:
        response = client.call("get_code_entity", {"project_id": project_id, "symbol": fact["symbol"]})
        analysis = response.get("analysis") if isinstance(response, dict) else None
        if not analysis:
            return False, f"keine Analyse ({str(response.get('error', ''))[:80] if isinstance(response, dict) else ''})"
        expect = fact["expect"]
        if fact["kind"] == "annotation":
            for item in analysis.get("annotation_details", []):
                if item["name"] == expect["annotation"] and expect["contains"] in json.dumps(item["values"]):
                    return True, item["source"][:100]
            return False, f"@{expect['annotation']} mit {expect['contains']!r} nicht belegt"
        expressions = [item["expression"] for item in analysis.get("return_expressions", [])]
        return expect["contains"] in expressions, "; ".join(expressions)[:100]
    entity_id = resolve_entity(client, project_id, fact["entity"])
    if entity_id is None:
        return False, f"Entity {fact['entity']!r} nicht aufgelöst"
    expect, arguments = fact["expect"], {
        "project_id": project_id, "entity_id": entity_id, "hops": fact["hops"], "direction": fact["direction"],
        "scope": fact["scope"], "page_size": 15,
    }
    for _ in range(8):  # Seiten über den Cursor, bis die Kante gefunden oder der Fluss erschöpft ist
        flow = client.call("get_call_flow", arguments)
        if "error" in flow:
            return False, f"Fehler: {str(flow['error'])[:100]}"
        nodes = {node["id"]: node.get("qualified_name") for node in flow.get("nodes", [])}
        for edge in flow.get("edges", []):
            if edge["type"] == expect["type"] and edge["target_name"] == expect["target_name"]:
                if "target_qualified_name" in expect and nodes.get(edge.get("target")) != expect["target_qualified_name"]:
                    continue
                if "arguments" in expect:
                    given = (edge.get("resolution_evidence") or {}).get("argument_expressions")
                    if given != expect["arguments"]:
                        return False, f"Argumente {given}"
                return edge["resolution"] == expect["resolution"], f"{edge['type']} {edge['target_name']} {edge['resolution']}"
        if not flow.get("next_cursor"):
            break
        arguments["cursor"] = flow["next_cursor"]
    return False, f"Kante {expect['type']} {expect['target_name']} nicht im Fluss"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("CODENA_MCP_URL", "http://localhost:8000/mcp"))
    args = parser.parse_args()
    token = os.environ.get("CODENA_MCP_TOKEN")
    if not token:
        sys.exit("CODENA_MCP_TOKEN fehlt")
    catalogue = json.loads(CASES.read_text(encoding="utf-8"))
    client = Mcp(args.url, token)
    visible = client.call("list_visible_projects", {}).get("projects", [])
    project_ids = {item["name"]: item["id"] for item in visible}
    failed = 0
    for case in catalogue["cases"]:
        name = catalogue["projects"][case["project"]]["name"]
        if name not in project_ids:
            print(f"SKIP {case['id']}: Projekt {name!r} nicht sichtbar")
            continue
        arguments = {"project_id": project_ids[name], "query": case["query"]}
        if case["tool"] == "search_code":
            arguments["limit"] = 10
        elif case["tool"] == "search_knowledge":
            arguments["limit"] = 5
        ok, detail = evaluate(case, client.call(case["tool"], arguments))
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} {case['id']} [{case['kind']}] {case['query']!r}: {detail}")
    total = len(catalogue["cases"])
    for fact in catalogue.get("facts", []):
        name = catalogue["projects"][fact["project"]]["name"]
        if name not in project_ids:
            print(f"SKIP {fact['id']}: Projekt {name!r} nicht sichtbar")
            continue
        total += 1
        ok, detail = evaluate_fact(client, project_ids[name], fact)
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} {fact['id']} [{fact['kind']}] {fact.get('case', '')}: {detail}")
    print(f"{total - failed} bestanden, {failed} verfehlt")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
