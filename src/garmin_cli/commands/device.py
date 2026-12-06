from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

import typer

from garmin_cli import client, state
from garmin_cli.output import command_output

device_app = typer.Typer(
    help="Registered devices and sync state. Garmin exposes no server-side "
    "force-sync — syncs are initiated by the device or the phone app — so "
    "this group reports sync state and the pending downlink queue instead.",
    no_args_is_help=True,
)


def _iso_ms(value) -> str | None:
    """Epoch milliseconds -> ISO 8601 UTC string; None for anything else."""
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
    return None


def project_device(d: dict) -> dict:
    """Slim one registered-device record to stable fields.

    The raw record is mostly capability flags (hundreds of *Capable keys);
    only identity/status fields survive the projection.
    """
    return {
        "device_id": d.get("deviceId"),
        "name": d.get("productDisplayName") or d.get("displayName"),
        "serial_number": d.get("serialNumber"),
        "firmware": d.get("currentFirmwareVersion"),
        "registered": _iso_ms(d.get("registeredDate")),
        "primary": d.get("primary"),
        "status": d.get("deviceStatus"),
        "wifi": d.get("wifi"),
    }


def project_last_used(d: dict) -> dict:
    """Slim the last-used (most recently synced) device record."""
    return {
        "device_id": d.get("userDeviceId"),
        "name": d.get("lastUsedDeviceName"),
        "application_key": d.get("lastUsedDeviceApplicationKey"),
        "last_upload": _iso_ms(d.get("lastUsedDeviceUploadTime")),
    }


def project_message(m: dict) -> dict:
    """Slim one queued device message (downlink waiting for the next sync)."""
    meta = m.get("metaData") or {}
    return {
        "id": m.get("messageId"),
        "type": m.get("messageType"),
        "status": m.get("messageStatus"),
        "device_id": m.get("deviceId"),
        "device_name": m.get("deviceName"),
        "file_type": meta.get("fileType"),
        "created": _iso_ms(m.get("createdTimeStamp")),
    }


@device_app.command(name="list")
@command_output
def list_():
    """List registered devices (slim; --full for the raw capability records)."""
    data = client.load_client().get_devices()
    if state.full:
        return data
    if isinstance(data, list):
        return [project_device(d) for d in data if isinstance(d, dict)]
    return data


@device_app.command()
@command_output
def status():
    """Sync state: last sync time, last-used device, pending downlink queue.

    There is no server-side way to make a watch sync — the app's sync
    button is a local Bluetooth action — so this reports everything the
    API exposes about sync state instead.
    """
    garmin = client.load_client()
    sync_timestamp = garmin.get_sync_timestamp()
    last_used_raw = garmin.get_device_last_used() or {}
    messages_raw = garmin.get_device_messages() or {}
    if state.full:
        return {
            "sync_timestamp": sync_timestamp,
            "last_used": last_used_raw,
            "device_messages": messages_raw,
        }
    messages = [m for m in (messages_raw.get("messages") or []) if isinstance(m, dict)]
    last_used = project_last_used(last_used_raw)
    device_id = last_used_raw.get("userDeviceId")
    if device_id:
        try:
            record = garmin.get_user_device(device_id) or {}
            last_used["last_download"] = _iso_ms(record.get("lastDownloadTimestamp"))
        except Exception:  # noqa: BLE001 - registration record is a bonus field
            pass
    return {
        "sync_timestamp": sync_timestamp,
        "last_used_device": last_used,
        "pending_messages": {
            "count": messages_raw.get("numOfMessages", len(messages)),
            "by_type": dict(Counter(m.get("messageType") for m in messages)),
            "messages": [project_message(m) for m in messages],
        },
    }
