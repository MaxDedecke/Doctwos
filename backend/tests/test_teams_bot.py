"""Teams-Bot (O-049, E-24): Antworttext, Token-Prüfung, Eingang, Nutzerzuordnung, Befehle, Antwort und Feedback."""

import time

import pytest
from joserfc import jwt
from joserfc.jwk import RSAKey

from codena_models.database import BotConversation, ChatMessage, ChatSession, User
from services.chat_bot import core, render, teams, teams_auth
from services.chat_bot.settings import TeamsSettings, teams_settings

APP_ID = "00000000-aaaa-bbbb-cccc-000000000001"
TENANT = "11111111-2222-3333-4444-555555555555"
SERVICE_URL = "https://smba.trafficmanager.net/emea/"
SETTINGS = TeamsSettings(
    enabled=True, app_id=APP_ID, app_password="secret", tenant_id=TENANT, allow_code=False
)


# --- Antworttext ------------------------------------------------------------------------------


def test_strip_code_blocks_replaces_fenced_and_unclosed_blocks_but_keeps_inline_code():
    text = (
        "Programm `PAYCALC` rechnet so:\n```cobol\nCOMPUTE X = Y.\n```\nDanach:\n~~~\nMOVE A TO B"
    )
    out = render.strip_code_blocks(text)
    assert "COMPUTE" not in out and "MOVE A" not in out
    assert "`PAYCALC`" in out
    assert out.count(render.CODE_PLACEHOLDER) == 2


def test_render_answer_keeps_code_only_with_permission_and_limits_length():
    answer = "Kurz:\n```\nSECRET LINE\n```"
    assert (
        "SECRET LINE"
        not in render.render_answer(answer, [], allow_code=False, web_url=None, message_id=1).text
    )
    assert (
        "SECRET LINE"
        in render.render_answer(answer, [], allow_code=True, web_url=None, message_id=1).text
    )
    long = render.render_answer("x\n" * 20000, [], allow_code=False, web_url=None, message_id=1)
    assert long.truncated and len(long.text) <= render.MAX_ANSWER_CHARS + 5


def test_source_labels_cover_code_lines_insights_and_ci_runs():
    labels = render.source_labels(
        [
            {"file": "src/PAYCALC.cbl", "lines": [10, 20]},
            {"file": "src/PAYCALC.cbl", "lines": [10, 20]},
            {"file": "cpy/REC.cpy", "lines": [5, 5]},
            {"kind": "insight", "file": "insight:3", "title": "Rundung"},
            {"kind": "ci_build", "ci_build_id": 7},
        ]
    )
    assert labels == [
        "src/PAYCALC.cbl:10–20",
        "cpy/REC.cpy:5",
        "Erkenntnis „Rundung“",
        "CI-Lauf #7",
    ]


