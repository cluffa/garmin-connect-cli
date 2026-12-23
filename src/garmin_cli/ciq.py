"""Connect IQ developer endpoints — SDK Manager auth, devices and SDKs.

This module talks to Garmin's Connect IQ *developer* services, which are
separate from Garmin Connect proper:

- ``services.garmin.com/api/oauth/token`` — OAuth token service used by the
  Connect IQ SDK Manager (client id ``CIQ_SDK_MANAGER``). Access tokens come
  from exchanging an SSO service ticket (the browser login flow) and are
  renewed with the refresh token.
- ``api.gcs.garmin.com/ciq-product-onboarding`` — the device-definition
  service behind the SDK Manager's device downloads.
- ``developer.garmin.com/downloads/connect-iq/sdks`` — the public SDK index
  and SDK zip downloads (no auth).

The token file layout matches the one the SDK Manager (and the community
``connect-iq-sdk-manager`` CLI) uses — ``~/.Garmin/ConnectIQ/token.json``
with camelCase keys — so a login made by any of the tools is shared by all
of them. Token *values* are never returned to callers of this module's
command layer; only expiry metadata is surfaced.
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import requests

from garmin_cli.output import ApiError, AuthError, UsageError

CIQ_DIR = Path.home() / ".Garmin" / "ConnectIQ"
TOKEN_PATH = CIQ_DIR / "token.json"
DEVICES_DIR = CIQ_DIR / "Devices"
SDKS_DIR = CIQ_DIR / "Sdks"
CURRENT_SDK_PATH = CIQ_DIR / "current-sdk.cfg"

TOKEN_URL = "https://services.garmin.com/api/oauth/token"
CLIENT_ID = "CIQ_SDK_MANAGER"
DEVICES_URL = (
    "https://api.gcs.garmin.com/ciq-product-onboarding/devices"
    "?sdkManagerVersion=1.0.5"
)
DEVICE_DOWNLOAD_URL = (
    "https://api.gcs.garmin.com/ciq-product-onboarding/devices/{part_number}/ciqInfo"
)
SDKS_URL = "https://developer.garmin.com/downloads/connect-iq/sdks/sdks.json"
SDK_DOWNLOAD_BASE = "https://developer.garmin.com/downloads/connect-iq/sdks/"

_TIMEOUT = 60


# --------------------------------------------------------------------------
# Token store
# --------------------------------------------------------------------------


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_token() -> dict | None:
    """Return the stored CIQ token dict, or ``None`` when not logged in."""
    try:
        raw = TOKEN_PATH.read_text()
    except OSError:
        return None
    try:
        token = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(token, dict) or "accessToken" not in token:
        return None
    return token


def save_token(token: dict) -> None:
    CIQ_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(json.dumps(token))
    try:
        os.chmod(TOKEN_PATH, 0o600)
    except OSError:
        pass


def token_status() -> dict:
    """Login state and expiry metadata — never token values."""
    token = load_token()
    if token is None:
        return {"logged_in": False}
    return {
        "logged_in": True,
        "access_token_expires_at": token.get("expiresAt"),
        "refresh_token_expires_at": token.get("refreshTokenExpiresIn"),
    }


def _token_request(form: dict) -> dict:
    """POST a grant to the CIQ token service and store the result."""
    try:
        resp = requests.post(TOKEN_URL, data=form, timeout=_TIMEOUT)
    except requests.RequestException as exc:
        raise ApiError(f"CIQ token request failed: {exc}") from exc
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    if resp.status_code != 200 or "access_token" not in payload:
        detail = payload.get("error_description") or payload.get("error") or resp.status_code
        raise AuthError(f"CIQ token request rejected: {detail}")
    now = datetime.now(timezone.utc)
    token = {
        "accessToken": payload["access_token"],
        "expiresAt": _format_time(now + timedelta(seconds=int(payload["expires_in"]))),
        "refreshToken": payload["refresh_token"],
        "refreshTokenExpiresIn": _format_time(
            now + timedelta(seconds=int(payload["refresh_token_expires_in"]))
        ),
    }
    save_token(token)
    return token_status()


def exchange_ticket(ticket: str, service_url: str) -> dict:
    """Exchange an SSO service ticket for a CIQ token.

    The ticket comes from the browser login flow: signing in at
    ``sso.garmin.com/sso/signin`` with ``clientId=ConnectIqSdkManager`` and a
    ``service`` of ``http://localhost:<port>/done`` redirects to that local
    URL with ``?ticket=ST-...`` appended. The exchange must name the exact
    same service URL the ticket was issued for.
    """
    return _token_request(
        {
            "grant_type": "service_ticket",
            "client_id": CLIENT_ID,
            "service_ticket": ticket,
            "service_url": service_url,
        }
    )


def refresh() -> dict:
    """Renew the access token with the stored refresh token."""
    token = load_token()
    if token is None or not token.get("refreshToken"):
        raise AuthError("not logged in to Connect IQ — no stored token to refresh")
    return _token_request(
        {
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": token["refreshToken"],
        }
    )


def access_token() -> str:
    """Return a valid access token, refreshing first when it is near expiry."""
    token = load_token()
    if token is None:
        raise AuthError(
            "not logged in to Connect IQ — run `garmin ciq auth exchange` "
            "with a service ticket from the SDK Manager login flow"
        )
    expires = _parse_time(token.get("expiresAt"))
    if expires is None or expires < datetime.now(timezone.utc) + timedelta(days=1):
        refresh()
        token = load_token()
    return token["accessToken"]


# --------------------------------------------------------------------------
# Devices (api.gcs.garmin.com)
# --------------------------------------------------------------------------


def _api_get(url: str) -> requests.Response:
    try:
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {access_token()}"},
            timeout=_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise ApiError(f"CIQ API request failed: {exc}") from exc
    if resp.status_code == 401:
        raise AuthError("CIQ token rejected (401) — log in again with `garmin ciq auth exchange`")
    if resp.status_code != 200:
        raise ApiError(f"CIQ API returned HTTP {resp.status_code} for {url}")
    return resp


def list_devices() -> list[dict]:
    """All downloadable device definitions, deduped by product id.

    The API returns one row per part number; several part numbers can share
    one product id (``name``). Rows without a CIQ info file are not
    downloadable and are dropped. Output uses snake_case keys.
    """
    payload = _api_get(DEVICES_URL).json()
    by_name: dict[str, dict] = {}
    for row in payload:
        if not row.get("ciqInfoFileExists"):
            continue
        name = row["name"]
        entry = by_name.setdefault(
            name,
            {
                "name": name,
                "display_name": row.get("displayName"),
                "group": row.get("group"),
                "part_numbers": [],
                "last_update_time": row.get("lastUpdateTime"),
                "upcoming": bool(row.get("upcoming")),
            },
        )
        entry["part_numbers"].append(row["partNumber"])
        previous = entry.get("_latest") or ""
        if (row.get("lastUpdateTime") or "") > previous:
            entry["_latest"] = row["lastUpdateTime"]
            entry["last_update_time"] = row.get("lastUpdateTime")
    devices = []
    for entry in by_name.values():
        entry.pop("_latest", None)
        entry["installed"] = (DEVICES_DIR / entry["name"]).is_dir()
        devices.append(entry)
    devices.sort(key=lambda d: d["name"])
    return devices


def _extract_zip(data: bytes, dest: Path) -> int:
    """Extract *data* (a zip archive) under *dest*, guarding zip-slip."""
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for member in archive.infolist():
            target = (dest / member.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise ApiError(f"unsafe path in device archive: {member.filename}")
            archive.extract(member, dest)
            if not member.is_dir():
                count += 1
    return count


def download_device(name: str, *, force: bool = False) -> dict:
    """Download one product's device definition into ``Devices/<name>/``."""
    devices = {d["name"]: d for d in list_devices()}
    device = devices.get(name)
    if device is None:
        raise UsageError(f"unknown Connect IQ device: {name}")
    dest = DEVICES_DIR / name
    if dest.is_dir() and not force:
        return {"name": name, "status": "already_present", "path": str(dest)}
    total_files = 0
    for part_number in device["part_numbers"]:
        resp = _api_get(DEVICE_DOWNLOAD_URL.format(part_number=part_number))
        total_files += _extract_zip(resp.content, dest)
    return {
        "name": name,
        "status": "downloaded",
        "part_numbers": device["part_numbers"],
        "files": total_files,
        "path": str(dest),
    }


