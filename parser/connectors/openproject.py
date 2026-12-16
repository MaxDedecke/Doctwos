"""OpenProject: Arbeitspakete ausgewählter Projekte mit Kommentaren, Hierarchie und Relationen (nur lesend).

Ein Arbeitspaket wird ein Dokument mit Projekt, Typ, Status, Personen, Terminen, benutzerdefinierten Feldern,
Unteraufgaben, Relationen und Kommentaren. Interne Kommentare bleiben draußen, ebenso reine Änderungseinträge
des Verlaufs, wie die Systemnotizen bei GitLab.

Jeder Lauf liest alle Arbeitspakete samt Kommentaren und gibt nur Dokumente weiter, deren Text sich geändert hat
(``content_sha``). Relationen, Namen verknüpfter Einträge und Feldnamen ändern ``updatedAt`` nicht zuverlässig.
"""

from __future__ import annotations

import hashlib
import json
from urllib.parse import quote

import httpx

from connectors.base import BaseConnector, Document
from connectors.http_retry import request_with_retry
from codena_models.database import DocumentChunk
from codena_models.document_filters import STATE_FIELD
from codena_models.openproject import (
    API_PATH,
    TOKEN_USER,
    custom_fields,
    href_id,
    link_title,
    openproject_base_url,
    work_package_key,
    work_package_ref,
    work_package_url,
)

PAGE_SIZE = 100
# Verweise in ``_links``, die als Kopfzeile im Text stehen.
_PEOPLE_AND_PLAN = (
    ("priority", "Priority"),
    ("assignee", "Assignee"),
    ("responsible", "Accountable"),
    ("author", "Author"),
    ("version", "Version"),
    ("category", "Category"),
)