def test_settings_are_off_until_enabled(monkeypatch):
    for name in (
        "CODENA_TEAMS_BOT_ENABLED",
        "CODENA_TEAMS_APP_ID",
        "CODENA_TEAMS_APP_PASSWORD",
        "CODENA_TEAMS_TENANT_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    assert not teams_settings().enabled
    monkeypatch.setenv("CODENA_TEAMS_BOT_ENABLED", "true")
    assert teams_settings().enabled and not teams_settings().complete


# --- Token-Prüfung ----------------------------------------------------------------------------


@pytest.fixture
def signing_key(monkeypatch):
    key = RSAKey.generate_key(2048, parameters={"kid": "bf-1"})
    public = key.as_dict(private=False)
    public["endorsements"] = ["msteams"]

    async def fake_jwks(url, *, force=False):
        return {"keys": [public]}

    monkeypatch.setattr(teams_auth, "_fetch_jwks", fake_jwks)
    return key


def _token(key, **overrides):
    claims = {
        "iss": teams_auth.BOT_FRAMEWORK_ISSUER,
        "aud": APP_ID,
        "exp": int(time.time()) + 600,
        "nbf": int(time.time()) - 10,
        "serviceurl": SERVICE_URL,
        **overrides,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return "Bearer " + jwt.encode({"alg": "RS256", "kid": "bf-1"}, claims, key)


@pytest.mark.asyncio
async def test_inbound_token_accepts_valid_bot_framework_token(signing_key):
    claims = await teams_auth.verify_inbound_token(
        _token(signing_key), SETTINGS, channel_id="msteams", service_url=SERVICE_URL
    )
    assert claims["aud"] == APP_ID


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides,channel,service_url",
    [
        ({"aud": "other-app"}, "msteams", SERVICE_URL),
        ({"iss": "https://evil.example"}, "msteams", SERVICE_URL),
        ({"exp": int(time.time()) - 3600}, "msteams", SERVICE_URL),
        ({}, "webchat", SERVICE_URL),
        ({}, "msteams", "https://evil.example/"),
    ],
)
async def test_inbound_token_rejects_wrong_audience_issuer_expiry_channel_and_service_url(
    signing_key, overrides, channel, service_url
):
    with pytest.raises(teams_auth.TeamsAuthError):
        await teams_auth.verify_inbound_token(
            _token(signing_key, **overrides), SETTINGS, channel_id=channel, service_url=service_url
        )


@pytest.mark.asyncio
async def test_inbound_token_rejects_foreign_signature_and_missing_header(signing_key):
    foreign = RSAKey.generate_key(2048, parameters={"kid": "bf-1"})
    with pytest.raises(teams_auth.TeamsAuthError):
        await teams_auth.verify_inbound_token(
            _token(foreign), SETTINGS, channel_id="msteams", service_url=SERVICE_URL
        )
    with pytest.raises(teams_auth.TeamsAuthError):
        await teams_auth.verify_inbound_token(
            None, SETTINGS, channel_id="msteams", service_url=SERVICE_URL
        )


# --- Eingang ----------------------------------------------------------------------------------


def _enable(monkeypatch):
    monkeypatch.setenv("CODENA_TEAMS_BOT_ENABLED", "true")
    monkeypatch.setenv("CODENA_TEAMS_APP_ID", APP_ID)
    monkeypatch.setenv("CODENA_TEAMS_APP_PASSWORD", "secret")
    monkeypatch.setenv("CODENA_TEAMS_TENANT_ID", TENANT)


def _activity(text="Wer ruft PAYCALC?", conversation_type="personal", **extra):
    return {
        "type": "message",
        "id": "act-1",
        "channelId": "msteams",
        "serviceUrl": SERVICE_URL,
        "from": {"id": "29:user-1", "aadObjectId": "aad-1"},
        "recipient": {"id": "28:bot"},
        "conversation": {
            "id": "a:conv-1",
            "conversationType": conversation_type,
            "tenantId": TENANT,
        },
        "text": text,
        **extra,
    }


def test_endpoint_is_absent_while_bot_is_disabled(unauthenticated_client, monkeypatch):
    monkeypatch.delenv("CODENA_TEAMS_BOT_ENABLED", raising=False)
    assert unauthenticated_client.post("/bot/teams/messages", json=_activity()).status_code == 404


def test_endpoint_rejects_unsigned_and_accepts_signed_activity(
    unauthenticated_client, monkeypatch, signing_key
):
    _enable(monkeypatch)
    scheduled = []
    monkeypatch.setattr(
        teams, "schedule_activity", lambda settings, activity: scheduled.append(activity)
    )
    assert unauthenticated_client.post("/bot/teams/messages", json=_activity()).status_code == 401
    response = unauthenticated_client.post(
        "/bot/teams/messages", json=_activity(), headers={"Authorization": _token(signing_key)}
    )
    assert response.status_code == 200
    assert scheduled and scheduled[0]["text"] == "Wer ruft PAYCALC?"


# --- Kern und Adapter mit Datenbank -----------------------------------------------------------


@pytest.fixture
def bot_user(client, db_session):
    user = db_session.query(User).filter(User.email == "fixture-user@example.com").first()
    yield user
    db_session.query(BotConversation).filter(BotConversation.platform == teams.PLATFORM).delete()
    db_session.query(ChatSession).filter(ChatSession.owner_id == user.id).delete()
    db_session.commit()


class FakeConnector:
    def __init__(self, monkeypatch, email="Fixture-User@example.com"):
        self.sent: list[dict] = []
        self.updated: list[tuple[str, dict]] = []

        async def send(settings, service_url, conversation_id, activity):
            self.sent.append(activity)
            return f"msg-{len(self.sent)}"

        async def update(settings, service_url, conversation_id, activity_id, activity):
            self.updated.append((activity_id, activity))
            return True

        async def member(settings, service_url, conversation_id, member_id):
            return email

        monkeypatch.setattr(teams, "send_activity", send)
        monkeypatch.setattr(teams, "update_activity", update)
        monkeypatch.setattr(teams, "member_email", member)

    def texts(self) -> list[str]:
        return [a.get("text") for a in self.sent if a.get("type") == "message" and a.get("text")]


def test_find_user_by_email_requires_exactly_one_active_match(bot_user, db_session):
    assert core.find_user_by_email(db_session, "FIXTURE-USER@example.com").id == bot_user.id
    assert core.find_user_by_email(db_session, "") is None
    twin = User(username="teams-bot-twin", email="fixture-user@example.com", password_hash="x")
    db_session.add(twin)
    db_session.commit()
    try:
        assert core.find_user_by_email(db_session, "fixture-user@example.com") is None
    finally:
        db_session.delete(twin)
        db_session.commit()


@pytest.mark.asyncio
async def test_channel_messages_and_foreign_tenants_get_no_content(
    bot_user, db_session, monkeypatch
):
    connector = FakeConnector(monkeypatch)
    await teams.handle_activity(db_session, SETTINGS, _activity(conversation_type="channel"))
    assert connector.texts() == [teams.PERSONAL_ONLY_TEXT]
    foreign = _activity()
    foreign["conversation"]["tenantId"] = "other-tenant"
    await teams.handle_activity(db_session, SETTINGS, foreign)
    assert len(connector.sent) == 1


@pytest.mark.asyncio
async def test_unknown_email_gets_no_answer(bot_user, db_session, monkeypatch):
    connector = FakeConnector(monkeypatch, email="nobody@example.com")
    await teams.handle_activity(db_session, SETTINGS, _activity())
    assert connector.texts() == [teams.UNKNOWN_USER_TEXT]


@pytest.mark.asyncio
async def test_project_command_binds_visible_project(
    bot_user, db_session, monkeypatch, test_project
):
    connector = FakeConnector(monkeypatch)
    await teams.handle_activity(db_session, SETTINGS, _activity(text="projekt test project"))
    assert "Test Project" in connector.texts()[-1]
    conv = core.get_conversation(db_session, teams.PLATFORM, "a:conv-1")
    assert conv.project_id == test_project and conv.user_id == bot_user.id
    await teams.handle_activity(db_session, SETTINGS, _activity(text="projekt gibtsnicht"))
    assert "Kein sichtbares Projekt" in connector.texts()[-1]
    await teams.handle_activity(db_session, SETTINGS, _activity(text="projekt alle"))
    db_session.refresh(conv)
    assert conv.project_id is None


@pytest.mark.asyncio
async def test_question_replaces_placeholder_with_card_without_code_and_feedback_is_stored(
    bot_user, db_session, monkeypatch
):
    connector = FakeConnector(monkeypatch)

    def fake_turn(db, user, request, profile, turn, started_at):
        async def events():
            yield {"type": "session", "session_id": turn.session.id}
            yield {"type": "answer", "content": "PAYCALC ruft RATES.\n```cobol\nCALL 'RATES'.\n```"}
            yield {"type": "sources", "sources": [{"file": "src/PAYCALC.cbl", "lines": [42, 42]}]}
            message = ChatMessage(
                session_id=turn.session.id, role="assistant", content="PAYCALC ruft RATES."
            )
            db.add(message)
            db.commit()
            yield {"type": "message_saved", "message_id": message.id}

        return events()

    monkeypatch.setattr(core, "run_chat_turn", fake_turn)
    monkeypatch.setattr(core, "select_chat_profile", lambda db, profile_id: object())
    await teams.handle_activity(db_session, SETTINGS, _activity())

    assert connector.texts()[-1] == teams.THINKING_TEXT
    placeholder_id, card_activity = connector.updated[-1]
    assert placeholder_id == f"msg-{len(connector.sent)}"
    card = card_activity["attachments"][0]["content"]
    flat = str(card)
    assert "CALL 'RATES'" not in flat and "src/PAYCALC.cbl:42" in flat
    session = db_session.query(ChatSession).filter(ChatSession.owner_id == bot_user.id).one()
    open_url = next(a for a in card["actions"] if a["type"] == "Action.OpenUrl")
    assert open_url["url"].endswith(f"/?chat={session.uuid}")
    vote = next(
        a for a in card["actions"] if a["type"] == "Action.Submit" and a["data"]["vote"] == "up"
    )

    await teams.handle_activity(db_session, SETTINGS, _activity(text="", value=vote["data"]))
    message = db_session.get(ChatMessage, vote["data"]["message_id"])
    db_session.refresh(message)
    assert message.feedback == "up"
    assert connector.texts()[-1] == "Danke für die Bewertung."


def test_feedback_on_foreign_answer_is_refused(bot_user, db_session):
    other = User(username="teams-bot-other", email="other-bot@example.com", password_hash="x")
    db_session.add(other)
    db_session.commit()
    session = ChatSession(title="fremd", owner_id=other.id)
    db_session.add(session)
    db_session.commit()
    message = ChatMessage(session_id=session.id, role="assistant", content="x")
    db_session.add(message)
    db_session.commit()
    try:
        assert "anderen Gespräch" in core.apply_feedback(db_session, bot_user, message.id, "down")
        db_session.refresh(message)
        assert message.feedback is None
    finally:
        db_session.delete(session)
        db_session.delete(other)
        db_session.commit()
