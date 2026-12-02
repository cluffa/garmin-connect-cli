from __future__ import annotations

from datetime import date

import typer

from garmin_cli import client, state
from garmin_cli.output import UsageError, command_output

badge_app = typer.Typer(
    help="Badges and challenges.", no_args_is_help=True
)


def project_challenge(c: dict) -> dict:
    """Slim one badge/virtual challenge to stable fields."""
    return {
        "uuid": c.get("uuid"),
        "name": c.get("badgeChallengeName"),
        "start": (c.get("startDate") or "")[:10] or None,
        "end": (c.get("endDate") or "")[:10] or None,
        "progress": c.get("badgeProgressValue"),
        "target": c.get("badgeTargetValue"),
        "unit_id": c.get("badgeUnitId"),
        "points": c.get("badgePoints"),
        "joined": c.get("userJoined"),
        "earned": c.get("badgeEarnedDate"),
        "group": c.get("challengeGroupPk"),
    }


def _project(payload):
    if state.full:
        return payload
    if isinstance(payload, list):
        return [project_challenge(c) for c in payload if isinstance(c, dict)]
    return payload


def _find_challenge(uuid: str) -> dict | None:
    """Locate a challenge across the joined/available lists (for its dates)."""
    garmin = client.load_client()
    sources = [
        lambda: garmin.get_non_completed_badge_challenges(1, 100),
        lambda: garmin.get_available_badge_challenges(1, 100),
        lambda: client.api_request(
            "GET",
            "/badgechallenge-service/virtualChallenge/available",
            params={"start": 1, "limit": 100},
        ),
        lambda: garmin.get_inprogress_virtual_challenges(1, 100),
    ]
    for fetch in sources:
        try:
            rows = fetch() or []
        except Exception:  # noqa: BLE001 - one bad source must not sink the lookup
            continue
        for row in rows:
            if isinstance(row, dict) and row.get("uuid") == uuid:
                return row
    return None


@badge_app.command()
@command_output
def earned(
    limit: int = typer.Option(20, "--limit", "-n", help="Number to show."),
):
    """List recently earned badges."""
    data = client.load_client().get_earned_badges()
    sorted_data = sorted(
        data, key=lambda b: b.get("badgeEarnedDate", ""), reverse=True
    )
    return sorted_data[:limit]


@badge_app.command()
@command_output
def in_progress():
    """List badges in progress."""
    return client.load_client().get_in_progress_badges()


@badge_app.command()
@command_output
def available(
    start: int = typer.Option(1, "--start", help="Start index."),
    limit: int = typer.Option(20, "--limit", "-n", help="Number to show."),
):
    """List available badge challenges."""
    return client.load_client().get_available_badge_challenges(start, limit)


@badge_app.command()
@command_output
def adhoc(
    start: int = typer.Option(1, "--start", help="Start index."),
    limit: int = typer.Option(20, "--limit", "-n", help="Number to show."),
):
    """List ad-hoc challenges."""
    return client.load_client().get_adhoc_challenges(start, limit)


@badge_app.command()
@command_output
def challenges(
    start: int = typer.Option(1, "--start", help="Start index."),
    limit: int = typer.Option(20, "--limit", "-n", help="Number to show."),
):
    """List all badge challenges."""
    return client.load_client().get_badge_challenges(start, limit)


@badge_app.command()
@command_output
def joined(
    start: int = typer.Option(1, "--start", help="Start index."),
    limit: int = typer.Option(50, "--limit", "-n", help="Number to show."),
):
    """Badge challenges joined but not yet completed."""
    return _project(client.load_client().get_non_completed_badge_challenges(start, limit))


@badge_app.command()
@command_output
def virtual(
    start: int = typer.Option(1, "--start", help="Start index."),
    limit: int = typer.Option(50, "--limit", "-n", help="Number to show."),
):
    """Virtual challenges (expeditions) in progress."""
    return _project(client.load_client().get_inprogress_virtual_challenges(start, limit))


@badge_app.command(name="virtual-available")
@command_output
def virtual_available(
    start: int = typer.Option(1, "--start", help="Start index."),
    limit: int = typer.Option(50, "--limit", "-n", help="Number to show."),
):
    """Virtual challenges (expeditions) available to join.

    Only one expedition per group can be active at a time; joining one
    closes the others in its group until it finishes.
    """
    return _project(
        client.api_request(
            "GET",
            "/badgechallenge-service/virtualChallenge/available",
            params={"start": start, "limit": limit},
        )
    )


@badge_app.command()
@command_output
def join(uuid: str = typer.Argument(..., help="Challenge UUID (from the list commands).")):
    """Join a badge or virtual challenge by UUID.

    Uses the web app's optIn endpoint; the date segment is the
    challenge's start date (today for open-ended expeditions).
    Garmin answers 400 when already joined or when another challenge
    in the same expedition group is active.
    """
    challenge = _find_challenge(uuid)
    if challenge is None:
        raise UsageError(f"no challenge found with uuid {uuid}")
    if challenge.get("userJoined"):
        return {"uuid": uuid, "joined": True, "already_joined": True}
    start = (challenge.get("startDate") or "")[:10] or date.today().isoformat()
    client.api_request(
        "POST", f"/badgechallenge-service/badgeChallenge/{uuid}/optIn/{start}"
    )
    after = _find_challenge(uuid)
    return {
        "uuid": uuid,
        "name": challenge.get("badgeChallengeName"),
        "joined": bool(after and after.get("userJoined")),
    }


@badge_app.command()
@command_output
def leave(uuid: str = typer.Argument(..., help="Challenge UUID (from the list commands).")):
    """Leave a badge or virtual challenge by UUID (optOut endpoint)."""
    client.api_request("POST", f"/badgechallenge-service/badgeChallenge/{uuid}/optOut")
    after = _find_challenge(uuid)
    return {
        "uuid": uuid,
        "joined": bool(after and after.get("userJoined")),
    }
