from __future__ import annotations

import json

import typer

from garmin_cli import client
from garmin_cli.output import UsageError, command_output

api_app = typer.Typer(
    help="Raw Connect API access for endpoints without a dedicated command.",
    no_args_is_help=True,
)


def _params(pairs: list[str] | None) -> dict | None:
    if not pairs:
        return None
    out = {}
    for pair in pairs:
        if "=" not in pair:
            raise UsageError(f"--param expects key=value, got {pair!r}")
        key, value = pair.split("=", 1)
        out[key] = value
    return out


def _body(raw: str | None):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise UsageError("--json body is not valid JSON") from None


@api_app.command()
@command_output
def get(
    path: str = typer.Argument(..., help="API path, e.g. /userprofile-service/userprofile/settings."),
    param: list[str] = typer.Option(None, "--param", help="Query parameter key=value (repeatable)."),
):
    """GET any Connect API path and return its JSON."""
    return client.api_request("GET", path, params=_params(param))


@api_app.command()
@command_output
def post(
    path: str = typer.Argument(...),
    body: str = typer.Option(None, "--json", help="JSON request body."),
    param: list[str] = typer.Option(None, "--param", help="Query parameter key=value (repeatable)."),
):
    """POST to any Connect API path."""
    return client.api_request("POST", path, json=_body(body), params=_params(param))


@api_app.command()
@command_output
def put(
    path: str = typer.Argument(...),
    body: str = typer.Option(None, "--json", help="JSON request body."),
    param: list[str] = typer.Option(None, "--param", help="Query parameter key=value (repeatable)."),
):
    """PUT to any Connect API path."""
    return client.api_request("PUT", path, json=_body(body), params=_params(param))


@api_app.command()
@command_output
def delete(
    path: str = typer.Argument(...),
    param: list[str] = typer.Option(None, "--param", help="Query parameter key=value (repeatable)."),
):
    """DELETE any Connect API path."""
    return client.api_request("DELETE", path, params=_params(param))