class OpenProjectConnector(BaseConnector):
    async def fetch_documents(self):
        self._complete_keys = None
        self._base = openproject_base_url(self.source.url)
        projects = [str(p).strip() for p in self._parse_spaces() if str(p).strip()]
        if not projects or any(p.upper() == "ALL" for p in projects):
            raise ValueError("Wähle die OpenProject-Projekte ausdrücklich aus (ID oder Kennung).")
        known = self._known_hashes()
        seen: set[str] = set()
        self._schemas: dict[str, dict] = {}
        self._users: dict[str, str] = {}
        credentials = httpx.BasicAuth(TOKEN_USER, self.source.token or "")
        async with httpx.AsyncClient(
            auth=credentials, verify=self._http_verify(), follow_redirects=False
        ) as client:
            self._client = client
            closed = {
                str(status.get("id")): bool(status.get("isClosed"))
                async for status in self._elements("/statuses")
            }
            for project in projects:
                self._log(f"Lese OpenProject-Projekt {project} ...")
                info = await self._get(f"/projects/{quote(project, safe='')}")
                # Unterprojekte zählen nur, wenn sie selbst gewählt sind; alle Status, auch geschlossene.
                packages = [
                    package
                    async for package in self._elements(
                        "/work_packages",
                        filters=json.dumps(
                            [
                                {"project": {"operator": "=", "values": [str(info.get("id"))]}},
                                {"status": {"operator": "*", "values": []}},
                            ]
                        ),
                        includeSubprojects="false",
                        sortBy='[["id","asc"]]',
                    )
                ]
                children: dict[str, list[dict]] = {}
                for package in packages:
                    parent = href_id((package.get("_links") or {}).get("parent"))
                    if parent:
                        children.setdefault(parent, []).append(package)
                relations = await self._relations([str(p.get("id")) for p in packages])
                for position, package in enumerate(packages, start=1):
                    self._update_progress(
                        position,
                        len(packages),
                        message=f"Projekt {project}: Arbeitspaket {position}/{len(packages)}",
                    )
                    number = str(package.get("id") or "")
                    if not number or work_package_key(number) in seen:
                        continue
                    seen.add(work_package_key(number))
                    doc = build_document(
                        self._base,
                        package,
                        schema=await self._schema(package),
                        closed=closed,
                        children=children.get(number, []),
                        relations=relations.get(number, []),
                        comments=await self._comments(number),
                    )
                    if known.get(doc["storage_key"]) != doc["extra_meta"]["content_sha"]:
                        yield doc
        # Erst nach vollständigem Durchlauf aufräumen (siehe ``sync``).
        self._complete_keys = seen

    async def sync(self, force_reindex: bool = False) -> None:
        self._complete_keys = None
        await super().sync()
        if self._complete_keys is not None and self._remove_orphans(self._complete_keys):
            self.has_changes = True

    def _known_hashes(self) -> dict[str, str]:
        """``content_sha`` der indizierten Arbeitspakete (erster Chunk je Eintrag)."""
        rows = (
            self.db.query(DocumentChunk.file_path, DocumentChunk.metadata_json)
            .filter(DocumentChunk.source_id == self.source_id, DocumentChunk.start_line == 1)
            .all()
        )
        return {
            path: meta["content_sha"]
            for path, meta in rows
            if isinstance(meta, dict) and meta.get("content_sha")
        }

    async def _get(self, path: str, **params) -> dict:
        try:
            response = await request_with_retry(
                self._client,
                "GET",
                f"{self._base}{API_PATH}{path}",
                headers_fn=lambda: {"Accept": "application/hal+json"},
                params=params or None,
                timeout=60.0,
                log=self._log,
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403):
                raise RuntimeError(
                    f"OpenProject hat den Zugriff abgelehnt (HTTP {status}). Prüfe das Token und die Projektrechte."
                ) from exc
            if status == 404:
                raise RuntimeError(
                    f"OpenProject kennt {path} nicht oder das Token sieht es nicht (HTTP 404)."
                ) from exc
            raise
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("OpenProject hat keine gültige Antwort geliefert.")
        return data

    async def _elements(self, path: str, **params):
        """Alle Einträge einer Sammlung; ``offset`` zählt bei OpenProject Seiten, ab 1."""
        page, count, previous = 1, 0, None
        while True:
            data = await self._get(path, **params, pageSize=PAGE_SIZE, offset=page)
            items = (data.get("_embedded") or {}).get("elements")
            if not isinstance(items, list):
                raise ValueError("OpenProject hat eine ungültige Seitenantwort geliefert.")
            if not items:
                break
            if items == previous:
                raise ValueError("OpenProject blättert nicht weiter.")
            for item in items:
                yield item
            count, previous, page = count + len(items), items, page + 1
            if count >= int(data.get("total") or 0):
                break

    async def _schema(self, package: dict) -> dict:
        key = href_id((package.get("_links") or {}).get("schema"))
        if not key:
            return {}
        if key not in self._schemas:
            self._schemas[key] = await self._get(f"/work_packages/schemas/{key}")
        return self._schemas[key]

    async def _relations(self, ids: list[str]) -> dict[str, list[tuple[str, str, str]]]:
        """Je Arbeitspaket ``(Art, Nummer, Titel)`` der Gegenseite; eine Abfrage für viele Pakete."""
        wanted, found = set(ids), {}
        handled: set = set()
        for start in range(0, len(ids), PAGE_SIZE):
            batch = ids[start : start + PAGE_SIZE]
            async for relation in self._elements("/relations", filters=_filter("involved", batch)):
                if relation.get("id") in handled:
                    continue
                handled.add(relation.get("id"))
                links = relation.get("_links") or {}
                for near, far, kind in (("from", "to", "type"), ("to", "from", "reverseType")):
                    own, other = href_id(links.get(near)), href_id(links.get(far))
                    if own in wanted and other:
                        title = str((links.get(far) or {}).get("title") or "")
                        found.setdefault(own, []).append(
                            (str(relation.get(kind) or ""), other, title)
                        )
        return found

    async def _comments(self, work_package_id: str) -> list[tuple[str, str, str]]:
        """``(Autor, Zeitpunkt, Text)``; interne Kommentare und reine Änderungseinträge entfallen."""
        data = await self._get(f"/work_packages/{work_package_id}/activities")
        comments = []
        for activity in (data.get("_embedded") or {}).get("elements") or []:
            text = str((activity.get("comment") or {}).get("raw") or "").strip()
            if not text or activity.get("internal"):
                continue
            author = await self._user_name((activity.get("_links") or {}).get("user"))
            comments.append((author, str(activity.get("createdAt") or ""), text))
        return comments

    async def _user_name(self, link: dict | None) -> str:
        if (link or {}).get("title"):
            return str(link["title"])
        user_id = href_id(link)
        if not user_id:
            return "Unknown"
        if user_id not in self._users:
            try:
                self._users[user_id] = str((await self._get(f"/users/{user_id}")).get("name") or "")
            except RuntimeError:
                # Ohne Recht auf das Nutzerprofil bleibt der Kommentar, nur ohne Namen.
                self._users[user_id] = ""
        return self._users[user_id] or "Unknown"


