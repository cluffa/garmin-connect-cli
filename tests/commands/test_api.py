"""Tests for the raw api command group."""

import json

from typer.testing import CliRunner

from garmin_cli import client
from garmin_cli.cli import app

runner = CliRunner()


def test_api_get_passes_params(monkeypatch):
    calls = {}

    def fake(method, path, **kwargs):
        calls.update(method=method, path=path, kwargs=kwargs)
        return {"pong": True}

    monkeypatch.setattr(client, "api_request", fake)
    result = runner.invoke(app, ["api", "get", "/x/y", "--param", "a=1", "--param", "b=2"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"] == {"pong": True}
    assert calls["method"] == "GET"
    assert calls["kwargs"]["params"] == {"a": "1", "b": "2"}


def test_api_post_parses_json_body(monkeypatch):
    calls = {}

    def fake(method, path, **kwargs):
        calls.update(kwargs)
        return {"id": 5}

    monkeypatch.setattr(client, "api_request", fake)
    result = runner.invoke(app, ["api", "post", "/x", "--json", '{"a": 1}'])
    assert result.exit_code == 0
    assert calls["json"] == {"a": 1}


def test_api_post_rejects_bad_json(monkeypatch):
    monkeypatch.setattr(client, "api_request", lambda *a, **k: None)
    result = runner.invoke(app, ["api", "post", "/x", "--json", "not json"])
    assert result.exit_code == 2


def test_api_param_requires_equals(monkeypatch):
    monkeypatch.setattr(client, "api_request", lambda *a, **k: None)
    result = runner.invoke(app, ["api", "get", "/x", "--param", "nope"])
    assert result.exit_code == 2
