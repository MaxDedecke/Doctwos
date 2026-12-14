"""Asana: Tasks ausgewählter Projekte mit Unteraufgaben und Kommentaren als Wissen (nur lesend).

Ein Task wird ein Dokument mit Projekt, Abschnitt, Status, Bearbeiter, Fälligkeit, Tags, benutzerdefinierten
Feldern, Unteraufgaben und Kommentaren. Systemeinträge des Verlaufs (Zuweisung geändert usw.) bleiben draußen,
wie die Systemnotizen bei GitLab.

Delta: Asana ändert ``modified_at`` nicht, wenn ein Kommentar dazukommt. Der Connector liest deshalb bei jedem
Lauf alle Tasks samt Kommentaren und gibt nur Dokumente weiter, deren Text sich geändert hat (``content_sha``).
Das kostet einen Abruf je Task und Lauf; das Rate-Limit (429 mit Retry-After) behandelt ``request_with_retry``.
"""

from __future__ import annotations

import hashlib
import json
import httpx

from connectors.base import BaseConnector, Document
from connectors.http_retry import request_with_retry
from codena_models.asana import API_PATH, asana_base_url, task_key
from codena_models.database import DocumentChunk
from codena_models.document_filters import STATE_FIELD

# Unteraufgaben können wieder Unteraufgaben haben; tiefer als hier ist in der Praxis ein Datenfehler.
MAX_SUBTASK_DEPTH = 5
TASK_FIELDS = ",".join(
    (
        "name",
        "notes",
        "completed",
        "completed_at",
        "assignee.name",
        "due_on",
        "due_at",
        "start_on",
        "created_at",
        "modified_at",
        "created_by.name",
        "permalink_url",
        "resource_subtype",
        "approval_status",
        "tags.name",
        "memberships.project.gid",
        "memberships.project.name",
        "memberships.section.name",
        "custom_fields.name",
        "custom_fields.display_value",
        "parent.gid",
        "parent.name",
        "num_subtasks",
    )
)
STORY_FIELDS = "type,resource_subtype,text,created_by.name,created_at"
_SUBTYPES = {"milestone": "Milestone", "approval": "Approval", "section": "Section"}


class AsanaConnector(BaseConnector):
    async def fetch_documents(self):
        self._complete_keys = None
        base = asana_base_url(self.source.url)
        self._api = f"{base}{API_PATH}"
        projects = [str(p).strip() for p in self._parse_spaces() if str(p).strip()]
        if not projects or any(p.upper() == "ALL" for p in projects):
            raise ValueError("Wähle die Asana-Projekte ausdrücklich aus (Projekt-IDs).")
        known = self._known_hashes()
        seen: set[str] = set()
        async with httpx.AsyncClient(verify=self._http_verify(), follow_redirects=False) as client:
            self._client = client
            for project in projects:
                self._log(f"Lese Asana-Projekt {project} ...")
                tasks = [
                    task
                    async for task in self._pages("/tasks", project=project, opt_fields=TASK_FIELDS)
                ]
                for position, task in enumerate(tasks, start=1):
                    self._update_progress(
                        position,
                        len(tasks),
                        message=f"Projekt {project}: Task {position}/{len(tasks)}",
                    )
                    async for doc in self._task_documents(task, known, seen, depth=0):
                        yield doc
        # Erst nach vollständigem Durchlauf aufräumen (siehe ``sync``).
        self._complete_keys = seen

    async def sync(self, force_reindex: bool = False) -> None:
        self._complete_keys = None
        await super().sync()
        if self._complete_keys is not None and self._remove_orphans(self._complete_keys):
            self.has_changes = True

    def _known_hashes(self) -> dict[str, str]:
        """``content_sha`` der indizierten Tasks (erster Chunk je Task)."""
        rows = (
            self.db.query(DocumentChunk.file_path, DocumentChunk.metadata_json)
            .filter(DocumentChunk.source_id == self.source_id, DocumentChunk.start_line == 1)
            .all()
        )
        return {
            path: (meta or {}).get("content_sha")
            for path, meta in rows
            if isinstance(meta, dict) and (meta or {}).get("content_sha")
        }

    async def _get(self, path: str, **params) -> dict:
        try:
            response = await request_with_retry(
                self._client,
                "GET",
                f"{self._api}{path}",
                headers_fn=lambda: {
                    "Authorization": f"Bearer {self.source.token}",
                    "Accept": "application/json",
                },
                params=params,
                timeout=30.0,
                log=self._log,
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403):
                raise RuntimeError(
                    f"Asana hat den Zugriff abgelehnt (HTTP {status}). Prüfe das Token und die Projektrechte."
                ) from exc
            if status == 404:
                raise RuntimeError(
                    f"Asana kennt {path} nicht oder das Token sieht es nicht (HTTP 404)."
                ) from exc
            raise
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Asana hat keine gültige Antwort geliefert.")
        return data

    async def _pages(self, path: str, **params):
        offset = None
        while True:
            query = {**params, "limit": 100, **({"offset": offset} if offset else {})}
            data = await self._get(path, **query)
            items = data.get("data")
            if not isinstance(items, list):
                raise ValueError("Asana hat eine ungültige Seitenantwort geliefert.")
            for item in items:
                yield item
            next_offset = (data.get("next_page") or {}).get("offset")
            if not next_offset or next_offset == offset:
                break
            offset = next_offset

    async def _task_documents(self, task: dict, known: dict, seen: set, depth: int):
        gid = str(task.get("gid") or "")
        if not gid or task_key(gid) in seen:
            return
        seen.add(task_key(gid))
        subtasks: list[dict] = []
        if task.get("num_subtasks") and depth < MAX_SUBTASK_DEPTH:
            subtasks = [
                sub async for sub in self._pages(f"/tasks/{gid}/subtasks", opt_fields=TASK_FIELDS)
            ]
        comments = [
            story
            async for story in self._pages(f"/tasks/{gid}/stories", opt_fields=STORY_FIELDS)
            if story.get("type") == "comment"
        ]
        doc = build_document(task, subtasks, comments)
        if known.get(doc["storage_key"]) != doc["extra_meta"]["content_sha"]:
            yield doc
        for sub in subtasks:
            async for sub_doc in self._task_documents(sub, known, seen, depth + 1):
                yield sub_doc


