"""
backend/api/connectors.py
==========================
Verbindungstest- und Repository-Browser-Endpoints für Git- und Wissensquellen-Connectoren.

Unterstützte Connector-Typen:
    Git:         "github", "bitbucket" (Cloud + Server/DC), "gitlab"
    Wissensbasis: "confluence", "jira", "gitlabissues", "asana", "openproject"

Bitbucket Cloud vs. Server/Data Center:
    Cloud  — kein url-Feld; API unter api.bitbucket.org/2.0
    Server — url-Feld gesetzt (z.B. https://bitbucket.example.com);
             REST API 1.0 unter {url}/rest/api/1.0
             Auth: Basic (username+password) oder Bearer (PAT)

Alle Endpoints sind zustandslos — die Zugangsdaten kommen im Request-Body
und werden nicht persistiert (das übernimmt /knowledge-sources bzw. /repositories).

Sicherheitshinweis:
    Der Token-Validator prüft auf kyrillische Lookalike-Zeichen (U+0441 ≈ 'c'),
    da Copy-Paste-Fehler aus PDFs oder Slack dort häufig auftreten.
"""

import os
from urllib.parse import quote_plus

import httpx
from fastapi import APIRouter, HTTPException

from api import connectors_openproject as openproject
from api.schemas import ConnectorBranchesRequest, ConnectorReposRequest, ConnectorTestRequest
from api.gitlab import gitlab_base, gitlab_pages
from codena_models.asana import API_PATH as ASANA_API_PATH, asana_base_url

router = APIRouter(prefix="/connectors", tags=["connectors"])

_USER_AGENT = "Codena-AI-Backend"

# Reihenfolge: Server/Data Center zuerst, dann Cloud (dort liegt die API unter /wiki).
_CONFLUENCE_API_ROOTS = (("/rest/api", "Server/Data Center"), ("/wiki/rest/api", "Cloud"))

# Kyrillisches 'с' (U+0441) wird oft fälschlich statt lateinischem 'c' eingefügt (Copy-Paste aus PDFs)
_CYRILLIC_C = 0x0441


def _bitbucket_server_auth(username: str | None, token: str | None, base_headers: dict):
    """Returns (auth, headers) for Bitbucket Server.

    PAT (Personal Access Token) → Bearer header, no Basic Auth.
    username + password → Basic Auth tuple.
    """
    headers = dict(base_headers)
    if username:
        return (username, token), headers
    headers["Authorization"] = f"Bearer {token}"
    return None, headers


def _pick_https_clone(item: dict) -> str:
    """Picks the HTTPS clone URL from a Bitbucket API repo item (Cloud and Server share this shape)."""
    for link in item.get("links", {}).get("clone", []):
        if link.get("name") == "https" or link.get("href", "").startswith("https://"):
            return link["href"]
    clones = item.get("links", {}).get("clone", [])
    return clones[0]["href"] if clones else ""


def _default_branch_first(branches: list[str], default_branch: str | None) -> list[str]:
    """Keep the provider's default branch first while preserving API order."""
    if not default_branch:
        return branches
    if default_branch not in branches:
        return [default_branch, *branches]
    return [default_branch, *(branch for branch in branches if branch != default_branch)]


def _http_verify(verify_ssl: bool = True):
    """TLS-Prüfung für ausgehende Verbindungstests: Opt-out, Worker-weites CA-Bundle oder Standard."""
    if not verify_ssl:
        return False
    bundle = os.getenv("CUSTOM_CA_BUNDLE")
    if bundle and os.path.isfile(bundle):
        return bundle
    return True


def source_http_verify(spaces) -> bool | str:
    """TLS-Prüfung für Aufrufe, die eine gespeicherte Wissensquelle nutzen (Regeln wie parser/connectors/tls.py)."""
    config = spaces if isinstance(spaces, dict) else {}
    if config.get("ca_bundle"):
        return config["ca_bundle"]
    return _http_verify(config.get("verify_ssl") is not False)


