"""Tests for the event command group."""

import json

from typer.testing import CliRunner

from garmin_cli import client
from garmin_cli.cli import app

runner = CliRunner()

EVENT = {
    "id": 123,
    "eventName": "Test 5K",
    "date": "2027-03-06",
    "eventType": "running",
    "race": True,
    "eventTimeLocal": {"startTimeHhMm": "09:00", "timeZoneId": "America/New_York"},
    "location": "Richwood, OH",
    "completionTarget": {"value": 5000.0, "unit": "meter", "unitType": "distance"},
    "eventCustomization": {"customGoal": {"value": 1500.0, "unit": "second", "unitType": "time"}, "isPrimaryEvent": False},
    "eventPrivacy": {"label": "PRIVATE"},
}


def _fake_api(store):
    def fake(method, path, **kwargs):
        store.append((method, path, kwargs))
        if method == "GET" and path == "/calendar-service/events":
            return [EVENT]
        if method == "GET":
            return EVENT
        if method == "POST":
            return {**EVENT, "id": 999}
        return None

    return fake


def test_event_list_projects(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api_request", _fake_api(calls))
    result = runner.invoke(app, ["event", "list"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0]["name"] == "Test 5K"
    assert data[0]["distance_m"] == 5000.0
    assert data[0]["goal_time_s"] == 1500.0
    assert data[0]["start_time"] == "09:00"


def test_event_create_builds_payload(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api_request", _fake_api(calls))
    result = runner.invoke(
        app,
        [
            "event", "create", "--name", "Test 5K", "--date", "2027-03-06",
            "--type", "running", "--distance", "5", "--goal-time", "25:00",
            "--start", "09:00", "--tz", "America/New_York",
        ],
    )
    assert result.exit_code == 0, result.stdout
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/calendar-service/event")
    payload = kwargs["json"]
    assert payload["eventName"] == "Test 5K"
    assert payload["completionTarget"] == {"value": 5000.0, "unit": "meter", "unitType": "distance"}
    assert payload["eventCustomization"]["customGoal"]["value"] == 1500.0
    assert payload["eventTimeLocal"] == {"startTimeHhMm": "09:00", "timeZoneId": "America/New_York"}


def test_event_create_start_needs_tz(monkeypatch):
    monkeypatch.setattr(client, "api_request", _fake_api([]))
    result = runner.invoke(
        app, ["event", "create", "--name", "X", "--date", "2027-03-06", "--start", "09:00"]
    )
    assert result.exit_code == 2


TIME_EVENT = {
    **EVENT,
    "id": 124,
    "eventName": "Test Timed Race",
    "completionTarget": {"value": 28800.0, "unit": "second", "unitType": "time"},
    "eventCustomization": {"customGoal": None, "isPrimaryEvent": False},
}


def _fake_api_time(store):
    def fake(method, path, **kwargs):
        store.append((method, path, kwargs))
        if method == "GET" and path == "/calendar-service/events":
            return [TIME_EVENT]
        if method == "GET":
            return TIME_EVENT
        if method == "POST":
            return {**TIME_EVENT, "id": 999}
        return None

    return fake


def test_event_list_projects_time_target(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api_request", _fake_api_time(calls))
    result = runner.invoke(app, ["event", "list"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0]["duration_s"] == 28800.0
    assert data[0]["distance_m"] is None
    assert data[0]["goal_time_s"] is None


def test_event_create_duration_builds_time_target(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api_request", _fake_api(calls))
    result = runner.invoke(
        app,
        [
            "event", "create", "--name", "Test Timed Race", "--date", "2027-06-12",
            "--duration", "8:00:00",
        ],
    )
    assert result.exit_code == 0, result.stdout
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/calendar-service/event")
    payload = kwargs["json"]
    assert payload["completionTarget"] == {"value": 28800.0, "unit": "second", "unitType": "time"}
    assert "eventCustomization" not in payload


def test_event_create_distance_and_duration_conflict(monkeypatch):
    monkeypatch.setattr(client, "api_request", _fake_api([]))
    result = runner.invoke(
        app,
        [
            "event", "create", "--name", "X", "--date", "2027-03-06",
            "--distance", "5", "--duration", "8:00:00",
        ],
    )
    assert result.exit_code == 2


def test_event_delete(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "api_request", _fake_api(calls))
    result = runner.invoke(app, ["event", "delete", "123"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"] == {"deleted": 123}
    assert calls[0][0] == "DELETE"
