from codena_models.database import Team


def test_admin_teams_operations(client, db_session):
    # Der client-Fixture-Nutzer hat role="superuser" (siehe conftest).

    # Clean up any leftover team from previous runs
    db_session.query(Team).filter(Team.name == "TestTeamX").delete()
    db_session.commit()

    try:
        # Create team
        res = client.post("/teams?name=TestTeamX")
        assert res.status_code == 200
        team_id = res.json()["id"]

        # List teams
        res = client.get("/teams")
        assert res.status_code == 200
        assert any(t["id"] == team_id for t in res.json())

        # Get members (initially empty)
        res = client.get(f"/teams/{team_id}/members")
        assert res.status_code == 200
        assert res.json() == []

        # Mitglieder tragen den Avatar-Schlüssel, damit der Teams-Tab dasselbe Bild zeigt wie die Sidebar.
        me = client.get("/auth/me").json()
        assert (
            client.post(f"/teams/{team_id}/members", params={"user_id": me["id"]}).status_code
            == 200
        )
        (member,) = client.get(f"/teams/{team_id}/members").json()
        assert member["username"] == me["username"]
        assert member["avatar_seed"] == me["avatar_seed"]

        # Delete team
        res = client.delete(f"/teams/{team_id}")
        assert res.status_code == 200

    finally:
        db_session.query(Team).filter(Team.name == "TestTeamX").delete()
        db_session.commit()