def _atlassian_auth(username: str | None, token: str):
    """Basic Auth mit Benutzername (Cloud-API-Token, Server-Passwort), sonst Personal Access Token als Bearer."""
    if username:
        return (username, token), {}
    return None, {"Authorization": f"Bearer {token}"}


def _tls_hint(error: Exception) -> str:
    text = str(error)
    if "CERTIFICATE_VERIFY_FAILED" in text or "certificate verify failed" in text.lower():
        return (
            " Das Zertifikat des Servers wird nicht als vertrauenswürdig erkannt. Hinterlege die interne CA "
            "(Umgebungsvariable CUSTOM_CA_BUNDLE, siehe docs/DEPLOYMENT.md) oder deaktiviere die "
            "Zertifikatsprüfung ausdrücklich nur für Tests."
        )
    return ""


def _check_ascii(value: str | None, field_name: str) -> dict | None:
    """Gibt einen Fehler-Response zurück wenn value Nicht-ASCII-Zeichen enthält, sonst None."""
    if not value:
        return None
    if any(ord(c) > 127 for c in value):
        if any(ord(c) == _CYRILLIC_C for c in value):
            return {
                "success": False,
                "message": f"Fehler: {field_name} enthält ein kyrillisches 'с' (U+0441) statt eines normalen lateinischen 'c'. Bitte überprüfe deine Eingabe auf Kopierfehler.",
            }
        return {
            "success": False,
            "message": f"Fehler: {field_name} enthält ungültige Nicht-ASCII-Zeichen.",
        }
    return None


@router.post("/confluence/spaces")
async def list_confluence_spaces(req: ConnectorTestRequest):
    """Spaces einer Confluence-Instanz (Schlüssel und Name) für die Auswahl im Dialog."""
    for value, name in [(req.token, "Token"), (req.url, "URL"), (req.username, "Username")]:
        err = _check_ascii(value, name)
        if err:
            raise HTTPException(status_code=400, detail=err["message"])
    if not req.url:
        raise HTTPException(status_code=400, detail="Server-URL ist für Confluence erforderlich.")
    base_url = req.url.rstrip("/")
    auth, auth_headers = _atlassian_auth(req.username, req.token)
    headers = {"User-Agent": _USER_AGENT, **auth_headers}
    async with httpx.AsyncClient(timeout=30.0, verify=_http_verify(req.verify_ssl)) as client:
        try:
            for root, _flavour in _CONFLUENCE_API_ROOTS:
                spaces: list[dict] = []
                start, limit = 0, 100
                while True:
                    resp = await client.get(
                        f"{base_url}{root}/space",
                        params={"limit": limit, "start": start, "type": "global"},
                        auth=auth,
                        headers=headers,
                    )
                    if resp.status_code != 200:
                        break
                    results = resp.json().get("results", [])
                    spaces.extend(
                        {"key": item.get("key"), "name": item.get("name") or item.get("key")}
                        for item in results
                    )
                    if len(results) < limit or len(spaces) >= 2000:
                        return {"spaces": spaces}
                    start += len(results)
                if resp.status_code == 200:
                    return {"spaces": spaces}
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Netzwerkfehler: {e}{_tls_hint(e)}")
    raise HTTPException(
        status_code=502,
        detail="Spaces konnten nicht geladen werden. Prüfe Server-URL, Zugangsdaten und Leserechte.",
    )


def _asana_api(url: str | None) -> str:
    try:
        return f"{asana_base_url(url)}{ASANA_API_PATH}"
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _asana_headers(token: str) -> dict:
    return {
        "User-Agent": _USER_AGENT,
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }


