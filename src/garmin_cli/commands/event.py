from __future__ import annotations

from typing import Any

import typer

from garmin_cli import client, state
from garmin_cli.dates import parse_date, parse_range
from garmin_cli.output import UsageError, command_output

event_app = typer.Typer(
    help="Calendar events (races) via the Connect calendar-service.",
    no_args_is_help=True,
)

_UNIT_METERS = {"meter": 1.0, "kilometer": 1000.0, "mile": 1609.344}


def project_event(e: dict) -> dict:
    """Slim one stored calendar event to stable fields."""
    target = e.get("completionTarget") or {}
    target_is_time = target.get("unitType") == "time"
    when = e.get("eventTimeLocal") or {}
    custom = e.get("eventCustomization") or {}
    goal = custom.get("customGoal") or {}
    return {
        "id": e.get("id"),
        "name": e.get("eventName"),
        "date": e.get("date"),
        "event_type": e.get("eventType"),
        "race": e.get("race"),
        "start_time": when.get("startTimeHhMm"),
        "time_zone": when.get("timeZoneId"),
        "location": e.get("location"),
        "url": e.get("url"),
        "note": e.get("note"),
        "distance_m": None if target_is_time else target.get("value"),
        "duration_s": target.get("value") if target_is_time else None,
        "goal_time_s": goal.get("value"),
        "primary": custom.get("isPrimaryEvent"),
        "privacy": (e.get("eventPrivacy") or {}).get("label"),
    }


def _project(payload):
    if state.full:
        return payload
    if isinstance(payload, list):
        return [project_event(e) for e in payload if isinstance(e, dict)]
    if isinstance(payload, dict):
        return project_event(payload)
    return payload


@event_app.command(name="list")
@command_output
def list_(
    range_spec: str = typer.Option(
        None, "--range", help="Only events in this date range, e.g. 2027-01-01:2027-12-31."
    ),
):
    """List calendar events (all of them, or those in --range)."""
    events = client.api_request("GET", "/calendar-service/events") or []
    if range_spec:
        start, end = parse_range(range_spec)
        events = [
            e
            for e in events
            if isinstance(e, dict)
            and start.isoformat() <= (e.get("date") or "") <= end.isoformat()
        ]
    events = sorted(events, key=lambda e: e.get("date") or "")
    return _project(events)


@event_app.command()
@command_output
def get(event_id: int = typer.Argument(...)):
    """Get one calendar event by id."""
    return _project(client.api_request("GET", f"/calendar-service/event/{event_id}"))


@event_app.command()
@command_output
def create(
    name: str = typer.Option(..., "--name", help="Event name."),
    date_str: str = typer.Option(..., "--date", help="Event date (YYYY-MM-DD or relative)."),
    event_type: str = typer.Option(None, "--type", help="Sport key, e.g. running, cycling."),
    race: bool = typer.Option(True, "--race/--no-race", help="Mark as a race (default) or a plain event."),
    start_time: str = typer.Option(None, "--start", help="Start time HH:MM (needs --tz)."),
    time_zone: str = typer.Option(None, "--tz", help="IANA time zone for --start."),
    location: str = typer.Option(None, "--location"),
    url: str = typer.Option(None, "--url"),
    note: str = typer.Option(None, "--note"),
    distance: float = typer.Option(None, "--distance", help="Event distance in --unit."),
    unit: str = typer.Option("kilometer", "--unit", help="meter | kilometer | mile."),
    duration: str = typer.Option(
        None,
        "--duration",
        help="Time-based race target, e.g. 8:00:00, for races measured by time "
        "rather than distance (mutually exclusive with --distance).",
    ),
    goal_time: str = typer.Option(None, "--goal-time", help="Goal time, e.g. 1:45:00 or 25:00."),
    primary: bool = typer.Option(False, "--primary", help="Mark as the primary event."),
):
    """Create a calendar event. Always stored PRIVATE by Garmin."""
    if unit not in _UNIT_METERS:
        raise UsageError(f"unit must be one of {sorted(_UNIT_METERS)}")
    if start_time and not time_zone:
        raise UsageError("--start needs --tz (IANA zone, e.g. America/New_York)")
    if distance is not None and duration:
        raise UsageError("--distance and --duration are mutually exclusive")

    payload: dict[str, Any] = {
        "eventName": name,
        "date": parse_date(date_str).isoformat(),
        "race": race,
    }
    if event_type:
        payload["eventType"] = event_type
    if start_time:
        payload["eventTimeLocal"] = {"startTimeHhMm": start_time, "timeZoneId": time_zone}
    if location:
        payload["location"] = location
    if url:
        payload["url"] = url
    if note:
        payload["note"] = note
    if distance is not None:
        payload["completionTarget"] = {
            "value": distance * _UNIT_METERS[unit],
            "unit": "meter",
            "unitType": "distance",
        }
    if duration:
        payload["completionTarget"] = {
            "value": _parse_hms(duration),
            "unit": "second",
            "unitType": "time",
        }
    customization: dict[str, Any] = {}
    if goal_time:
        customization["customGoal"] = {
            "value": _parse_hms(goal_time),
            "unit": "second",
            "unitType": "time",
        }
    if primary:
        customization["isPrimaryEvent"] = True
        customization["isTrainingEvent"] = True
    if customization:
        payload["eventCustomization"] = customization

    return _project(client.api_request("POST", "/calendar-service/event", json=payload))


def _parse_hms(text: str) -> float:
    parts = text.strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise UsageError(f"time must be H:MM:SS or MM:SS, got {text!r}") from None
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    raise UsageError(f"time must be H:MM:SS or MM:SS, got {text!r}")


@event_app.command()
@command_output
def delete(event_id: int = typer.Argument(...)):
    """Delete one calendar event by id."""
    client.api_request("DELETE", f"/calendar-service/event/{event_id}")
    return {"deleted": event_id}
