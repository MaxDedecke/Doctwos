"""Kürzen des Belegpakets: die antwortenden Bausteine überleben, die Hauptquelle bleibt fortsetzbar."""

import json

from services.evidence_fit import fit_evidence


def _pack():
    """Nachgebaut nach Eval-Fall E-J6 (AbstractConsoleITCase): großer Klassentext, Importe, Nutzer, eine Ressource."""
    return [
        {
            "symbol": "AbstractConsoleITCase",
            "source": {
                "start_line": 1,
                "end_line": 103,
                "text": "\n".join(
                    f'{n}: protected static final String SETTING_{n} = props.getProperty("key.{n}");'
                    for n in range(1, 104)
                ),
                "truncated": False,
                "next_start_line": None,
            },
            "used_by": [
                {"unit": f"Console{n}ITCase", "cite": f"fit/Console{n}ITCase.java:{n}"}
                for n in range(8)
            ],
            "includes": {
                "resolved": [
                    {
                        "name": f"org.apache.syncope.Type{n}",
                        "kind": "imports",
                        "cite": f"A.java:{n}",
                    }
                    for n in range(6)
                ],
                "external": [
                    {"name": f"org.junit.Lib{n}", "category": "library", "cite": f"A.java:{n + 6}"}
                    for n in range(8)
                ],
                "unresolved": [],
            },
            "shared_files": {
                "files": [
                    {
                        "file": "fit/core-reference/src/test/resources/test.properties",
                        "users": [
                            {"unit": unit, "access": "use", "cite": f"{unit}.java:140"}
                            for unit in (
                                "AbstractConsoleITCase",
                                "AbstractEnduserITCase",
                                "AbstractITCase",
                                "AbstractUIITCase",
                            )
                        ],
                    }
                ]
            },
        }
    ]


def test_the_primary_source_shrinks_before_the_answering_blocks_are_cut():
    pack = _pack()
    fit_evidence(pack, 5200)

    entry = pack[0]
    assert len(json.dumps(pack, ensure_ascii=False)) <= 5200
    users = entry["shared_files"]["files"][0]["users"]
    assert "AbstractEnduserITCase" in {u["unit"] for u in users}
    assert len(entry["includes"]["resolved"]) == 6 and len(entry["includes"]["external"]) == 8
    source = entry["source"]
    assert source["truncated"] and source["next_start_line"] == source["end_line"] + 1
    assert source["text"].splitlines()[-1].startswith(f"{source['end_line']}:")
    assert len(source["text"].splitlines()) >= 30


def test_a_very_tight_budget_keeps_the_shared_file_and_a_readable_start():
    pack = _pack()
    fit_evidence(pack, 3000)

    entry = pack[0]
    assert "used_by" not in entry
    assert entry["shared_files"]["files"][0]["file"].endswith("test.properties")
    assert entry["includes"]["truncated"] and len(entry["includes"]["external"]) <= 6
    assert len(entry["source"]["text"].splitlines()) >= 12