@router.post("/asana/projects")
async def list_asana_projects(req: ConnectorTestRequest):
    """Nicht archivierte Projekte aller Workspaces, die das Token sieht, für die Auswahl im Dialog."""
    err = _check_ascii(req.token, "Token") or _check_ascii(req.url, "URL")
    if err:
        raise HTTPException(status_code=400, detail=err["message"])
    api = _asana_api(req.url)
    headers = _asana_headers(req.token)
    projects: list[dict] = []
    async with httpx.AsyncClient(timeout=30.0, verify=_http_verify(req.verify_ssl)) as client:
        try:
            me = await client.get(
                f"{api}/users/me", params={"opt_fields": "workspaces.name"}, headers=headers
            )
            if me.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"Asana hat die Anmeldung abgelehnt (HTTP {me.status_code}). Prüfe das Token.",
                )
            for workspace in (me.json().get("data") or {}).get("workspaces") or []:
                offset = None
                while len(projects) < 2000:
                    params = {
                        "workspace": workspace["gid"],
                        "archived": "false",
                        "opt_fields": "name",
                        "limit": 100,
                        **({"offset": offset} if offset else {}),
                    }
                    resp = await client.get(f"{api}/projects", params=params, headers=headers)
                    if resp.status_code != 200:
                        break
                    body = resp.json()
                    projects.extend(
                        {
                            "key": item["gid"],
                            "name": f"{workspace.get('name') or workspace['gid']} / {item.get('name') or item['gid']}",
                        }
                        for item in body.get("data") or []
                    )
                    offset = (body.get("next_page") or {}).get("offset")
                    if not offset:
                        break
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Netzwerkfehler: {e}{_tls_hint(e)}")
    return {"spaces": projects}


@router.post("/openproject/projects")
async def list_openproject_projects(req: ConnectorTestRequest):
    """Aktive Projekte, die das Token sieht, für die Auswahl im Dialog."""
    err = _check_ascii(req.token, "Token") or _check_ascii(req.url, "URL")
    if err:
        raise HTTPException(status_code=400, detail=err["message"])
    async with httpx.AsyncClient(
        timeout=30.0, verify=_http_verify(req.verify_ssl), headers={"User-Agent": _USER_AGENT}
    ) as client:
        try:
            return {"spaces": await openproject.list_projects(client, req.url, req.token)}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Netzwerkfehler: {e}{_tls_hint(e)}")


