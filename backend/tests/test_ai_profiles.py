import pytest
from codena_models.database import AIProfile, AISettings
from services.ai_settings import apply_profile


class _ReachableResponse:
    is_success = True

    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _ProfileTestClient:
    def __init__(self, calls):
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def get(self, url, headers):
        self.calls.append((url, headers))
        if url.endswith("/api/tags"):
            return _ReachableResponse({"models": [{"name": "qwen3-embedding:4b"}]})
        return _ReachableResponse({"data": [{"id": "qwen3:32b"}]})


def _payload(**overrides):
    data = {
        "name": "Remote GPU",
        "kind": "remote",
        "provider": "openai",
        "protocol": "openai_chat",
        "llm_model": "qwen3:32b",
        "llm_base_url": "https://gpu.internal:11434/v1",
        "llm_path": "/chat/completions",
        "llm_api_key": "chat-secret",
        "embedding_provider": "ollama",
        "embedding_model": "qwen3-embedding:4b",
        "embedding_base_url": "https://gpu.internal:11434",
        "embedding_path": "/api/embed",
        "embedding_api_key": "embedding-secret",
        "embedding_dimension": 1024,
        "embedding_context_length": 8192,
        "llm_context_length": 16384,
    }
    data.update(overrides)
    return data


def test_profiles_are_server_side_and_secrets_are_redacted(client, db_session):
    response = client.post("/ai-profiles", json=_payload())
    assert response.status_code == 201, response.text
    profile_id = response.json()["id"]
    assert response.json()["llm_api_key_set"] is True
    assert "chat-secret" not in response.text

    listed = client.get("/ai-profiles")
    profile = next(item for item in listed.json()["profiles"] if item["id"] == profile_id)
    assert profile["kind"] == "remote"
    assert profile["protocol"] == "openai_chat"
    assert profile["embedding_path"] == "/api/embed"
    assert "embedding-secret" not in listed.text

    db_session.query(AIProfile).filter(AIProfile.id == profile_id).delete()
    db_session.commit()


def test_remote_openai_compatible_profile_is_not_cloud_gated(client, db_session, monkeypatch):
    created = client.post("/ai-profiles", json=_payload()).json()
    monkeypatch.setattr("api.system.cfg.cloud_llm_allowed", lambda: False)
    response = client.post(f"/ai-profiles/{created['id']}/activate")
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is True

    # Ohne Bootstrap-Profil (Standard-Stack ohne LLM-Container) gibt es kein lokales Profil zum Zurückschalten.
    local = db_session.query(AIProfile).filter(AIProfile.kind == "local").first()
    settings = db_session.query(AISettings).order_by(AISettings.id).first()
    if local is not None:
        apply_profile(settings, local)
    else:
        settings.active_profile_id = None
    db_session.commit()
    db_session.query(AIProfile).filter(AIProfile.id == created["id"]).delete()
    db_session.commit()


def test_cloud_profile_requires_deployment_opt_in(client, db_session, monkeypatch):
    created = client.post(
        "/ai-profiles",
        json=_payload(
            name="OpenAI",
            kind="cloud",
            provider="openai",
            protocol="openai_responses",
            llm_model="gpt-6-astra",
            llm_base_url="https://api.openai.com/v1",
            llm_path="/responses",
        ),
    ).json()
    monkeypatch.setattr("api.system.cfg.cloud_llm_allowed", lambda: False)
    response = client.post(f"/ai-profiles/{created['id']}/activate")
    assert response.status_code == 403
    db_session.query(AIProfile).filter(AIProfile.id == created["id"]).delete()
    db_session.commit()


def test_system_and_active_profiles_cannot_be_deleted(client, db_session):
    settings = db_session.query(AISettings).order_by(AISettings.id).first()
    profile = db_session.query(AIProfile).filter(AIProfile.id == settings.active_profile_id).first()
    created = None
    if profile is None:
        # Standard-Stack ohne Bootstrap-Profil: das erste angelegte Profil wird aktiv.
        created = client.post("/ai-profiles", json=_payload()).json()
        profile = db_session.query(AIProfile).filter(AIProfile.id == created["id"]).first()
    response = client.delete(f"/ai-profiles/{profile.id}")
    assert response.status_code == 409
    if created is not None:
        settings = db_session.query(AISettings).order_by(AISettings.id).first()
        settings.active_profile_id = None
        db_session.commit()
        db_session.query(AIProfile).filter(AIProfile.id == created["id"]).delete()
        db_session.commit()


def test_profile_update_preserves_omitted_secret(client, db_session):
    created = client.post("/ai-profiles", json=_payload()).json()
    profile_id = created["id"]
    response = client.patch(f"/ai-profiles/{profile_id}", json={"name": "Renamed"})
    assert response.status_code == 200
    profile = db_session.query(AIProfile).filter(AIProfile.id == profile_id).first()
    assert profile.llm_api_key == "chat-secret"
    db_session.delete(profile)
    db_session.commit()


def test_profile_test_checks_chat_and_embedding_endpoints_separately(
    client, db_session, monkeypatch
):
    from services.ai_settings import get_settings

    created = client.post("/ai-profiles", json=_payload()).json()
    # Ohne aktives Embedding-Profil sind die Embedding-Angaben des Chat-Profils der Rückfall und werden geprüft.
    settings = get_settings(db_session)
    previous_embedding_profile = settings.active_embedding_profile_id
    settings.active_embedding_profile_id = None
    db_session.commit()
    calls = []
    monkeypatch.setattr("api.system.httpx.AsyncClient", lambda **_kwargs: _ProfileTestClient(calls))

    response = client.post(f"/ai-profiles/{created['id']}/test")
    settings.active_embedding_profile_id = previous_embedding_profile
    db_session.commit()

    assert response.status_code == 200, response.text
    assert response.json() == {
        "ok": True,
        "chat": "reachable",
        "embedding": "reachable",
    }
    assert calls == [
        (
            "https://gpu.internal:11434/v1/models",
            {"Content-Type": "application/json", "Authorization": "Bearer chat-secret"},
        ),
        (
            "https://gpu.internal:11434/api/tags",
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer embedding-secret",
            },
        ),
    ]
    db_session.query(AIProfile).filter(AIProfile.id == created["id"]).delete()
    db_session.commit()