def manifest_product_ids(manifest_path: str) -> list[str]:
    """Product ids declared in a Connect IQ ``manifest.xml``."""
    try:
        tree = ElementTree.parse(manifest_path)
    except (OSError, ElementTree.ParseError) as exc:
        raise UsageError(f"cannot read manifest {manifest_path}: {exc}") from exc
    ids = []
    for element in tree.getroot().iter():
        if element.tag.rsplit("}", 1)[-1] == "product" and element.get("id"):
            ids.append(element.get("id"))
    if not ids:
        raise UsageError(f"no product ids found in manifest {manifest_path}")
    return ids


# --------------------------------------------------------------------------
# SDKs (developer.garmin.com, public)
# --------------------------------------------------------------------------


def _sdk_folder_name(filename: str) -> str:
    return filename.removesuffix(".zip")


def list_sdks() -> list[dict]:
    try:
        resp = requests.get(SDKS_URL, timeout=_TIMEOUT)
    except requests.RequestException as exc:
        raise ApiError(f"SDK index request failed: {exc}") from exc
    if resp.status_code != 200:
        raise ApiError(f"SDK index returned HTTP {resp.status_code}")
    current = current_sdk_version()
    sdks = []
    for row in resp.json():
        filename = row.get("linux") or ""
        folder = SDKS_DIR / _sdk_folder_name(filename) if filename else None
        sdks.append(
            {
                "version": row.get("version"),
                "title": row.get("title"),
                "release": row.get("release"),
                "installed": bool(folder and folder.is_dir()),
                "current": row.get("version") == current,
            }
        )
    return sdks