@router.post("/test")
async def test_connector(req: ConnectorTestRequest):
    for value, name in [(req.token, "Token"), (req.url, "URL"), (req.username, "Username")]:
        err = _check_ascii(value, name)
        if err:
            return err

    headers = {"User-Agent": _USER_AGENT}
    async with httpx.AsyncClient(timeout=30.0, verify=_http_verify(req.verify_ssl)) as client:
        try:
            if req.type == "github":
                headers["Authorization"] = f"Bearer {req.token}"
                resp = await client.get("https://api.github.com/user", headers=headers)
                if resp.status_code == 200:
                    return {
                        "success": True,
                        "message": "Verbindung zu GitHub erfolgreich hergestellt!",
                    }
                return {
                    "success": False,
                    "message": f"GitHub-Fehler ({resp.status_code}): {resp.text}",
                }

            elif req.type == "bitbucket":
                if req.url:
                    # Bitbucket Server / Data Center
                    base = req.url.rstrip("/")
                    bb_auth, bb_headers = _bitbucket_server_auth(req.username, req.token, headers)
                    resp = await client.get(
                        f"{base}/rest/api/1.0/projects?limit=1", auth=bb_auth, headers=bb_headers
                    )
                    if resp.status_code == 200:
                        return {
                            "success": True,
                            "message": f"Verbindung zu Bitbucket Server ({base}) erfolgreich!",
                        }
                    return {
                        "success": False,
                        "message": f"Bitbucket Server-Fehler ({resp.status_code}): {resp.text}",
                    }
                else:
                    # Bitbucket Cloud
                    if not req.username:
                        return {
                            "success": False,
                            "message": "Username ist für Bitbucket Cloud erforderlich.",
                        }
                    resp = await client.get(
                        "https://api.bitbucket.org/2.0/user",
                        auth=(req.username, req.token),
                        headers=headers,
                    )
                    if resp.status_code == 200:
                        return {
                            "success": True,
                            "message": "Verbindung zu Bitbucket Cloud erfolgreich hergestellt!",
                        }
                    return {
                        "success": False,
                        "message": f"Bitbucket-Fehler ({resp.status_code}): {resp.text}",
                    }

            elif req.type in ("gitlab", "gitlabissues"):
                headers["Private-Token"] = req.token
                resp = await client.get(f"{gitlab_base(req.url)}/api/v4/user", headers=headers)
                if resp.status_code == 200:
                    return {
                        "success": True,
                        "message": "Verbindung zu GitLab erfolgreich hergestellt!",
                    }
                return {
                    "success": False,
                    "message": f"GitLab-Fehler ({resp.status_code}): {resp.text}",
                }

            elif req.type == "confluence":
                if not req.url:
                    return {
                        "success": False,
                        "message": "Server-URL ist für Confluence erforderlich.",
                    }
                base_url = req.url.rstrip("/")
                auth, auth_headers = _atlassian_auth(req.username, req.token)
                statuses: list[int] = []
                for root, flavour in _CONFLUENCE_API_ROOTS:
                    resp = await client.get(
                        f"{base_url}{root}/space?limit=1",
                        auth=auth,
                        headers={**headers, **auth_headers},
                    )
                    if resp.status_code == 200:
                        return {
                            "success": True,
                            "message": f"Verbindung zu Confluence ({flavour}) erfolgreich hergestellt!",
                        }
                    statuses.append(resp.status_code)
                if any(code in (401, 403) for code in statuses):
                    return {
                        "success": False,
                        "message": (
                            "Confluence hat die Anmeldung abgelehnt. Mit Benutzername wird Basic Auth "
                            "verwendet, ohne Benutzername ein Personal Access Token."
                        ),
                    }
                return {
                    "success": False,
                    "message": (
                        f"Keine Confluence-REST-API unter {base_url} gefunden (HTTP {', '.join(map(str, statuses))}). "
                        "Prüfe die Server-URL einschließlich eines evtl. Kontextpfads (z. B. /confluence)."
                    ),
                }

            elif req.type == "asana":
                resp = await client.get(
                    f"{_asana_api(req.url)}/users/me",
                    params={"opt_fields": "name,workspaces.name"},
                    headers=_asana_headers(req.token),
                )
                if resp.status_code == 200:
                    data = resp.json().get("data") or {}
                    workspaces = ", ".join(
                        w.get("name") or "" for w in data.get("workspaces") or [] if w.get("name")
                    )
                    return {
                        "success": True,
                        "message": f"Verbindung zu Asana als {data.get('name') or 'unbekannt'} hergestellt"
                        + (f" (Workspaces: {workspaces})." if workspaces else "."),
                    }
                if resp.status_code in (401, 403):
                    return {
                        "success": False,
                        "message": "Asana hat die Anmeldung abgelehnt. Prüfe das Personal Access Token.",
                    }
                return {
                    "success": False,
                    "message": f"Asana-Fehler ({resp.status_code}): {resp.text[:300]}",
                }

            elif req.type == "openproject":
                return await openproject.test_connection(client, req.url, req.token)

            elif req.type == "jira":
                if not req.url:
                    return {"success": False, "message": "Server-URL ist für Jira erforderlich."}
                base_url = req.url.rstrip("/")
                auth, auth_headers = _atlassian_auth(req.username, req.token)
                resp = await client.get(
                    f"{base_url}/rest/api/2/project?maxResults=1",
                    auth=auth,
                    headers={**headers, **auth_headers},
                )
                if resp.status_code == 200:
                    return {
                        "success": True,
                        "message": "Verbindung zu Jira erfolgreich hergestellt!",
                    }
                if resp.status_code in (401, 403):
                    return {
                        "success": False,
                        "message": (
                            "Jira hat die Anmeldung abgelehnt. Mit Benutzername wird Basic Auth "
                            "verwendet, ohne Benutzername ein Personal Access Token."
                        ),
                    }
                return {
                    "success": False,
                    "message": f"Jira-Fehler ({resp.status_code}): {resp.text[:300]}",
                }

            else:
                raise HTTPException(status_code=400, detail="Ungültiger Connector-Typ.")
        except HTTPException:
            raise
        except Exception as e:
            return {"success": False, "message": f"Netzwerkfehler: {str(e)}{_tls_hint(e)}"}


