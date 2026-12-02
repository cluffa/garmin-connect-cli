"""Tests for the badge command group."""

import json

from typer.testing import CliRunner

from garmin_cli import client
from garmin_cli.cli import app

runner = CliRunner()


class FakeClient:
    def get_earned_badges(self):
        return [
            {"badgeName": "old", "badgeEarnedDate": "2026-01-01"},
            {"badgeName": "new", "badgeEarnedDate": "2026-07-01"},
            {"badgeName": "mid", "badgeEarnedDate": "2026-04-01"},
        ]

    def get_in_progress_badges(self):
        return [{"badgeName": "wip"}]

    def get_available_badge_challenges(self, start, limit):
        return [{"start": start, "limit": limit}]

    def get_adhoc_challenges(self, start, limit):
        return [{"start": start, "limit": limit}]

    def get_badge_challenges(self, start, limit):
        return [{"start": start, "limit": limit}]


def test_earned_sorted_newest_first(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["badge", "earned"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert [b["badgeName"] for b in data] == ["new", "mid", "old"]


def test_earned_respects_limit(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["badge", "earned", "--limit", "2"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert [b["badgeName"] for b in data] == ["new", "mid"]


def test_in_progress(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["badge", "in-progress"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0]["badgeName"] == "wip"


def test_available_passes_pagination(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["badge", "available", "--start", "3", "--limit", "5"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0] == {"start": 3, "limit": 5}


def test_adhoc_defaults(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["badge", "adhoc"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0] == {"start": 1, "limit": 20}


def test_challenges_defaults(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["badge", "challenges"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0] == {"start": 1, "limit": 20}


# ── Joined/virtual lists + join/leave (optIn/optOut endpoints)


class FakeClientChallenges(FakeClient):
    def get_non_completed_badge_challenges(self, start, limit):
        return [
            {
                "uuid": "UUID1",
                "badgeChallengeName": "December Run",
                "startDate": "2026-12-01T00:00:00.0",
                "endDate": "2026-12-31T23:59:59.0",
                "badgeProgressValue": 5.0,
                "badgeTargetValue": 50.0,
                "userJoined": True,
            }
        ]

    def get_available_badge_challenges(self, start, limit):
        return []

    def get_inprogress_virtual_challenges(self, start, limit):
        return []


def test_badge_joined_projects(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClientChallenges())
    result = runner.invoke(app, ["badge", "joined"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0]["uuid"] == "UUID1"
    assert data[0]["start"] == "2026-12-01"
    assert data[0]["joined"] is True


def test_badge_join_already_joined_short_circuits(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClientChallenges())
    called = []
    monkeypatch.setattr(client, "api_request", lambda *a, **k: called.append(a))
    result = runner.invoke(app, ["badge", "join", "UUID1"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"]["already_joined"] is True
    assert called == []


def test_badge_leave_calls_optout(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClientChallenges())
    calls = []

    def fake(method, path, **kwargs):
        calls.append((method, path))
        return None

    monkeypatch.setattr(client, "api_request", fake)
    result = runner.invoke(app, ["badge", "leave", "UUID1"])
    assert result.exit_code == 0
    assert calls[0] == ("POST", "/badgechallenge-service/badgeChallenge/UUID1/optOut")