def current_sdk_version() -> str | None:
    try:
        raw = CURRENT_SDK_PATH.read_text().strip().strip('"')
    except OSError:
        return None
    folder = raw.rstrip("/").rsplit("/", 1)[-1]
    parts = folder.split("-")
    for part in parts:
        if part and part[0].isdigit() and "." in part:
            return part
    return None


def download_sdk(version: str, *, set_current: bool = False) -> dict:
    try:
        resp = requests.get(SDKS_URL, timeout=_TIMEOUT)
        resp.raise_for_status()
        index = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise ApiError(f"SDK index request failed: {exc}") from exc
    match = next((row for row in index if row.get("version") == version), None)
    if match is None:
        raise UsageError(f"unknown Connect IQ SDK version: {version}")
    filename = match.get("linux")
    if not filename:
        raise UsageError(f"SDK {version} has no Linux build")
    folder = SDKS_DIR / _sdk_folder_name(filename)
    if folder.is_dir():
        result = {"version": version, "status": "already_present", "path": str(folder)}
    else:
        try:
            archive = requests.get(SDK_DOWNLOAD_BASE + filename, timeout=300)
            archive.raise_for_status()
        except requests.RequestException as exc:
            raise ApiError(f"SDK download failed: {exc}") from exc
        files = _extract_zip(archive.content, folder)
        result = {
            "version": version,
            "status": "downloaded",
            "files": files,
            "path": str(folder),
        }
    if set_current:
        CURRENT_SDK_PATH.write_text(f"{folder}/")
        result["current"] = True
    return result


# --------------------------------------------------------------------------
# Developer portal (apps.garmin.com) — store apps and version uploads
# --------------------------------------------------------------------------
#
# Garmin issues no API token for the developer portal: store management
# (listing apps, publishing versions) is session-cookie only, behind
# ``apps.garmin.com/api/ciq-developerservices`` — the same private
# endpoints the portal website itself calls. Neither the Connect IQ OAuth
# token above nor a Garmin Connect token is accepted there. This is
# Garmin's fragmentation, not a CLI choice: three Garmin systems, three
# credentials (Connect tokens, the CIQ OAuth token, and this cookie).
#
# Only the ``session`` cookie is needed (it is a sealed, self-contained
# value). It lives ~15 days; when the portal starts rejecting it, harvest
# a fresh one from a signed-in browser session. The cookie value is never
# returned to callers — only its configured/source metadata is surfaced,
# same rule as the token store above.
#
# The endpoint shapes follow the portal's own calls, as documented by the
# open-source connect-iq-mcp project (github.com/idoo/connect-iq-mcp).

PORTAL_BASE = "https://apps.garmin.com/api/ciq-developerservices"
PORTAL_COOKIE_PATH = CIQ_DIR / "portal_cookie.txt"
PORTAL_COOKIE_ENV = "CIQ_PORTAL_COOKIES"
_PORTAL_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

_developer_id_cache: str | None = None


def _reduce_portal_cookie(raw: str) -> str:
    """Reduce a pasted Cookie header (or bare value) to ``session=<value>``."""
    raw = (raw or "").strip()
    if not raw:
        raise UsageError("empty cookie value")
    if "session=" in raw:
        for part in raw.replace(";", " ").split():
            if part.startswith("session=") and len(part) > len("session="):
                return part
    if "=" not in raw:
        return "session=" + raw
    raise UsageError("cookie value does not contain a `session` cookie")


