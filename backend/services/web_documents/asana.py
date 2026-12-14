"""Asana-Tasks als WebDocument."""

from __future__ import annotations

import re
from html import escape

from codena_models.asana import API_PATH, task_gid_from_url, task_key
from services.web_documents.base import (
    Comment,
    Crumb,
    Fact,
    FetchContext,
    NotRenderable,
    Related,
    SourceUnavailable,
    WebAdapter,
    WebDocument,
)

_KEY_RE = re.compile(r"tasks/(\d+)")
_STORY_PAGES = 20
_LINKED = "name,completed,permalink_url"
_FIELDS = ",".join(
    (
        "name",
        "html_notes",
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
        *(f"parent.{field}" for field in _LINKED.split(",")),
        *(f"dependencies.{field}" for field in _LINKED.split(",")),
        *(f"dependents.{field}" for field in _LINKED.split(",")),
    )
)
_SUBTYPES = {"milestone": "Milestone", "approval": "Approval", "default_task": "Task"}
# Asana schreibt Zeilenumbrüche als Text in den Rich-Text; ohne pre-wrap liefen Absätze zusammen.
_CSS = ".asana-text{white-space:pre-wrap}.asana-text ul,.asana-text ol{white-space:normal}"
_BODY = re.compile(r"^\s*<body>(.*)</body>\s*$", re.S)


def _rich(html: str | None) -> str:
    """Asana-Rich-Text (``html_notes``/``html_text``) ohne ``<body>``-Hülle; das Frontend bereinigt ihn."""
    if not html:
        return ""
    match = _BODY.match(html)
    return f'<div class="asana-text">{match.group(1) if match else html}</div>'


def _related(relation: str, item: dict | None) -> Related | None:
    if not item or not item.get("permalink_url"):
        return None
    return Related(
        relation=relation,
        title=item.get("name") or "",
        url=item["permalink_url"],
        status="Completed" if item.get("completed") else "Open",
    )


class AsanaAdapter(WebAdapter):
    def index_key(self, url: str) -> str | None:
        gid = task_gid_from_url(url)
        return task_key(gid) if gid else None

    def fetch(self, ctx: FetchContext, key: str, meta: dict) -> WebDocument:
        match = _KEY_RE.fullmatch(key)
        if not match:
            raise NotRenderable(key)
        gid = match.group(1)
        task = ctx.get_json(f"{API_PATH}/tasks/{gid}", {"opt_fields": _FIELDS}).get("data") or {}

        facts: list[Fact] = []

        def fact(fact_key: str, label: str, values, kind: str = "text") -> None:
            values = [values] if isinstance(values, str) else [v for v in values or [] if v]
            if values:
                facts.append(Fact(fact_key, label, values, kind))

        memberships = [m for m in task.get("memberships") or [] if isinstance(m, dict)]
        projects = [(m.get("project") or {}) for m in memberships]
        fact("status", "Status", "Completed" if task.get("completed") else "Open", "status")
        fact("type", "Type", _SUBTYPES.get(task.get("resource_subtype") or "", ""))
        fact("approval", "Approval", task.get("approval_status") or "")
        fact("assignee", "Assignee", (task.get("assignee") or {}).get("name") or "")
        fact("project", "Project", [p.get("name") for p in projects])
        fact("section", "Section", [(m.get("section") or {}).get("name") for m in memberships])
        fact("tags", "Tags", [(tag or {}).get("name") for tag in task.get("tags") or []])
        for field in task.get("custom_fields") or []:
            if isinstance(field, dict) and field.get("name") and field.get("display_value"):
                fact(f"custom:{field['name']}", field["name"], str(field["display_value"]))
        fact("start", "Start", task.get("start_on") or "", "date")
        fact("due", "Due", task.get("due_at") or task.get("due_on") or "", "date")
        fact("author", "Author", (task.get("created_by") or {}).get("name") or "")
        fact("created", "Created", task.get("created_at") or "", "date")
        fact("updated", "Updated", task.get("modified_at") or "", "date")
        fact("closed", "Closed", task.get("completed_at") or "", "date")

        breadcrumbs: list[Crumb] = []
        if memberships:
            first = memberships[0]
            project = first.get("project") or {}
            if project.get("name"):
                breadcrumbs.append(
                    Crumb(
                        title=project["name"],
                        url=f"{ctx.base_url}/0/{project['gid']}" if project.get("gid") else None,
                    )
                )
            if (first.get("section") or {}).get("name"):
                breadcrumbs.append(Crumb(title=first["section"]["name"]))

        related = [
            item
            for item in (
                _related("parent", task.get("parent")),
                *(_related("blocked_by", item) for item in task.get("dependencies") or []),
                *(_related("blocks", item) for item in task.get("dependents") or []),
            )
            if item
        ]
        try:
            subtasks = ctx.get_json(
                f"{API_PATH}/tasks/{gid}/subtasks", {"opt_fields": _LINKED, "limit": 100}
            )
            related += [
                item
                for item in (_related("subtask", sub) for sub in subtasks.get("data") or [])
                if item
            ]
        except SourceUnavailable:
            pass

        comments: list[Comment] = []
        try:
            offset = None
            for _ in range(_STORY_PAGES):
                page = ctx.get_json(
                    f"{API_PATH}/tasks/{gid}/stories",
                    {
                        "opt_fields": "type,html_text,text,created_by.name,created_at",
                        "limit": 100,
                        **({"offset": offset} if offset else {}),
                    },
                )
                comments += [
                    Comment(
                        author=(story.get("created_by") or {}).get("name") or "",
                        created=story.get("created_at"),
                        body_html=_rich(story.get("html_text"))
                        or escape(story.get("text") or "").replace("\n", "<br>"),
                    )
                    for story in page.get("data") or []
                    if story.get("type") == "comment"
                ]
                offset = (page.get("next_page") or {}).get("offset")
                if not offset:
                    break
        except SourceUnavailable:
            pass

        return WebDocument(
            title=task.get("name") or meta.get("title") or key,
            url=task.get("permalink_url") or meta.get("url"),
            kind="ticket",
            facts=facts,
            breadcrumbs=breadcrumbs,
            body_html=_rich(task.get("html_notes")),
            comments=comments,
            comments_total=len(comments),
            related=related,
            extra_css=_CSS,
        )
