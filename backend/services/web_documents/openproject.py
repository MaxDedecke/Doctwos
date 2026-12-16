"""OpenProject-Arbeitspakete als WebDocument."""

from __future__ import annotations

import json
import re
from html import escape

from codena_models.openproject import (
    API_PATH,
    custom_fields,
    href_id,
    link_title,
    work_package_id_from_url,
    work_package_key,
    work_package_ref,
    work_package_url,
)
from services.web_documents.base import (
    Attachment,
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

_KEY_RE = re.compile(r"work_packages/(\d+)")
_MAX_USERS = 20
# Art der Relation aus Sicht dieses Arbeitspakets; „relates“ und „blocked“ heißen wie in den anderen Systemen.
_RELATIONS = {"relates": "linked", "blocked": "blocked_by"}


def _rich(formattable: dict | None) -> str:
    """Formatierter Text der API: fertiges HTML, sonst der Rohtext mit Zeilenumbrüchen."""
    formattable = formattable or {}
    if formattable.get("html"):
        return str(formattable["html"])
    return escape(str(formattable.get("raw") or "")).replace("\n", "<br>")


def _elements(data: dict) -> list[dict]:
    return (data.get("_embedded") or {}).get("elements") or []


def _optional(ctx: FetchContext, path: str, params: dict | None = None) -> dict:
    """Zusatzangaben, deren Fehlen die Ansicht nicht verhindert."""
    try:
        return ctx.get_json(path, params)
    except SourceUnavailable:
        return {}


class OpenProjectAdapter(WebAdapter):
    def index_key(self, url: str) -> str | None:
        number = work_package_id_from_url(url)
        return work_package_key(number) if number else None

    def fetch(self, ctx: FetchContext, key: str, meta: dict) -> WebDocument:
        match = _KEY_RE.fullmatch(key)
        if not match:
            raise NotRenderable(key)
        number = match.group(1)
        path = f"{API_PATH}/work_packages/{number}"
        package = ctx.get_json(path)
        links = package.get("_links") or {}

        facts: list[Fact] = []

        def fact(fact_key: str, label: str, value, kind: str = "text") -> None:
            values = value if isinstance(value, list) else [value] if value else []
            if values:
                facts.append(Fact(fact_key, label, values, kind))

        fact("status", "Status", link_title(package, "status"), "status")
        for fact_key, label, link in (
            ("type", "Type", "type"),
            ("priority", "Priority", "priority"),
            ("assignee", "Assignee", "assignee"),
            ("responsible", "Accountable", "responsible"),
            ("project", "Project", "project"),
            ("version", "Version", "version"),
            ("category", "Category", "category"),
        ):
            fact(fact_key, label, link_title(package, link))
        schema_id = href_id(links.get("schema"))
        if schema_id:
            schema = _optional(ctx, f"{API_PATH}/work_packages/schemas/{schema_id}")
            for field_key, name, values in custom_fields(package, schema):
                fact(f"custom:{field_key}", name, values)
        if package.get("percentageDone"):
            fact("progress", "Progress", f"{package['percentageDone']}%")
        fact("start", "Start", package.get("startDate"), "date")
        fact("due", "Due", package.get("dueDate") or package.get("date"), "date")
        fact("author", "Author", link_title(package, "author"))
        fact("created", "Created", package.get("createdAt"), "date")
        fact("updated", "Updated", package.get("updatedAt"), "date")

        breadcrumbs: list[Crumb] = []
        if link_title(package, "project"):
            project_id = href_id(links.get("project"))
            breadcrumbs.append(
                Crumb(
                    title=link_title(package, "project"),
                    url=f"{ctx.base_url}/projects/{project_id}" if project_id else None,
                )
            )

        related: list[Related] = []

        def relate(relation: str, link: dict | None) -> None:
            other = href_id(link)
            if other:
                related.append(
                    Related(
                        relation=relation,
                        title=str(link.get("title") or ""),
                        url=work_package_url(ctx.base_url, other),
                        identifier=f"#{other}",
                    )
                )

        relate("parent", links.get("parent"))
        for child in links.get("children") or []:
            relate("subtask", child)
        # ``/work_packages/{id}/relations`` leitet seit OpenProject 18 nur noch hierher um.
        involved = json.dumps([{"involved": {"operator": "=", "values": [number]}}])
        for relation in _elements(
            _optional(ctx, f"{API_PATH}/relations", {"filters": involved, "pageSize": 100})
        ):
            ends = relation.get("_links") or {}
            own_side = href_id(ends.get("from")) == number
            kind = str(relation.get("type" if own_side else "reverseType") or "")
            relate(_RELATIONS.get(kind, kind), ends.get("to" if own_side else "from"))

        users: dict[str, str] = {}

        def author(link: dict | None) -> str:
            if (link or {}).get("title"):
                return str(link["title"])
            user_id = href_id(link)
            if not user_id:
                return ""
            if user_id not in users and len(users) < _MAX_USERS:
                users[user_id] = str(
                    _optional(ctx, f"{API_PATH}/users/{user_id}").get("name") or ""
                )
            return users.get(user_id, "")

        comments = [
            Comment(
                author=author((activity.get("_links") or {}).get("user")),
                created=activity.get("createdAt"),
                body_html=_rich(activity.get("comment")),
            )
            for activity in _elements(_optional(ctx, f"{path}/activities"))
            if str((activity.get("comment") or {}).get("raw") or "").strip()
            and not activity.get("internal")
        ]

        attachments = []
        for item in _elements(_optional(ctx, f"{path}/attachments")):
            href = ((item.get("_links") or {}).get("downloadLocation") or {}).get("href")
            if href:
                attachments.append(
                    Attachment(
                        name=item.get("fileName") or "attachment",
                        # Verweise der API beginnen am Server, nicht am Kontextpfad der Instanz.
                        url=ctx.absolute(href),
                        size=item.get("fileSize"),
                        mime=item.get("contentType"),
                    )
                )

        return WebDocument(
            title=package.get("subject") or meta.get("title") or key,
            url=work_package_url(ctx.base_url, number),
            kind="ticket",
            identifier=work_package_ref(package),
            facts=facts,
            breadcrumbs=breadcrumbs,
            body_html=_rich(package.get("description")),
            comments=comments,
            comments_total=len(comments),
            attachments=attachments,
            related=related,
        )