def _names(items, key: str = "name") -> list[str]:
    names: list[str] = []
    for item in items or []:
        value = (item or {}).get(key) if isinstance(item, dict) else None
        if isinstance(value, str) and value.strip() and value.strip() not in names:
            names.append(value.strip())
    return names


def _memberships(task: dict) -> tuple[list[str], list[str]]:
    projects: list[str] = []
    sections: list[str] = []
    for membership in task.get("memberships") or []:
        project = ((membership or {}).get("project") or {}).get("name")
        section = ((membership or {}).get("section") or {}).get("name")
        if project and project not in projects:
            projects.append(project)
        if section and section not in sections:
            sections.append(section)
    return projects, sections


def build_document(task: dict, subtasks: list[dict], comments: list[dict]) -> Document:
    """Ein Asana-Task als Dokument; die Felder für die Chat-Filter stehen in ``extra_meta``."""
    gid = str(task["gid"])
    name = (task.get("name") or "").strip() or f"Task {gid}"
    completed = bool(task.get("completed"))
    projects, sections = _memberships(task)
    assignee = ((task.get("assignee") or {}).get("name") or "").strip()
    tags = _names(task.get("tags"))
    subtype = _SUBTYPES.get(task.get("resource_subtype") or "")
    due = task.get("due_on") or (task.get("due_at") or "")[:10]
    parent = task.get("parent") or {}
    fields = [
        (field.get("name"), field.get("display_value"))
        for field in task.get("custom_fields") or []
        if isinstance(field, dict) and field.get("name") and field.get("display_value")
    ]
    lines = [
        f"Asana Task: {name}",
        f"Project: {', '.join(projects)}" if projects else "",
        f"Section: {', '.join(sections)}" if sections else "",
        f"Status: {'Completed' if completed else 'Open'}",
        f"Type: {subtype}" if subtype else "",
        f"Approval: {task['approval_status']}" if task.get("approval_status") else "",
        f"Assignee: {assignee or 'Unassigned'}",
        f"Start: {task['start_on']}" if task.get("start_on") else "",
        f"Due: {due}" if due else "",
        f"Tags: {', '.join(tags)}" if tags else "",
        *(f"{field}: {value}" for field, value in fields),
        f"Parent task: {parent.get('name')}" if parent.get("name") else "",
    ]
    content = "\n".join(line for line in lines if line) + "\n"
    if subtasks:
        content += "Subtasks:\n" + "".join(
            f"- [{'x' if sub.get('completed') else ' '}] {sub.get('name') or ''}\n"
            for sub in subtasks
        )
    content += f"\nDescription:\n{task.get('notes') or ''}\n"
    for story in comments:
        author = ((story.get("created_by") or {}).get("name") or "Unknown").strip()
        content += (
            f"\nComment by {author} ({story.get('created_at') or ''}):\n{story.get('text') or ''}\n"
        )
    meta = {
        "task_gid": gid,
        STATE_FIELD: "closed" if completed else "open",
        **({"assignee": assignee} if assignee else {}),
        **({"projects": projects} if projects else {}),
        **({"sections": sections} if sections else {}),
        **({"tags": tags} if tags else {}),
        **({"task_type": subtype} if subtype else {}),
        **({"due_on": due} if due else {}),
        **({"parent_gid": str(parent["gid"])} if parent.get("gid") else {}),
        "updated_at": task.get("modified_at"),
        "comment_count": len(comments),
    }
    url = task.get("permalink_url")
    digest = hashlib.sha256(
        json.dumps([name, url, content, meta], sort_keys=True, default=str).encode()
    ).hexdigest()
    return Document(
        title=name,
        content=content,
        url=url,
        source_type="Asana",
        storage_key=task_key(gid),
        extra_meta={**meta, "content_sha": digest},
    )