@router.post("/repos")
async def get_connector_repos(req: ConnectorReposRequest):
    headers = {"User-Agent": _USER_AGENT}
    async with httpx.AsyncClient(timeout=30.0, verify=_http_verify(req.verify_ssl)) as client:
        try:
            if req.type == "github":
                headers["Authorization"] = f"Bearer {req.token}"
                resp = await client.get(
                    "https://api.github.com/user/repos?per_page=100&sort=updated", headers=headers
                )
                if resp.status_code != 200:
                    raise HTTPException(
                        status_code=resp.status_code, detail=f"GitHub API Fehler: {resp.text}"
                    )
                return [
                    {"name": r["name"], "full_name": r["full_name"], "clone_url": r["clone_url"]}
                    for r in resp.json()
                ]

            elif req.type == "bitbucket":
                if req.url:
                    # Bitbucket Server / Data Center — flat /repos endpoint returns all accessible repos
                    base = req.url.rstrip("/")
                    bb_auth, bb_headers = _bitbucket_server_auth(req.username, req.token, headers)
                    resp = await client.get(
                        f"{base}/rest/api/1.0/repos?limit=100", auth=bb_auth, headers=bb_headers
                    )
                    if resp.status_code != 200:
                        raise HTTPException(
                            status_code=resp.status_code,
                            detail=f"Bitbucket Server API Fehler: {resp.text}",
                        )
                    result = []
                    for item in resp.json().get("values", []):
                        project_key = item.get("project", {}).get("key", "")
                        slug = item.get("slug", "")
                        full_name = f"{project_key}/{slug}"
                        clone_url = _pick_https_clone(item)
                        result.append(
                            {"name": item["name"], "full_name": full_name, "clone_url": clone_url}
                        )
                    return result
                else:
                    # Bitbucket Cloud
                    if not req.username:
                        raise HTTPException(
                            status_code=400, detail="Username ist für Bitbucket Cloud erforderlich."
                        )
                    resp = await client.get(
                        "https://api.bitbucket.org/2.0/repositories?role=member&pagelen=100",
                        auth=(req.username, req.token),
                        headers=headers,
                    )
                    if resp.status_code != 200:
                        raise HTTPException(
                            status_code=resp.status_code,
                            detail=f"Bitbucket API Fehler: {resp.text}",
                        )
                    result = []
                    for item in resp.json().get("values", []):
                        clone_url = _pick_https_clone(item)
                        result.append(
                            {
                                "name": item["name"],
                                "full_name": item["full_name"],
                                "clone_url": clone_url,
                            }
                        )
                    return result

            elif req.type in ("gitlab", "gitlabissues"):
                headers["Private-Token"] = req.token
                projects = await gitlab_pages(
                    client, f"{gitlab_base(req.url)}/api/v4/projects", headers, membership="true"
                )
                return [
                    {
                        "name": item["name"],
                        "full_name": item["path_with_namespace"],
                        "clone_url": item["http_url_to_repo"],
                    }
                    for item in projects
                ]

            else:
                raise HTTPException(status_code=400, detail="Ungültiger Connector-Typ.")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Fehler beim Laden der Repositories: {str(e)}"
            )


