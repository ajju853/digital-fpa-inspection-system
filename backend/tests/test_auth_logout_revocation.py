"""Item 1 (backend): logout must revoke the refresh-token family.

POST /auth/logout already revokes the family server-side; these tests pin
that contract so a client that forgets to call logout (or a future refactor)
cannot silently resurrect a logged-out session:
- refresh after logout -> 401
- a second independent login (different family) survives the first logout
- presenting another user's refresh token at logout revokes nobody
"""
from tests.conftest import login


def _logout(client, session, refresh_token=None):
    return client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {session['access_token']}"},
        json={"refresh_token": refresh_token or session["refresh_token"]})


def _refresh(client, refresh_token):
    return client.post("/api/v1/auth/refresh",
                       json={"refresh_token": refresh_token})


def test_refresh_after_logout_is_401(client):
    session = login(client, "inspector01")
    out = _logout(client, session)
    assert out.status_code == 200, out.text
    refreshed = _refresh(client, session["refresh_token"])
    assert refreshed.status_code == 401, refreshed.text


def test_second_independent_session_survives_first_logout(client):
    first = login(client, "inspector01")
    second = login(client, "inspector01")
    assert first["refresh_token"] != second["refresh_token"]

    assert _logout(client, first).status_code == 200
    assert _refresh(client, first["refresh_token"]).status_code == 401

    refreshed = _refresh(client, second["refresh_token"])
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["refresh_token"] != second["refresh_token"]


def test_logout_with_another_users_refresh_token_revokes_nobody(client):
    victim = login(client, "qe01")
    attacker = login(client, "inspector01")

    # Authenticated as attacker, presenting the victim's refresh token:
    # logout stays a no-op for both families (no cross-user revocation).
    out = _logout(client, attacker, refresh_token=victim["refresh_token"])
    assert out.status_code == 200, out.text

    victim_refreshed = _refresh(client, victim["refresh_token"])
    assert victim_refreshed.status_code == 200, victim_refreshed.text
    attacker_refreshed = _refresh(client, attacker["refresh_token"])
    assert attacker_refreshed.status_code == 200, attacker_refreshed.text


def test_logout_with_expired_or_missing_access_token_still_revokes(client):
    """FPA-QA-004: web tab sat open past access-token expiry, then logout.
    Refresh-token possession alone must revoke the family — previously the
    401 was swallowed and the session stayed revivable."""
    for headers in ({}, {"Authorization": "Bearer expired-or-invalid"}):
        session = login(client, "inspector01")
        out = client.post("/api/v1/auth/logout", headers=headers,
                          json={"refresh_token": session["refresh_token"]})
        assert out.status_code == 200, out.text
        assert _refresh(client, session["refresh_token"]).status_code == 401
