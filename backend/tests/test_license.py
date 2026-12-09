"""Testlizenz: Signatur, Ablauf mit Nachfrist, zurückgestellte Uhr, Sperre und Einspielen."""

import base64
from datetime import date, datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from codena_models import licensing
from codena_models.database import LicenseState
from codena_models.license_state import LICENSE_STATE_ID, load_status
from codena_models.licensing import LicenseError, evaluate, parse_license, sign_license
from core import license_gate

KEY = Ed25519PrivateKey.generate()
KEY_ID = "test-key"
KEYS = {
    KEY_ID: base64.b64encode(
        KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ).decode()
}
NOW = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)


def _license(until=date(2026, 12, 31), *, issued=NOW - timedelta(days=1), grace=7, **kwargs) -> str:
    return sign_license(
        KEY,
        KEY_ID,
        customer="Test GmbH",
        valid_until=until,
        issued_at=issued,
        grace_days=grace,
        **kwargs,
    )


def _eval(text, now=NOW, witness=None, required=False):
    return evaluate(text, now=now, witness=witness, required=required, keys=KEYS)


def test_signed_license_round_trip():
    lic = parse_license(_license(), KEYS)
    assert lic.customer == "Test GmbH"
    assert lic.kind == "trial"
    assert lic.valid_until == date(2026, 12, 31)


def test_tampered_payload_is_rejected():
    import json

    envelope = json.loads(_license())
    other = json.loads(_license(until=date(2030, 1, 1)))
    envelope["payload"] = other["payload"]
    with pytest.raises(LicenseError, match="Signatur"):
        parse_license(json.dumps(envelope), KEYS)


def test_unknown_key_is_rejected():
    with pytest.raises(LicenseError, match="unbekannten Schlüssel"):
        parse_license(_license(), {})


def test_trial_without_end_date_cannot_be_signed():
    with pytest.raises(LicenseError):
        sign_license(KEY, KEY_ID, customer="X", valid_until=None, kind="trial")


@pytest.mark.parametrize(
    "now, state, mode",
    [
        (datetime(2026, 12, 5, tzinfo=timezone.utc), "valid", "full"),
        (datetime(2026, 12, 20, tzinfo=timezone.utc), "expiring", "full"),
        (datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc), "expiring", "full"),
        (datetime(2027, 1, 1, tzinfo=timezone.utc), "grace", "full"),
        (datetime(2027, 1, 7, 23, 0, tzinfo=timezone.utc), "grace", "full"),
        (datetime(2027, 1, 8, tzinfo=timezone.utc), "expired", "locked"),
    ],
)
def test_expiry_and_grace(now, state, mode):
    status = _eval(_license(), now=now)
    assert (status.state, status.mode) == (state, mode)


def test_days_left_counts_until_lock():
    status = _eval(_license(), now=datetime(2026, 12, 30, tzinfo=timezone.utc))
    assert status.days_left == 9


def test_full_license_without_end_date_stays_valid():
    status = _eval(_license(until=None, kind="full"), now=datetime(2040, 1, 1, tzinfo=timezone.utc))
    assert status.state == "valid"
    assert status.days_left is None


def test_not_yet_valid():
    status = _eval(_license(valid_from=date(2026, 12, 10)))
    assert status.state == "not_yet_valid"
    assert status.locked


def test_missing_license_locks_only_required_builds():
    assert _eval(None, required=False).state == "unlicensed"
    assert _eval(None, required=True).state == "missing"
    assert _eval(None, required=True).locked


def test_invalid_text_locks():
    assert _eval("kein json").state == "invalid"


def test_clock_set_back_before_witness_locks():
    witness = datetime(2027, 1, 20, tzinfo=timezone.utc)
    status = _eval(_license(), now=datetime(2026, 12, 10, tzinfo=timezone.utc), witness=witness)
    assert status.state == "clock_rollback"
    assert status.locked


def test_clock_before_issue_date_locks():
    status = _eval(
        _license(issued=datetime(2026, 12, 20, tzinfo=timezone.utc), valid_from=date(2026, 12, 1))
    )
    assert status.state == "clock_rollback"


def test_small_clock_drift_uses_latest_witness():
    witness = datetime(2027, 1, 8, 2, 0, tzinfo=timezone.utc)
    status = _eval(
        _license(), now=datetime(2027, 1, 7, 23, 0, tzinfo=timezone.utc), witness=witness
    )
    assert status.state == "expired"


# --- Datenbank, API und Sperre -------------------------------------------------