def save_portal_cookie(raw: str) -> dict:
    """Store the portal session cookie (mode 600). Value is never returned."""
    cookie = _reduce_portal_cookie(raw)
    CIQ_DIR.mkdir(parents=True, exist_ok=True)
    PORTAL_COOKIE_PATH.write_text(cookie)
    try:
        os.chmod(PORTAL_COOKIE_PATH, 0o600)
    except OSError:
        pass
    return {"stored": True, "source": "file", "path": str(PORTAL_COOKIE_PATH)}


def load_portal_cookie() -> tuple[str | None, str | None]:
    """Return ``(cookie, source)``; the env var wins over the stored file."""
    env_value = os.environ.get(PORTAL_COOKIE_ENV)
    if env_value:
        return _reduce_portal_cookie(env_value), "env"
    try:
        stored = PORTAL_COOKIE_PATH.read_text().strip()
    except OSError:
        return None, None
    if stored:
        return _reduce_portal_cookie(stored), "file"
    return None, None


def portal_cookie_status() -> dict:
    """Whether a portal cookie is configured, and from where (never its value)."""
    _, source = load_portal_cookie()
    return {"configured": source is not None, "source": source}


def clear_portal_cookie() -> dict:
    try:
        PORTAL_COOKIE_PATH.unlink()
        return {"cleared": True}
    except FileNotFoundError:
        return {"cleared": False}


def _portal_request(method: str, path: str, **kwargs):
    cookie, _ = load_portal_cookie()
    if cookie is None:
        raise AuthError(
            "no portal session cookie — run `garmin ciq portal set-cookie` "
            "with the `session` cookie from a signed-in apps.garmin.com "
            f"browser session (or set {PORTAL_COOKIE_ENV})"
        )
    headers = {
        "Cookie": cookie,
        "User-Agent": _PORTAL_UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://apps.garmin.com/en-US/developer/dashboard",
    }
    try:
        resp = requests.request(
            method, PORTAL_BASE + path, headers=headers, timeout=_TIMEOUT, **kwargs
        )
    except requests.RequestException as exc:
        raise ApiError(f"portal request failed: {exc}") from exc
    if resp.status_code in (401, 403):
        raise AuthError(
            f"portal session rejected (HTTP {resp.status_code}) — the session "
            "cookie lasts ~15 days; refresh it with `garmin ciq portal set-cookie`"
        )
    if resp.status_code != 200:
        text = (resp.text or "")[:200]
        if "cloudflare" in text.lower() or "challenge" in text.lower():
            raise ApiError(
                "portal returned a Cloudflare challenge instead of the API "
                "response — the session cookie may be flagged or expired"
            )
        raise ApiError(f"portal returned HTTP {resp.status_code} for {path}: {text}")
    if not resp.content:
        return None
    try:
        return resp.json()
    except ValueError:
        return resp.text


def _portal_developer_id() -> str:
    global _developer_id_cache
    if _developer_id_cache:
        return _developer_id_cache
    payload = _portal_request("GET", "/developers")
    if isinstance(payload, list):
        payload = payload[0] if payload else {}
    if not isinstance(payload, dict):
        raise ApiError(f"portal returned an unexpected developer response: {payload!r}")
    dev_id = str(payload.get("id") or payload.get("developerId") or "")
    if not dev_id:
        raise ApiError(f"portal did not return a developer account: {payload!r}")
    _developer_id_cache = dev_id
    return dev_id


def _portal_dev_path(suffix: str) -> str:
    return f"/developers/{_portal_developer_id()}{suffix}"


def portal_status() -> dict:
    """Cookie state plus a live developer/apps check when configured."""
    status = portal_cookie_status()
    status = {"cookie_configured": status["configured"], "cookie_source": status["source"]}
    if not status["cookie_configured"]:
        return status
    try:
        status["developer_id"] = _portal_developer_id()
        status["apps"] = len(portal_apps())
        status["live_check"] = "ok"
    except (ApiError, AuthError) as exc:
        status["live_check"] = "failed"
        status["detail"] = str(exc)
    return status


def portal_apps() -> list[dict]:
    """The developer's store apps (all statuses), snake_case keys."""
    payload = _portal_request(
        "GET",
        _portal_dev_path("/apps"),
        params={"locale": "en", "displayOnlyApprovedApps": "false"},
    )
    apps = []
    for row in payload or []:
        apps.append(
            {
                "app_id": row.get("appId"),
                "name": row.get("localizedAppName"),
                "status": row.get("status"),
            }
        )
    return apps


def _portal_metadata_raw(app_id: str) -> dict:
    payload = _portal_request(
        "GET",
        _portal_dev_path(f"/apps/{app_id}/metadata"),
        params={"isShadowApp": "false"},
    )
    return payload or {}


