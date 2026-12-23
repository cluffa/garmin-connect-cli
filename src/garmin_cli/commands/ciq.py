"""Connect IQ developer commands — SDK Manager auth, devices, SDKs, portal.

Covers Garmin's Connect IQ developer endpoints (see ``garmin_cli.ciq``),
which are distinct from the Garmin Connect APIs used by the rest of the
CLI. That includes the developer *portal* (apps.garmin.com): Garmin has
no public store API and issues no token for it, so the ``portal``
subgroup drives the portal's own session-cookie endpoints — the third
Garmin credential, next to the Connect tokens and the CIQ OAuth token.
"""

from __future__ import annotations

import os
from urllib.parse import parse_qs, urlparse

import typer

from garmin_cli import ciq
from garmin_cli.output import UsageError, command_output

ciq_app = typer.Typer(
    help="Connect IQ developer tools: SDK Manager login, device definitions, SDKs.",
    no_args_is_help=True,
)

auth_app = typer.Typer(help="Connect IQ SDK Manager authentication.", no_args_is_help=True)
ciq_app.add_typer(auth_app, name="auth")


@auth_app.command("status")
@command_output
def auth_status():
    """Show CIQ login state and token expiries (never token values)."""
    return ciq.token_status()


@auth_app.command("exchange")
@command_output
def auth_exchange(
    ticket: str = typer.Option(
        None, "--ticket", help="Service ticket (ST-...) from the SDK Manager login redirect."
    ),
    from_url: str = typer.Option(
        None,
        "--from-url",
        help="Full login callback URL to parse the ticket from, e.g. http://localhost:44941/done?ticket=ST-...",
    ),
    service_url: str = typer.Option(
        None,
        "--service-url",
        help="Service URL the ticket was issued for; defaults to the service in --from-url, or http://localhost:44941/done.",
    ),
):
    """Exchange an SSO service ticket for a CIQ token and store it.

    Sign in at sso.garmin.com/sso/signin with clientId=ConnectIqSdkManager
    and service=http://localhost:<port>/done; the browser is redirected to
    that local URL with ?ticket=ST-... appended. Paste the whole callback
    URL as --from-url (simplest) or pass --ticket and --service-url.
    """
    if from_url:
        parsed = urlparse(from_url)
        found = parse_qs(parsed.query).get("ticket")
        if not found:
            raise UsageError("--from-url does not contain a ticket parameter")
        ticket = found[0]
        if service_url is None:
            service_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    if not ticket:
        raise UsageError("provide --ticket or --from-url")
    return ciq.exchange_ticket(ticket, service_url or "http://localhost:44941/done")


@auth_app.command("refresh")
@command_output
def auth_refresh():
    """Renew the CIQ access token with the stored refresh token."""
    return ciq.refresh()


@ciq_app.command("devices")
@command_output
def devices():
    """List downloadable Connect IQ device definitions."""
    found = ciq.list_devices()
    return {"devices": found, "count": len(found)}


@ciq_app.command("device-download")
@command_output
def device_download(
    products: list[str] = typer.Argument(None, help="Product ids, e.g. fenix8solar51mm."),
    manifest: str = typer.Option(
        None, "--manifest", help="manifest.xml whose declared products should be downloaded."
    ),
    force: bool = typer.Option(False, "--force", help="Re-download even if already present."),
):
    """Download device definitions into ~/.Garmin/ConnectIQ/Devices/."""
    names = list(products or [])
    if manifest:
        names.extend(ciq.manifest_product_ids(manifest))
    if not names:
        raise UsageError("name at least one product id or pass --manifest")
    results = [ciq.download_device(name, force=force) for name in dict.fromkeys(names)]
    return {"results": results, "downloaded": sum(1 for r in results if r["status"] == "downloaded")}


@ciq_app.command("sdks")
@command_output
def sdks():
    """List Connect IQ SDK releases and which are installed locally."""
    found = ciq.list_sdks()
    return {"sdks": found, "count": len(found)}


portal_app = typer.Typer(
    help="Developer portal (apps.garmin.com): store apps and version uploads.",
    no_args_is_help=True,
)
ciq_app.add_typer(portal_app, name="portal")


@portal_app.command("status")
@command_output
def portal_status():
    """Show portal cookie state and, when configured, a live portal check."""
    return ciq.portal_status()


@portal_app.command("set-cookie")
@command_output
def portal_set_cookie(
    cookie: str = typer.Option(
        None,
        "--cookie",
        prompt="Paste the apps.garmin.com session cookie",
        hide_input=True,
        help="The portal `session` cookie (or a full Cookie header containing it). "
        "Stored at ~/.Garmin/ConnectIQ/portal_cookie.txt (mode 600), never printed.",
    ),
    from_env: bool = typer.Option(
        False,
        "--from-env",
        help=f"Read the cookie from the {ciq.PORTAL_COOKIE_ENV} environment variable instead.",
    ),
):
    """Store the developer-portal session cookie for headless uploads.

    Harvest it from a signed-in browser session: apps.garmin.com →
    devtools → Application → Cookies → the `session` cookie value.
    It lasts ~15 days; refresh it the same way when uploads start
    failing with an auth error.
    """
    if from_env:
        value = os.environ.get(ciq.PORTAL_COOKIE_ENV)
        if not value:
            raise UsageError(f"{ciq.PORTAL_COOKIE_ENV} is not set")
        return ciq.save_portal_cookie(value)
    return ciq.save_portal_cookie(cookie)


@portal_app.command("clear-cookie")
@command_output
def portal_clear_cookie():
    """Delete the stored portal session cookie."""
    return ciq.clear_portal_cookie()


@portal_app.command("apps")
@command_output
def portal_apps():
    """List the developer's store apps (portal session required)."""
    found = ciq.portal_apps()
    return {"apps": found, "count": len(found)}


@portal_app.command("upload")
@command_output
def portal_upload(
    iq: str = typer.Option(..., "--iq", help="Path to the built .iq package."),
    version: str = typer.Option(..., "--version", help="New version string, e.g. 1.1.0."),
    app_id: str = typer.Option(None, "--app-id", help="Store app id (UUID from `portal apps`)."),
    app: str = typer.Option(None, "--app", help="Store app title, e.g. Muse (exact match)."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Validate the .iq with the portal but do not publish."
    ),
):
    """Publish a new version of a store app through the portal, headlessly.

    Validates the package first (Garmin's signature + manifest checks);
    nothing is published when validation fails or with --dry-run.
    """
    if app_id and app:
        raise UsageError("pass only one of --app-id and --app")
    return ciq.portal_upload(iq, version, app_id=app_id, app_name=app, dry_run=dry_run)


@ciq_app.command("sdk-download")
@command_output
def sdk_download(
    version: str = typer.Argument(..., help="SDK version, e.g. 9.3.1."),
    set_current: bool = typer.Option(
        False, "--set-current", help="Also make this the current SDK (writes current-sdk.cfg)."
    ),
):
    """Download a Connect IQ SDK into ~/.Garmin/ConnectIQ/Sdks/."""
    return ciq.download_sdk(version, set_current=set_current)
