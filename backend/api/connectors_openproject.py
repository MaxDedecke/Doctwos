"""OpenProject: Verbindungstest, Projektliste und Prüfung beim Anlegen einer Quelle."""

from __future__ import annotations

import httpx
from fastapi import HTTPException

from codena_models.openproject import API_PATH, TOKEN_USER, openproject_base_url

_PAGE_SIZE = 100
_MAX_PROJECTS = 2000


def _api(url: str | None) -> str:
    try:
        return f"{openproject_base_url(url)}{API_PATH}"
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def test_connection(client: httpx.AsyncClient, url: str | None, token: str) -> dict:
    response = await client.get(f"{_api(url)}/users/me", auth=(TOKEN_USER, token))
    if response.status_code == 200:
        name = response.json().get("name") or "unbekannt"
        return {"success": True, "message": f"Verbindung zu OpenProject als {name} hergestellt."}
    if response.status_code in (401, 403):
        return {
            "success": False,
            "message": "OpenProject hat die Anmeldung abgelehnt. Prüfe das API-Token.",
        }
    return {
        "success": False,
        "message": f"OpenProject-Fehler ({response.status_code}): {response.text[:300]}",
    }


async def list_projects(client: httpx.AsyncClient, url: str | None, token: str) -> list[dict]:
    """Aktive Projekte, die das Token sieht; ``offset`` zählt bei OpenProject Seiten, ab 1."""
    projects: list[dict] = []
    page, count = 1, 0
    while len(projects) < _MAX_PROJECTS:
        response = await client.get(
            f"{_api(url)}/projects",
            auth=(TOKEN_USER, token),
            params={"pageSize": _PAGE_SIZE, "offset": page},
        )
        if response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"OpenProject hat die Projektliste abgelehnt (HTTP {response.status_code}).",
            )
        body = response.json()
        items = (body.get("_embedded") or {}).get("elements") or []
        projects += [
            {"key": str(item["id"]), "name": item.get("name") or str(item["id"])}
            for item in items
            if item.get("active", True)
        ]
        count += len(items)
        if not items or count >= int(body.get("total") or 0):
            break
        page += 1
    return projects


def validate_source(source) -> None:
    """Normalisiert Adresse und Anmeldung einer neuen Quelle oder lehnt sie ab."""
    try:
        source.url = openproject_base_url(source.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not source.token:
        raise HTTPException(status_code=400, detail="OpenProject-API-Token ist erforderlich.")
    ids = source.spaces.get("ids", []) if isinstance(source.spaces, dict) else source.spaces
    if (
        not isinstance(ids, list)
        or not ids
        or any(not str(value).strip() or str(value).strip().upper() == "ALL" for value in ids)
    ):
        raise HTTPException(
            status_code=400,
            detail="Wähle die OpenProject-Projekte ausdrücklich aus (ID oder Kennung).",
        )
    # Basic Auth: Webansicht und Bilder nutzen damit denselben Weg wie jede Quelle mit Benutzername.
    source.username = TOKEN_USER
