"""Original-file handling: unzip a Connect activity download and decode
the FIT file locally with types/datetimes resolved — the input the
coaching analysis (``garmin_cli.coaching``) computes from.

Ported from the official-API CLI (garmin-api-cli) and adapted to this
CLI's error types.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from typing import Any

from garmin_cli.coaching import analyze
from garmin_cli.output import ApiError


@dataclass(frozen=True)
class OriginalFile:
    name: str
    content: bytes

    @property
    def extension(self) -> str:
        return self.name.rsplit(".", 1)[-1].lower() if "." in self.name else ""

    @property
    def is_fit(self) -> bool:
        return self.extension == "fit" or self.content[8:12] == b".FIT"


def extract_original(payload: bytes) -> OriginalFile:
    """The download endpoint returns a ZIP holding the original upload."""
    if payload[:4] != b"PK\x03\x04":
        # Not a ZIP: accept a bare FIT body defensively.
        if payload[8:12] == b".FIT":
            return OriginalFile("activity.fit", payload)
        raise ApiError("activity download was neither a ZIP nor a FIT file")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            if not names:
                raise ApiError("activity download ZIP is empty")
            fit_names = [n for n in names if n.lower().endswith(".fit")]
            name = (fit_names or names)[0]
            return OriginalFile(name.rsplit("/", 1)[-1], zf.read(name))
    except zipfile.BadZipFile:
        raise ApiError("activity download ZIP is corrupt") from None


def decode_fit(fit_bytes: bytes) -> dict[str, list[dict[str, Any]]]:
    """All messages of a FIT file, keyed like ``lap_mesgs``, types decoded."""
    from garmin_fit_sdk import Decoder, Stream

    decoder = Decoder(Stream.from_byte_array(bytearray(fit_bytes)))
    if not decoder.is_fit():
        raise ApiError("original activity file is not a valid FIT file")
    messages, errors = decoder.read(
        apply_scale_and_offset=True,
        convert_datetimes_to_dates=True,
        convert_types_to_strings=True,
        merge_heart_rates=False,
    )
    if errors and not messages.get("lap_mesgs") and not messages.get("record_mesgs"):
        raise ApiError(f"could not decode FIT file: {str(errors[0])[:200]}")
    return messages


def fit_from_download(payload: bytes) -> OriginalFile:
    original = extract_original(payload)
    if not original.is_fit:
        raise ApiError(
            f"original file is .{original.extension or '?'}, not FIT; "
            "analysis can only be decoded from FIT"
        )
    return original


def analysis_from_download(payload: bytes, *, miles: bool) -> dict[str, Any]:
    original = fit_from_download(payload)
    return {"file": original.name, **analyze(decode_fit(original.content), miles=miles)}