def test_profile_test_rejects_reachable_endpoint_without_configured_model(
    client, db_session, monkeypatch
):
    created = client.post("/ai-profiles", json=_payload()).json()

    class _WrongModelClient(_ProfileTestClient):
        async def get(self, url, headers):
            self.calls.append((url, headers))
            if url.endswith("/api/tags"):
                return _ReachableResponse({"models": [{"name": "qwen3-embedding:4b"}]})
            return _ReachableResponse({"data": [{"id": "a-different-model"}]})

    calls = []
    monkeypatch.setattr("api.system.httpx.AsyncClient", lambda **_kwargs: _WrongModelClient(calls))
    response = client.post(f"/ai-profiles/{created['id']}/test")

    assert response.status_code == 502
    assert "nicht verfügbar" in response.json()["detail"]
    assert "qwen3:32b" in response.json()["detail"]
    db_session.query(AIProfile).filter(AIProfile.id == created["id"]).delete()
    db_session.commit()


def test_llamacpp_profile_and_serving_limits_round_trip(client, db_session):
    created = client.post(
        "/ai-profiles",
        json=_payload(
            name="llama.cpp",
            provider="llamacpp",
            llm_base_url="http://llamacpp:8080/v1",
            llm_max_concurrency=4,
            llm_temperature=0.2,
        ),
    )
    assert created.status_code == 201, created.text
    profile = created.json()
    assert (profile["llm_max_concurrency"], profile["llm_temperature"]) == (4, 0.2)

    # Explizites null stellt den globalen Standard wieder her.
    reset = client.patch(
        f"/ai-profiles/{profile['id']}", json={"llm_max_concurrency": None, "llm_temperature": None}
    )
    assert reset.status_code == 200, reset.text
    assert (reset.json()["llm_max_concurrency"], reset.json()["llm_temperature"]) == (None, None)

    db_session.query(AIProfile).filter(AIProfile.id == profile["id"]).delete()
    db_session.commit()


def test_llamacpp_profile_requires_remote_chat_completions(client):
    response = client.post("/ai-profiles", json=_payload(provider="llamacpp", kind="cloud"))
    assert response.status_code == 400
    assert "llama.cpp" in response.json()["detail"]


def test_serving_limits_are_validated(client):
    assert client.post("/ai-profiles", json=_payload(llm_max_concurrency=1)).status_code == 400
    assert client.post("/ai-profiles", json=_payload(llm_temperature=2.5)).status_code == 400


def test_remote_chat_profile_needs_no_embedding_settings(client, db_session):
    """Embeddings kommen aus eigenen Embedding-Profilen; ein Remote-Chat-Profil braucht nur seinen Chat-Endpunkt."""
    payload = {
        key: value
        for key, value in _payload(llm_base_url="http://host.docker.internal:8082/v1").items()
        if not key.startswith("embedding_")
    }
    response = client.post("/ai-profiles", json=payload)
    assert response.status_code == 201, response.text
    profile = db_session.query(AIProfile).filter(AIProfile.id == response.json()["id"]).one()
    assert profile.embedding_base_url is None

    db_session.delete(profile)
    db_session.commit()


def test_profile_test_skips_chat_profile_embedding_when_an_embedding_profile_is_active(
    client, db_session, monkeypatch
):
    """Bei aktivem Embedding-Profil wirkt die Embedding-URL am Chat-Profil nicht; sie wird nicht mitgeprüft."""
    from codena_models.database import EmbeddingProfile
    from services.ai_settings import get_settings

    created = client.post("/ai-profiles", json=_payload()).json()
    embedding = EmbeddingProfile(
        name="Embedding",
        provider="ollama",
        model="bge-m3",
        base_url="http://ollama:11434",
        path="/api/embed",
        dimension=1024,
        context_length=8192,
    )
    db_session.add(embedding)
    db_session.flush()
    settings = get_settings(db_session)
    previous = settings.active_embedding_profile_id
    settings.active_embedding_profile_id = embedding.id
    db_session.commit()
    calls = []
    monkeypatch.setattr("api.system.httpx.AsyncClient", lambda **_kwargs: _ProfileTestClient(calls))
    try:
        response = client.post(f"/ai-profiles/{created['id']}/test")
        assert response.status_code == 200, response.text
        assert [url for url, _headers in calls] == ["https://gpu.internal:11434/v1/models"]
    finally:
        settings.active_embedding_profile_id = previous
        db_session.query(AIProfile).filter(AIProfile.id == created["id"]).delete()
        db_session.delete(embedding)
        db_session.commit()


def test_ollama_model_without_tag_matches_its_latest_tag():
    """`ollama cp … bge-m3` legt `bge-m3:latest` an; der Profiltest darf das nicht als fehlend melden."""
    import httpx

    from api.system import _require_discovered_model

    tags = httpx.Response(
        200, json={"models": [{"name": "bge-m3:latest"}, {"name": "qwen3-coder:30b"}]}
    )
    _require_discovered_model(tags, "bge-m3", "ollama", "embedding")
    with pytest.raises(ValueError):
        _require_discovered_model(tags, "qwen3:8b", "ollama", "chat")
