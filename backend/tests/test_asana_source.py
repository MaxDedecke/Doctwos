"""Asana als Wissensquelle: Anlegen, Verbindungstest, Projektliste und Chat-Filter."""

import httpx
import respx

from codena_models.document_filters import clean_filters, filters_for_source_type

API = "https://app.asana.com/api/1.0"


def test_asana_source_is_created_with_the_cloud_url_and_resyncs(client, monkeypatch):
    from api import knowledge_sources as api

    sent = []
    monkeypatch.setattr(api, "send_tracked_task", lambda *args, **kwargs: sent.append(args))
    response = client.post(
        "/knowledge-sources",
        json={"name": "Asana", "type": "asana", "token": "test-only", "spaces": ["1201", "1202"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    try:
        assert body["url"] == "https://app.asana.com"
        assert len(sent) == 1
        assert client.post(f"/knowledge-sources/{body['id']}/sync").status_code == 200
        assert len(sent) == 2
    finally:
        client.delete(f"/knowledge-sources/{body['id']}")


def test_asana_source_needs_token_and_explicit_numeric_projects(client):
    for options in (
        {"token": "t", "spaces": ["ALL"]},
        {"token": "t", "spaces": ["Migration"]},
        {"spaces": ["1201"]},
        {"token": "t", "spaces": ["1201"], "url": "https://user:pw@app.asana.com"},
    ):
        response = client.post(
            "/knowledge-sources", json={"name": "bad", "type": "asana", **options}
        )
        assert response.status_code == 400, options


@respx.mock
def test_connection_test_names_user_and_workspaces(client):
    route = respx.get(f"{API}/users/me").mock(
        return_value=httpx.Response(
            200,
            json={"data": {"name": "Codena Bot", "workspaces": [{"gid": "1", "name": "Firma"}]}},
        )
    )
    result = client.post("/connectors/test", json={"type": "asana", "token": "pat"}).json()
    assert (
        result["success"] is True
        and "Codena Bot" in result["message"]
        and "Firma" in result["message"]
    )
    assert route.calls[0].request.headers["authorization"] == "Bearer pat"

    route.mock(return_value=httpx.Response(401, json={}))
    result = client.post("/connectors/test", json={"type": "asana", "token": "pat"}).json()
    assert result["success"] is False and "Token" in result["message"]


@respx.mock
def test_project_list_spans_workspaces_and_pages(client):
    respx.get(f"{API}/users/me").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "workspaces": [{"gid": "1", "name": "Firma"}, {"gid": "2", "name": "Labor"}]
                }
            },
        )
    )

    def projects(request):
        workspace, offset = request.url.params["workspace"], request.url.params.get("offset")
        assert request.url.params["archived"] == "false"
        if workspace == "1" and not offset:
            return httpx.Response(
                200,
                json={"data": [{"gid": "11", "name": "Migration"}], "next_page": {"offset": "o2"}},
            )
        if workspace == "1":
            return httpx.Response(
                200, json={"data": [{"gid": "12", "name": "Betrieb"}], "next_page": None}
            )
        return httpx.Response(
            200, json={"data": [{"gid": "21", "name": "Test"}], "next_page": None}
        )

    respx.get(f"{API}/projects").mock(side_effect=projects)
    spaces = client.post(
        "/connectors/asana/projects", json={"type": "asana", "token": "pat"}
    ).json()["spaces"]
    assert spaces == [
        {"key": "11", "name": "Firma / Migration"},
        {"key": "12", "name": "Firma / Betrieb"},
        {"key": "21", "name": "Labor / Test"},
    ]


def test_chat_filters_for_asana():
    names = [spec.name for spec in filters_for_source_type("Asana")]
    assert names == ["state", "assignee", "project", "section", "tag"]
    assert clean_filters(
        "asana", {"project": ["Migration"], "!tag": "cobol", "priority": "hoch"}
    ) == {
        "project": ("Migration",),
        "!tag": ("cobol",),
    }
