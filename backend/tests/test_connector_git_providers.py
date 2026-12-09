"""Verbindungstest, Repository- und Branch-Auswahl für GitHub, Bitbucket (Cloud/Server) und GitLab."""

import asyncio

import httpx
import pytest
from fastapi import HTTPException

from api import connectors
from api.schemas import ConnectorBranchesRequest, ConnectorReposRequest, ConnectorTestRequest

_REAL_CLIENT = httpx.AsyncClient


@pytest.fixture
def server(monkeypatch):
    """Antworten je (Host, Pfad); jede Anfrage wird mitgeschrieben."""
    routes, seen = {}, []

    def handler(request):
        seen.append(request)
        key = (request.url.host, request.url.path)
        if key not in routes:
            return httpx.Response(404, text="unbekannt")
        status, body, headers = routes[key]
        return httpx.Response(status, json=body, headers=headers or {})

    def make_client(*args, **kwargs):
        kwargs.pop("verify", None)
        return _REAL_CLIENT(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(connectors.httpx, "AsyncClient", make_client)

    def route(host, path, status=200, body=None, headers=None):
        routes[(host, path)] = (status, body if body is not None else {}, headers)

    route.seen = seen
    return route


def _test(**kwargs):
    return asyncio.run(connectors.test_connector(ConnectorTestRequest(token="t0ken", **kwargs)))


def _repos(**kwargs):
    return asyncio.run(
        connectors.get_connector_repos(ConnectorReposRequest(token="t0ken", **kwargs))
    )


def _branches(**kwargs):
    return asyncio.run(connectors.get_connector_branches(ConnectorBranchesRequest(**kwargs)))


def test_github_connection_and_listing(server):
    server("api.github.com", "/user")
    assert _test(type="github")["success"]
    assert server.seen[-1].headers["Authorization"] == "Bearer t0ken"
    server(
        "api.github.com",
        "/user/repos",
        body=[
            {"name": "app", "full_name": "org/app", "clone_url": "https://github.com/org/app.git"}
        ],
    )
    assert _repos(type="github") == [
        {"name": "app", "full_name": "org/app", "clone_url": "https://github.com/org/app.git"}
    ]
    server("api.github.com", "/repos/org/app", body={"default_branch": "main"})
    server("api.github.com", "/repos/org/app/branches", body=[{"name": "dev"}, {"name": "main"}])
    assert _branches(type="github", repo_name="org/app") == ["main", "dev"]


def test_github_errors_keep_the_provider_status(server):
    server("api.github.com", "/user", status=401, body={"message": "Bad credentials"})
    result = _test(type="github")
    assert not result["success"] and "401" in result["message"]
    server("api.github.com", "/user/repos", status=403)
    with pytest.raises(HTTPException) as error:
        _repos(type="github")
    assert error.value.status_code == 403


def test_bitbucket_server_uses_bearer_for_tokens_and_basic_auth_with_username(server):
    server("bb.intern", "/rest/api/1.0/projects")
    assert _test(type="bitbucket", url="https://bb.intern/")["success"]
    assert server.seen[-1].headers["Authorization"] == "Bearer t0ken"
    assert _test(type="bitbucket", url="https://bb.intern", username="max")["success"]
    assert server.seen[-1].headers["Authorization"].startswith("Basic ")


def test_bitbucket_server_lists_repositories_with_https_clone_urls(server):
    server(
        "bb.intern",
        "/rest/api/1.0/repos",
        body={
            "values": [
                {
                    "name": "Zahlung",
                    "slug": "pay",
                    "project": {"key": "FIN"},
                    "links": {
                        "clone": [
                            {"name": "ssh", "href": "ssh://git@bb.intern/fin/pay.git"},
                            {"name": "http", "href": "https://bb.intern/scm/fin/pay.git"},
                        ]
                    },
                }
            ]
        },
    )
    assert _repos(type="bitbucket", url="https://bb.intern") == [
        {
            "name": "Zahlung",
            "full_name": "FIN/pay",
            "clone_url": "https://bb.intern/scm/fin/pay.git",
        }
    ]
    server(
        "bb.intern",
        "/rest/api/1.0/projects/FIN/repos/pay",
        body={"defaultBranch": {"displayId": "master"}},
    )
    server(
        "bb.intern",
        "/rest/api/1.0/projects/FIN/repos/pay/branches",
        body={"values": [{"displayId": "feature"}, {"displayId": "master"}]},
    )
    assert _branches(type="bitbucket", url="https://bb.intern", repo_name="FIN/pay") == [
        "master",
        "feature",
    ]
    with pytest.raises(HTTPException) as error:
        _branches(type="bitbucket", url="https://bb.intern", repo_name="ohne-projekt")
    assert error.value.status_code == 400


def test_bitbucket_cloud_requires_a_username(server):
    assert "Username" in _test(type="bitbucket")["message"]
    with pytest.raises(HTTPException) as error:
        _repos(type="bitbucket")
    assert error.value.status_code == 400
    server("api.bitbucket.org", "/2.0/user")
    assert _test(type="bitbucket", username="max")["success"]
    server(
        "api.bitbucket.org",
        "/2.0/repositories",
        body={
            "values": [
                {
                    "name": "app",
                    "full_name": "team/app",
                    "links": {
                        "clone": [{"name": "https", "href": "https://bitbucket.org/team/app.git"}]
                    },
                }
            ]
        },
    )
    assert (
        _repos(type="bitbucket", username="max")[0]["clone_url"]
        == "https://bitbucket.org/team/app.git"
    )
    server("api.bitbucket.org", "/2.0/repositories/team/app", body={"mainbranch": {"name": "main"}})
    server(
        "api.bitbucket.org",
        "/2.0/repositories/team/app/refs/branches",
        body={"values": [{"name": "dev"}]},
    )
    assert _branches(type="bitbucket", repo_name="team/app") == ["main", "dev"]


def test_gitlab_pages_through_projects_and_marks_the_default_branch(server):
    server("gitlab.intern", "/api/v4/user")
    assert _test(type="gitlab", url="https://gitlab.intern")["success"]
    assert server.seen[-1].headers["Private-Token"] == "t0ken"
    server(
        "gitlab.intern",
        "/api/v4/projects",
        body=[
            {
                "name": "app",
                "path_with_namespace": "grp/app",
                "http_url_to_repo": "https://gitlab.intern/grp/app.git",
            }
        ],
    )
    assert _repos(type="gitlab", url="https://gitlab.intern")[0]["full_name"] == "grp/app"
    server(
        "gitlab.intern",
        "/api/v4/projects/grp/app/repository/branches",
        body=[{"name": "dev"}, {"name": "main", "default": True}],
    )
    assert _branches(
        type="gitlab", url="https://gitlab.intern", repo_name="grp/app", token="t"
    ) == [
        "main",
        "dev",
    ]
    with pytest.raises(HTTPException):
        _test(type="gitlab", url="https://user:pw@gitlab.intern")


def test_jira_reports_rejected_credentials_and_server_errors(server):
    assert "Server-URL" in _test(type="jira")["message"]
    assert "Server-URL" in _test(type="confluence")["message"]
    server("jira.intern", "/rest/api/2/project", status=403)
    assert "abgelehnt" in _test(type="jira", url="https://jira.intern")["message"]
    server("jira.intern", "/rest/api/2/project", status=500)
    assert "Jira-Fehler (500)" in _test(type="jira", url="https://jira.intern")["message"]


def test_unknown_types_and_copy_paste_errors_are_rejected_before_any_request(server):
    for call in (_test, _repos):
        with pytest.raises(HTTPException) as error:
            call(type="svn")
        assert error.value.status_code == 400
    with pytest.raises(HTTPException):
        _branches(type="svn", repo_name="x")
    cyrillic = _test(type="github", url="https://gitlab.сom")
    assert "kyrillisches" in cyrillic["message"]
    umlaut = asyncio.run(
        connectors.test_connector(ConnectorTestRequest(type="github", token="tökén"))
    )
    assert "Nicht-ASCII" in umlaut["message"]
    assert server.seen == []


def test_network_errors_become_readable_messages(monkeypatch):
    def failing(request):
        raise httpx.ConnectError("Name or service not known", request=request)

    def make_client(*args, **kwargs):
        kwargs.pop("verify", None)
        return _REAL_CLIENT(*args, transport=httpx.MockTransport(failing), **kwargs)

    monkeypatch.setattr(connectors.httpx, "AsyncClient", make_client)
    assert "Netzwerkfehler" in _test(type="github")["message"]
    with pytest.raises(HTTPException) as error:
        _repos(type="github")
    assert error.value.status_code == 500
    with pytest.raises(HTTPException) as error:
        _branches(type="github", repo_name="org/app")
    assert error.value.status_code == 500


def test_https_clone_falls_back_to_the_first_link():
    assert connectors._pick_https_clone({"links": {"clone": [{"href": "ssh://x"}]}}) == "ssh://x"
    assert connectors._pick_https_clone({}) == ""
