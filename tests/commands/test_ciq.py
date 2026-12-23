"""Tests for the Connect IQ developer command group."""

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from typer.testing import CliRunner

from garmin_cli import ciq
from garmin_cli.cli import app

runner = CliRunner()

DEVICE_ROWS = [
    {
        "name": "fenix8solar51mm",
        "displayName": "fenix 8 Solar 51mm",
        "group": "fenix8",
        "partNumber": "006-B4536-00",
        "ciqInfoFileExists": True,
        "lastUpdateTime": "2026-12-01T00:00:00Z",
        "upcoming": False,
    },
    {
        "name": "fenix8solar51mm",
        "displayName": "fenix 8 Solar 51mm",
        "group": "fenix8",
        "partNumber": "006-B4805-00",
        "ciqInfoFileExists": True,
        "lastUpdateTime": "2026-12-05T00:00:00Z",
        "upcoming": False,
    },
    {
        "name": "nosuchdevice",
        "displayName": "No CIQ info",
        "group": "other",
        "partNumber": "006-B0000-00",
        "ciqInfoFileExists": False,
        "lastUpdateTime": "2026-12-01T00:00:00Z",
        "upcoming": False,
    },
]


class FakeResponse:
    def __init__(self, payload=None, *, content=b"", status_code=200):
        self._payload = payload
        self.content = content
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ciq.requests.HTTPError(f"HTTP {self.status_code}")


def _zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("compiler.json", "{}")
        archive.writestr("simulator.json", "{}")
    return buffer.getvalue()


@pytest.fixture()
def ciq_home(tmp_path, monkeypatch):
    root = tmp_path / "ConnectIQ"
    monkeypatch.setattr(ciq, "CIQ_DIR", root)
    monkeypatch.setattr(ciq, "TOKEN_PATH", root / "token.json")
    monkeypatch.setattr(ciq, "DEVICES_DIR", root / "Devices")
    monkeypatch.setattr(ciq, "SDKS_DIR", root / "Sdks")
    monkeypatch.setattr(ciq, "CURRENT_SDK_PATH", root / "current-sdk.cfg")
    return root


def _store_token(root, *, expires_in_hours=72):
    now = datetime.now(timezone.utc)
    token = {
        "accessToken": "ACCESS-PLACEHOLDER",
        "expiresAt": (now + timedelta(hours=expires_in_hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "refreshToken": "REFRESH-PLACEHOLDER",
        "refreshTokenExpiresIn": (now + timedelta(days=300)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    root.mkdir(parents=True, exist_ok=True)
    (root / "token.json").write_text(json.dumps(token))
    return token


def test_auth_status_logged_out(ciq_home):
    result = runner.invoke(app, ["ciq", "auth", "status"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"] == {"logged_in": False}


def test_auth_status_never_leaks_token_values(ciq_home):
    _store_token(ciq_home)
    result = runner.invoke(app, ["ciq", "auth", "status"])
    assert result.exit_code == 0
    assert "PLACEHOLDER" not in result.stdout
    data = json.loads(result.stdout)["data"]
    assert data["logged_in"] is True
    assert data["access_token_expires_at"] is not None


def test_auth_exchange_from_url(ciq_home, monkeypatch):
    captured = {}

    def fake_post(url, data, timeout):
        captured.update(data)
        return FakeResponse(
            {
                "access_token": "ACCESS-PLACEHOLDER",
                "expires_in": 3600,
                "refresh_token": "REFRESH-PLACEHOLDER",
                "refresh_token_expires_in": 86400,
            }
        )

    monkeypatch.setattr(ciq.requests, "post", fake_post)
    result = runner.invoke(
        app,
        [
            "ciq",
            "auth",
            "exchange",
            "--from-url",
            "http://localhost:44941/done?ticket=ST-PLACEHOLDER",
        ],
    )
    assert result.exit_code == 0
    assert captured["grant_type"] == "service_ticket"
    assert captured["service_ticket"] == "ST-PLACEHOLDER"
    assert captured["service_url"] == "http://localhost:44941/done"
    assert (ciq_home / "token.json").exists()
    assert "ACCESS-PLACEHOLDER" not in result.stdout


def test_devices_dedupes_part_numbers(ciq_home, monkeypatch):
    _store_token(ciq_home)

    def fake_get(url, headers, timeout):
        assert headers["Authorization"] == "Bearer ACCESS-PLACEHOLDER"
        return FakeResponse(DEVICE_ROWS)

    monkeypatch.setattr(ciq.requests, "get", fake_get)
    result = runner.invoke(app, ["ciq", "devices"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data["count"] == 1
    device = data["devices"][0]
    assert device["name"] == "fenix8solar51mm"
    assert device["part_numbers"] == ["006-B4536-00", "006-B4805-00"]
    assert device["last_update_time"] == "2026-12-05T00:00:00Z"
    assert device["installed"] is False


def test_device_download_extracts_zip(ciq_home, monkeypatch):
    _store_token(ciq_home)

    def fake_get(url, headers=None, timeout=None):
        if url.endswith("ciqInfo"):
            return FakeResponse(content=_zip_bytes())
        return FakeResponse(DEVICE_ROWS)

    monkeypatch.setattr(ciq.requests, "get", fake_get)
    result = runner.invoke(app, ["ciq", "device-download", "fenix8solar51mm"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data["downloaded"] == 1
    assert (ciq_home / "Devices" / "fenix8solar51mm" / "compiler.json").exists()

    again = runner.invoke(app, ["ciq", "device-download", "fenix8solar51mm"])
    assert json.loads(again.stdout)["data"]["results"][0]["status"] == "already_present"


def test_manifest_product_ids(tmp_path):
    manifest = tmp_path / "manifest.xml"
    manifest.write_text(
        '<manifest xmlns:iq="http://www.garmin.com/xml/connectiq">'
        '<iq:application id="00000000-0000-0000-0000-000000000000">'
        "<iq:products>"
        '<iq:product id="fenix8solar51mm"/>'
        '<iq:product id="venu4"/>'
        "</iq:products></iq:application></manifest>"
    )
    assert ciq.manifest_product_ids(str(manifest)) == ["fenix8solar51mm", "venu4"]


def test_sdks_list_marks_installed(ciq_home, monkeypatch):
    (ciq_home / "Sdks" / "connectiq-sdk-lin-9.3.1-2026-12-07-abcdef").mkdir(parents=True)
    (ciq_home / "current-sdk.cfg").write_text(
        "/home/test/.Garmin/ConnectIQ/Sdks/connectiq-sdk-lin-9.3.1-2026-12-07-abcdef/"
    )

    def fake_get(url, timeout=None):
        return FakeResponse(
            [
                {
                    "version": "9.3.1",
                    "title": "Connect IQ 9.3.1",
                    "release": "December 8, 2026",
                    "linux": "connectiq-sdk-lin-9.3.1-2026-12-07-abcdef.zip",
                    "mac": "connectiq-sdk-mac-9.3.1.zip",
                    "windows": "connectiq-sdk-win-9.3.1.zip",
                }
            ]
        )

    monkeypatch.setattr(ciq.requests, "get", fake_get)
    result = runner.invoke(app, ["ciq", "sdks"])
    assert result.exit_code == 0
    sdk = json.loads(result.stdout)["data"]["sdks"][0]
    assert sdk["installed"] is True
    assert sdk["current"] is True
