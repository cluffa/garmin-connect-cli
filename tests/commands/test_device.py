"""Tests for the device command group."""

import json

from typer.testing import CliRunner

from garmin_cli import client
from garmin_cli.cli import app

runner = CliRunner()

DEVICES = [
    {
        "deviceId": 111,
        "productDisplayName": "fenix 8 - 51mm, Solar",
        "displayName": "fenix 8 - 51mm, Solar",
        "serialNumber": "TESTSERIAL1",
        "currentFirmwareVersion": "24.20",
        "registeredDate": 1727201430000,
        "primary": True,
        "deviceStatus": "active",
        "wifi": True,
        "someCapableFlag": True,
    },
    {
        "deviceId": 222,
        "productDisplayName": "HRM-Pro Plus",
        "serialNumber": "TESTSERIAL2",
        "currentFirmwareVersion": "8.80",
        "registeredDate": 1693514665000,
        "primary": True,
        "deviceStatus": "active",
        "wifi": False,
    },
]


class FakeClient:
    def get_devices(self):
        return DEVICES

    def get_sync_timestamp(self):
        return "2026-12-06T00:47:29.987"

    def get_device_last_used(self):
        return {
            "userDeviceId": 111,
            "lastUsedDeviceName": "fenix 8 - 51mm, Solar",
            "lastUsedDeviceApplicationKey": "fenix8Solar51mm",
            "lastUsedDeviceUploadTime": 1796518050000,
        }

    def get_user_device(self, device_id):
        assert device_id == 111
        return {
            "deviceId": 111,
            "lastUploadTimestamp": 1796518050000,
            "lastDownloadTimestamp": 1796511935000,
        }

    def get_device_messages(self):
        return {
            "numOfMessages": 2,
            "messages": [
                {
                    "messageId": 9001,
                    "messageType": "workouts",
                    "messageStatus": "new",
                    "deviceId": 111,
                    "deviceName": "fenix 8 - 51mm, Solar",
                    "createdTimeStamp": 1796518184000,
                    "metaData": {"fileType": "FIT"},
                },
                {
                    "messageId": 9002,
                    "messageType": "schedules",
                    "messageStatus": "new",
                    "deviceId": 111,
                    "deviceName": "fenix 8 - 51mm, Solar",
                    "createdTimeStamp": 1796518184000,
                    "metaData": {"fileType": "FIT"},
                },
            ],
        }


def test_list_projects_slim_fields(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["device", "list"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert [d["device_id"] for d in data] == [111, 222]
    assert data[0]["name"] == "fenix 8 - 51mm, Solar"
    assert data[0]["serial_number"] == "TESTSERIAL1"
    assert data[0]["registered"] == "2024-09-24T18:10:30+00:00"
    assert "someCapableFlag" not in data[0]


def test_list_full_returns_raw(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["--full", "device", "list"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data[0]["someCapableFlag"] is True


def test_status_composes_sync_state(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: FakeClient())
    result = runner.invoke(app, ["device", "status"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data["sync_timestamp"] == "2026-12-06T00:47:29.987"
    last = data["last_used_device"]
    assert last["device_id"] == 111
    assert last["last_upload"] == "2026-12-06T00:47:30+00:00"
    assert last["last_download"] == "2026-12-05T23:05:35+00:00"
    pending = data["pending_messages"]
    assert pending["count"] == 2
    assert pending["by_type"] == {"workouts": 1, "schedules": 1}
    assert pending["messages"][0]["type"] == "workouts"
    assert pending["messages"][0]["file_type"] == "FIT"


def test_status_survives_missing_registration_record(monkeypatch):
    class PartialClient(FakeClient):
        def get_user_device(self, device_id):
            raise RuntimeError("boom")

    monkeypatch.setattr(client, "load_client", lambda: PartialClient())
    result = runner.invoke(app, ["device", "status"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert "last_download" not in data["last_used_device"]