@router.post("/branches")
async def get_connector_branches(req: ConnectorBranchesRequest):
    headers = {"User-Agent": _USER_AGENT}
    async with httpx.AsyncClient(timeout=30.0, verify=_http_verify(req.verify_ssl)) as client:
        try:
            if req.type == "github":
                if req.token:
                    headers["Authorization"] = f"Bearer {req.token}"
                repo_resp = await client.get(
                    f"https://api.github.com/repos/{req.repo_name}", headers=headers
                )
                default_branch = (
                    repo_resp.json().get("default_branch") if repo_resp.status_code == 200 else None
                )
                resp = await client.get(
                    f"https://api.github.com/repos/{req.repo_name}/branches?per_page=100",
                    headers=headers,
                )
                if resp.status_code != 200:
                    raise HTTPException(
                        status_code=resp.status_code, detail=f"GitHub API Fehler: {resp.text}"
                    )
                return _default_branch_first([item["name"] for item in resp.json()], default_branch)

            elif req.type == "bitbucket":
                if req.url:
                    # Bitbucket Server — repo_name is "PROJECT_KEY/repo-slug"
                    base = req.url.rstrip("/")
                    parts = req.repo_name.split("/", 1)
                    if len(parts) != 2:
                        raise HTTPException(
                            status_code=400,
                            detail="repo_name muss 'PROJECT_KEY/slug' sein für Bitbucket Server.",
                        )
                    project_key, repo_slug = parts
                    bb_auth, bb_headers = _bitbucket_server_auth(req.username, req.token, headers)
                    repo_resp = await client.get(
                        f"{base}/rest/api/1.0/projects/{project_key}/repos/{repo_slug}",
                        auth=bb_auth,
                        headers=bb_headers,
                    )
                    default_branch = (
                        repo_resp.json().get("defaultBranch", {}).get("displayId")
                        if repo_resp.status_code == 200
                        else None
                    )
                    resp = await client.get(
                        f"{base}/rest/api/1.0/projects/{project_key}/repos/{repo_slug}/branches?limit=100",
                        auth=bb_auth,
                        headers=bb_headers,
                    )
                    if resp.status_code != 200:
                        raise HTTPException(
                            status_code=resp.status_code,
                            detail=f"Bitbucket Server API Fehler: {resp.text}",
                        )
                    return _default_branch_first(
                        [item["displayId"] for item in resp.json().get("values", [])],
                        default_branch,
                    )
                else:
                    # Bitbucket Cloud
                    auth = (req.username, req.token) if req.username and req.token else None
                    repo_resp = await client.get(
                        f"https://api.bitbucket.org/2.0/repositories/{req.repo_name}",
                        auth=auth,
                        headers=headers,
                    )
                    default_branch = (
                        repo_resp.json().get("mainbranch", {}).get("name")
                        if repo_resp.status_code == 200
                        else None
                    )
                    resp = await client.get(
                        f"https://api.bitbucket.org/2.0/repositories/{req.repo_name}/refs/branches?pagelen=100",
                        auth=auth,
                        headers=headers,
                    )
                    if resp.status_code != 200:
                        raise HTTPException(
                            status_code=resp.status_code,
                            detail=f"Bitbucket API Fehler: {resp.text}",
                        )
                    return _default_branch_first(
                        [item["name"] for item in resp.json().get("values", [])], default_branch
                    )

            elif req.type in ("gitlab", "gitlabissues"):
                if req.token:
                    headers["Private-Token"] = req.token
                encoded_name = quote_plus(req.repo_name)
                items = await gitlab_pages(
                    client,
                    f"{gitlab_base(req.url)}/api/v4/projects/{encoded_name}/repository/branches",
                    headers,
                )
                return _default_branch_first(
                    [item["name"] for item in items],
                    next((item["name"] for item in items if item.get("default")), None),
                )

            else:
                raise HTTPException(status_code=400, detail="Ungültiger Connector-Typ.")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Fehler beim Laden der Branches: {str(e)}")