def _live_version(metadata: dict) -> str | None:
    info = metadata.get("appIqFileInfoResult") or {}
    return metadata.get("externalAppVersion") or info.get("newAppVersion")


def _normalize_id(value: str | None) -> str:
    return (value or "").replace("-", "").lower()


def portal_metadata(app_id: str) -> dict:
    """Trimmed view of one app's portal metadata."""
    metadata = _portal_metadata_raw(app_id)
    info = metadata.get("appIqFileInfoResult") or {}
    return {
        "app_id": app_id,
        "version": _live_version(metadata),
        "manifest_id": info.get("manifestAppId"),
        "device_count": len(info.get("compatibleDevices") or []),
    }


def _iq_manifest_id(iq_bytes: bytes) -> str | None:
    """The application id declared by the manifest inside an .iq package."""
    try:
        with zipfile.ZipFile(io.BytesIO(iq_bytes)) as archive:
            names = [n for n in archive.namelist() if n.endswith("manifest.xml")]
            if not names:
                return None
            root = ElementTree.fromstring(archive.read(names[0]))
    except (zipfile.BadZipFile, ElementTree.ParseError):
        return None
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] == "application" and element.get("id"):
            return element.get("id")
    return None


def _portal_validate_iq(app_id: str, version: str, iq_bytes: bytes, filename: str) -> dict:
    payload = _portal_request(
        "POST",
        "/iqFiles/validate",
        params={"isNewAppVersion": "true", "appVersion": version, "appId": app_id},
        files={"appBinaryFile": (filename, iq_bytes, "application/octet-stream")},
    )
    return payload or {}


def _portal_post_version(app_id: str, temp_file_id: str, version: str) -> None:
    _portal_request(
        "POST",
        _portal_dev_path(f"/apps/{app_id}/version"),
        params={"locale": "en", "juniorAppUpdate": "false"},
        json={"tempFileId": temp_file_id, "appVersion": version},
    )


def portal_upload(
    iq_path: str,
    version: str,
    *,
    app_id: str | None = None,
    app_name: str | None = None,
    dry_run: bool = False,
) -> dict:
    """Validate and publish a new version of a store app, headlessly.

    Mirrors the portal's own Upload New Version flow: the .iq is uploaded
    to ``/iqFiles/validate`` (temporary; nothing public), Garmin's
    signature and manifest checks must pass, and only then is the version
    posted. With ``dry_run`` the flow stops after validation.
    """
    if app_id is None:
        if not app_name:
            raise UsageError("name the app with --app-id or --app (its store title)")
        matches = [a for a in portal_apps() if (a["name"] or "").lower() == app_name.lower()]
        if not matches:
            known = ", ".join(sorted(a["name"] or "?" for a in portal_apps()))
            raise UsageError(f"no store app titled {app_name!r} (apps: {known})")
        if len(matches) > 1:
            raise UsageError(f"multiple store apps titled {app_name!r} — use --app-id")
        app_id = matches[0]["app_id"]

    try:
        iq_bytes = Path(iq_path).read_bytes()
    except OSError as exc:
        raise UsageError(f"cannot read .iq file {iq_path}: {exc}") from exc

    before = _live_version(_portal_metadata_raw(app_id))
    validation = _portal_validate_iq(app_id, version, iq_bytes, Path(iq_path).name)
    info = validation.get("iqFileInfoResult") or {}
    temp_file_id = validation.get("tempFileId")
    if not temp_file_id:
        raise ApiError("portal validation returned no tempFileId — nothing published")
    if info.get("signatureCheckSuccessFul") is not True:
        raise ApiError("portal signature check failed for this file — nothing published")
    file_manifest = _iq_manifest_id(iq_bytes)
    validated_manifest = info.get("manifestAppId")
    if (
        file_manifest
        and validated_manifest
        and _normalize_id(file_manifest) != _normalize_id(validated_manifest)
    ):
        raise UsageError(
            f".iq manifest {file_manifest} does not match the validated app "
            f"{validated_manifest} — nothing published"
        )

    result = {
        "app_id": app_id,
        "version": version,
        "live_version_before": before,
        "validated": True,
        "manifest_id": validated_manifest or file_manifest,
        "device_count": len(info.get("compatibleDevices") or []),
        "published": False,
    }
    if dry_run:
        result["dry_run"] = True
        return result

    _portal_post_version(app_id, temp_file_id, version)
    after = _live_version(_portal_metadata_raw(app_id))
    result["live_version_after"] = after
    result["published"] = after == version
    return result