@pytest.fixture
def trusted_test_key(monkeypatch):
    monkeypatch.setitem(licensing.TRUSTED_KEYS, KEY_ID, KEYS[KEY_ID])
    monkeypatch.setattr(licensing, "license_required", lambda: False)
    license_gate.license_cache.invalidate()
    yield
    license_gate.license_cache.invalidate()


@pytest.fixture
def clean_license_row(db_session):
    db_session.query(LicenseState).delete()
    db_session.commit()
    yield
    db_session.query(LicenseState).delete()
    db_session.commit()
    license_gate.license_cache.invalidate()


def test_admin_installs_license(client, db_session, trusted_test_key, clean_license_row):
    text = sign_license(
        KEY, KEY_ID, customer="Test GmbH", valid_until=date.today() + timedelta(days=60)
    )
    response = client.put("/license", json={"license": text})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "valid"
    assert body["customer"] == "Test GmbH"
    db_session.expire_all()
    row = db_session.get(LicenseState, LICENSE_STATE_ID)
    assert row.clock_high_water is not None
    assert client.get("/license/status").json()["state"] == "valid"


def test_expired_or_forged_license_is_not_installed(client, trusted_test_key, clean_license_row):
    expired = sign_license(
        KEY,
        KEY_ID,
        customer="Alt",
        valid_from=date(2020, 1, 1),
        valid_until=date(2020, 1, 31),
        issued_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
        grace_days=0,
    )
    assert client.put("/license", json={"license": expired}).status_code == 422
    assert client.put("/license", json={"license": "{}"}).status_code == 422


def test_members_cannot_install_license(member_client, trusted_test_key, clean_license_row):
    text = sign_license(
        KEY, KEY_ID, customer="Test GmbH", valid_until=date.today() + timedelta(days=60)
    )
    assert member_client.put("/license", json={"license": text}).status_code == 403


def test_high_water_mark_only_rises(db_session, trusted_test_key, clean_license_row):
    text = sign_license(
        KEY, KEY_ID, customer="Test GmbH", valid_until=date.today() + timedelta(days=60)
    )
    later = datetime.now(timezone.utc) + timedelta(days=3)
    db_session.add(LicenseState(id=LICENSE_STATE_ID, license_text=text, clock_high_water=later))
    db_session.commit()
    status = load_status(db_session, now=later - timedelta(days=2))
    assert status.state == "clock_rollback"
    db_session.expire_all()
    assert db_session.get(LicenseState, LICENSE_STATE_ID).clock_high_water == later


def test_reinstalling_old_license_does_not_reset_clock(
    client, db_session, trusted_test_key, clean_license_row
):
    until = date.today() + timedelta(days=60)
    old = sign_license(
        KEY,
        KEY_ID,
        customer="Test GmbH",
        valid_until=until,
        issued_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    db_session.add(
        LicenseState(
            id=LICENSE_STATE_ID,
            license_text=old,
            clock_high_water=datetime.now(timezone.utc) + timedelta(days=5),
        )
    )
    db_session.commit()
    assert client.put("/license", json={"license": old}).status_code == 422

    # Eine frisch ausgestellte Lizenz hebt die Sperre wegen der zuvor vorgestellten Uhr auf.
    fresh = sign_license(KEY, KEY_ID, customer="Test GmbH", valid_until=until)
    response = client.put("/license", json={"license": fresh})
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "valid"


def _locked_status():
    return evaluate(None, now=NOW, required=True, keys=KEYS)


def test_locked_license_blocks_api_but_not_login_or_license(client, monkeypatch):
    monkeypatch.setattr(license_gate.license_cache, "get", _locked_status)
    blocked = client.get("/projects")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == license_gate.LOCKED_CODE
    assert blocked.json()["license"]["state"] == "missing"
    assert client.get("/auth/me").status_code == 200
    assert client.get("/license/status").status_code == 200
    assert client.get("/config/branding").status_code == 200
    assert client.post("/mcp", json={}).status_code == 403


def test_locked_response_keeps_cors_headers(client, monkeypatch):
    import core.config as cfg

    monkeypatch.setattr(license_gate.license_cache, "get", _locked_status)
    response = client.get("/projects", headers={"Origin": cfg.FRONTEND_URL})
    assert response.status_code == 403
    assert response.headers.get("access-control-allow-origin") == cfg.FRONTEND_URL


def test_unlocked_license_lets_requests_through(client, monkeypatch):
    monkeypatch.setattr(
        license_gate.license_cache, "get", lambda: evaluate(None, now=NOW, required=False)
    )
    assert client.get("/projects").status_code == 200
