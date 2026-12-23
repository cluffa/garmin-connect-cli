"""Connect IQ developer commands — SDK Manager auth, devices, SDKs.

Covers Garmin's Connect IQ developer endpoints (see ``garmin_cli.ciq``),
which are distinct from the Garmin Connect APIs used by the rest of the
CLI. The app-store upload itself has no API here: publishing and beta
uploads still go through the developer dashboard web form.
"""

from __future__ import annotations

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