def _filter(name: str, values: list[str]) -> str:
    return json.dumps([{name: {"operator": "=", "values": values}}])


def build_document(
    base: str,
    package: dict,
    *,
    schema: dict,
    closed: dict[str, bool],
    children: list[dict],
    relations: list[tuple[str, str, str]],
    comments: list[tuple[str, str, str]],
) -> Document:
    """Ein Arbeitspaket als Dokument; die Felder für die Chat-Filter stehen in ``extra_meta``."""
    number = str(package["id"])
    ref = work_package_ref(package)
    subject = str(package.get("subject") or "").strip() or "Work package"
    title = f"{ref} {subject}"
    links = package.get("_links") or {}
    status = link_title(package, "status")
    is_closed = closed.get(href_id(links.get("status")) or "", False)
    assignee = link_title(package, "assignee")
    project = link_title(package, "project")
    due = package.get("dueDate") or package.get("date")
    parent_id = href_id(links.get("parent"))
    lines = [
        f"OpenProject Work Package {title}",
        f"Project: {project}" if project else "",
        f"Type: {link_title(package, 'type')}" if link_title(package, "type") else "",
        f"Status: {status} ({'Closed' if is_closed else 'Open'})",
    ]
    for name, label in _PEOPLE_AND_PLAN:
        value = link_title(package, name)
        if value or name == "assignee":
            lines.append(f"{label}: {value or 'Unassigned'}")
    lines += [
        f"Start: {package['startDate']}" if package.get("startDate") else "",
        f"Due: {due}" if due else "",
        f"Progress: {package['percentageDone']}%" if package.get("percentageDone") else "",
        *(f"{name}: {', '.join(values)}" for _, name, values in custom_fields(package, schema)),
        f"Parent: #{parent_id} {link_title(package, 'parent')}" if parent_id else "",
    ]
    content = "\n".join(line for line in lines if line) + "\n"
    if children:
        content += "Children:\n" + "".join(
            f"- [{'x' if closed.get(href_id((c.get('_links') or {}).get('status')) or '') else ' '}] "
            f"{work_package_ref(c)} {c.get('subject') or ''}\n"
            for c in children
        )
    if relations:
        content += "Relations:\n" + "".join(
            f"- {kind} #{other} {other_title}\n" for kind, other, other_title in relations
        )
    content += f"\nDescription:\n{(package.get('description') or {}).get('raw') or ''}\n"
    for author, created, text in comments:
        content += f"\nComment by {author} ({created}):\n{text}\n"

    meta = {
        "work_package_id": number,
        "work_package_ref": ref,
        STATE_FIELD: "closed" if is_closed else "open",
        **({"assignee": assignee} if assignee else {}),
        **({"projects": [project]} if project else {}),
        **{
            field: link_title(package, link)
            for field, link in (
                ("priority", "priority"),
                ("issue_type", "type"),
                ("version", "version"),
            )
            if link_title(package, link)
        },
        **({"due_on": due} if due else {}),
        **({"parent_id": parent_id} if parent_id else {}),
        "updated_at": package.get("updatedAt"),
        "comment_count": len(comments),
    }
    url = work_package_url(base, number)
    digest = hashlib.sha256(
        json.dumps([title, url, content, meta], sort_keys=True, default=str).encode()
    ).hexdigest()
    return Document(
        title=title,
        content=content,
        url=url,
        source_type="OpenProject",
        storage_key=work_package_key(number),
        extra_meta={**meta, "content_sha": digest},
    )
