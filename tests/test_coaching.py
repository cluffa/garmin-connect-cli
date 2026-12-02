"""Tests for the ported coaching analysis engine (from garmin-api-cli)."""

from datetime import UTC, datetime, timedelta

from garmin_cli.coaching import (
    Context,
    analyze,
    api_steps,
    cadence,
    describe,
    fit_steps,
    target,
    text,
)


def test_target_encodings():
    ctx = Context({"hr": {"max_hr": 190, "zones": [{"zone": 2, "low": 132, "high": 150}]}, "power": {"ftp": 400}})

    def t(kind, low, high, zone=0):
        return target({"target_type": kind, "target_zone": zone, "target_low": low, "target_high": high}, ctx, False)

    assert t("heart_rate", 250, 270) == {"type": "heart_rate", "low": 150, "high": 170, "unit": "bpm"}
    assert t("heart_rate", 70, 80) == {"type": "heart_rate", "pct_max_hr": [70, 80], "low": 133, "high": 152, "unit": "bpm"}
    assert t("heart_rate", 0, 0, zone=2) == {"type": "heart_rate", "zone": 2, "low": 132, "high": 150, "unit": "bpm"}
    assert t("power", 1300, 1350) == {"type": "power", "low": 300, "high": 350, "unit": "W"}
    assert t("power", 90, 100)["low"] == 360
    assert t("speed", 0, 0, zone=3) == {"type": "speed", "zone": 3}
    assert t("power_lap", 1200, 1250)["type"] == "power"
    assert t("open", None, None) is None
    no_max = target({"target_type": "heart_rate", "target_zone": 0, "target_low": 70, "target_high": 80}, Context(), False)
    assert no_max == {"type": "heart_rate", "pct_max_hr": [70, 80], "raw_low": 70, "raw_high": 80}


def test_fit_and_api_steps_agree():
    fit = fit_steps([
        {"message_index": 0, "duration_type": "time", "duration_value": 60000, "duration_time": 60.0, "target_type": "speed",
         "target_value": 0, "custom_target_value_low": 3284, "custom_target_value_high": 3388, "intensity": "active"},
        {"message_index": 1, "duration_type": "repeat_until_steps_cmplt", "duration_value": 0, "duration_step": 0,
         "target_value": 5, "repeat_steps": 5},
    ])
    api = api_steps([
        {"stepIndex": 0, "intensity": "ACTIVE", "durationType": "TIME", "durationValue": 60.0, "targetType": "SPEED",
         "targetValue": 0.0, "targetValueLow": 3.284, "targetValueHigh": 3.388},
        {"stepIndex": 1, "durationType": "REPEAT_UNTIL_STEPS_CMPLT", "durationValue": 0.0, "targetValue": 5.0},
    ])
    assert describe(fit, Context(), False) == describe(api, Context(), False) == "5 x (1:00 active @ 4:55-5:05/km)"


def test_text_and_cadence_helpers():
    assert text(["Easy 10", "", "20", "", "des"]) == "Easy 10"
    assert text("Tempo\x00junk") == "Tempo" and text("") is None and text(None) is None
    assert cadence(79, 0.96875, True) == 159.9 and cadence(88, None, False) == 88.0 and cadence(None, 0.5, True) is None


def test_long_run_drift_and_segment_decoupling():
    start = datetime(2026, 10, 20, 7, 0, tzinfo=UTC)
    records = [{"timestamp": start + timedelta(seconds=i), "distance": 3.0 * i, "speed": 3.0,
                "heart_rate": 140 + 16 * i / 2400} for i in range(2400)]
    lap = {"message_index": 0, "start_time": start, "total_timer_time": 2400.0, "total_elapsed_time": 2400.0,
           "total_distance": 7200.0, "avg_heart_rate": 148, "max_heart_rate": 156, "intensity": "active", "sport": "running"}
    d = analyze({"record_mesgs": records, "lap_mesgs": [lap], "session_mesgs": [{"start_time": start, "sport": "running"}]})
    assert d["drift"]["pct"] > 4 and d["drift"]["second_half"]["avg_hr"] > d["drift"]["first_half"]["avg_hr"]
    assert d["segments"][0]["decoupling"]["pct"] > 4
    assert [r["time_s"] for r in d["splits"]["rows"]][:2] == [333.3, 333.3]


# ── CLI-level tests with a synthetic FIT file (ported fixtures) ──

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

from typer.testing import CliRunner

from fitbuilder import build_messages, message, ts
from garmin_cli import client
from garmin_cli.cli import app

runner = CliRunner()

START = datetime(2026, 10, 20, 11, 0, tzinfo=UTC)
PAUSE_AT, PAUSE_S = 1200, 30

PHASES = [
    (0, 2, 600, 2.5, 120, 120),
    (1, 0, 60, 4.2, 140, 170),
    (2, 4, 60, 2.0, 170, 120),
    (1, 0, 60, 4.1, 140, 170),
    (2, 4, 60, 2.0, 170, 120),
    (1, 0, 60, 3.8, 140, 170),
    (2, 4, 60, 2.0, 170, 120),
    (4, 3, 600, 2.5, 130, 130),
]


def _wall(timer_s: float) -> datetime:
    return START + timedelta(seconds=timer_s + (PAUSE_S if timer_s > PAUSE_AT else 0))


def interval_fit(with_workout: bool = True) -> bytes:
    out, samples, laps = [], [], []
    t = dist = 0.0
    for step, intensity, secs, speed, hr0, hr1 in PHASES:
        cuts = [0, 400, 600] if step == 0 else [0, secs]
        for a, b in zip(cuts, cuts[1:]):
            lap_samples = []
            for k in range(a, b):
                hr = round(hr0 + (hr1 - hr0) * k / secs)
                samples.append((t + k - a, dist + speed * (k - a), speed, hr))
                lap_samples.append(hr)
            n = b - a
            laps.append(dict(start=t, timer=n, elapsed=n + (PAUSE_S if t < PAUSE_AT < t + n else 0), dist=speed * n,
                             speed=speed, hrs=lap_samples, step=step, intensity=intensity))
            t += n
            dist += speed * n
    if with_workout:
        out.append(message(1, "workout", [(8, "str", "Test Intervals"), (17, "str", "Three fast minutes"),
                                         (4, "enum", 1), (6, "u16", 5)]))
        steps = [
            [(254, "u16", 0), (1, "enum", 1), (2, "u32", 150000), (3, "enum", 2), (7, "enum", 2)],
            [(254, "u16", 1), (1, "enum", 0), (2, "u32", 60000), (3, "enum", 0), (4, "u32", 0),
             (5, "u32", 4000), (6, "u32", 4500), (7, "enum", 0), (8, "str", "Smooth")],
            [(254, "u16", 2), (1, "enum", 0), (2, "u32", 60000), (3, "enum", 2), (7, "enum", 4)],
            [(254, "u16", 3), (1, "enum", 6), (2, "u32", 1), (4, "u32", 3)],
            [(254, "u16", 4), (1, "enum", 1), (2, "u32", 150000), (3, "enum", 2), (7, "enum", 3)],
        ]
        out += [message(2, "workout_step", f) for f in steps]
    out.append(message(3, "event", [(253, "u32", ts(START)), (0, "enum", 0), (1, "enum", 0)]))
    out.append(message(3, "event", [(253, "u32", ts(_wall(PAUSE_AT))), (0, "enum", 0), (1, "enum", 4)]))
    out.append(message(3, "event", [(253, "u32", ts(_wall(PAUSE_AT)) + PAUSE_S), (0, "enum", 0), (1, "enum", 0)]))
    for tt, d, v, hr in samples:
        out.append(message(4, "record", [(253, "u32", ts(_wall(tt))), (5, "u32", round(d * 100)),
                                         (6, "u16", round(v * 1000)), (3, "u8", hr), (4, "u8", 85),
                                         (2, "u16", (250 + 500) * 5)]))
    for i, lap in enumerate(laps):
        fields = [(254, "u16", i), (2, "u32", ts(_wall(lap["start"]))), (7, "u32", lap["elapsed"] * 1000),
                  (8, "u32", lap["timer"] * 1000), (9, "u32", round(lap["dist"] * 100)),
                  (13, "u16", round(lap["speed"] * 1000)), (15, "u8", round(sum(lap["hrs"]) / len(lap["hrs"]))),
                  (16, "u8", max(lap["hrs"])), (17, "u8", 85), (23, "enum", lap["intensity"]),
                  (24, "enum", 2 if lap["step"] in (0, 4) else 1), (25, "enum", 1)]
        if with_workout:
            fields.append((71, "u16", lap["step"]))
        out.append(message(5, "lap", fields))
    out.append(message(6, "time_in_zone", [(253, "u32", ts(_wall(t))), (0, "u16", 18), (1, "u16", 0),
                                           (2, "u32", [0, 600000, 700000, 120000, 140000, 0, 0]),
                                           (6, "u8", [105, 132, 150, 155, 169, 193]), (10, "enum", 3),
                                           (11, "u8", 193)]))
    out.append(message(7, "session", [(2, "u32", ts(START)), (5, "enum", 1), (7, "u32", round((t + PAUSE_S) * 1000)),
                                      (8, "u32", round(t * 1000)), (9, "u32", round(dist * 100)), (16, "u8", 135),
                                      (17, "u8", 170), (24, "u8", 31), (192, "u8", 75), (193, "u8", 70)]))
    return build_messages(START, out)


def _zipped(fit: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("77_ACTIVITY.fit", fit)
    return buf.getvalue()


class _FitClient:
    def __init__(self, fit: bytes):
        self._payload = _zipped(fit)

    def download_activity(self, activity_id, fmt):
        return self._payload


def test_analyze_interval_session(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: _FitClient(interval_fit()))
    result = runner.invoke(app, ["activity", "analyze", "77"])
    assert result.exit_code == 0, result.stdout
    d = json.loads(result.stdout)["data"]
    a = d["activity"]
    assert a["sport"] == "running" and a["rpe"] == 7.0 and a["feel"] == "strong" and a["paused_s"] == 30
    assert d["cadence_unit"] == "spm"
    w = d["workout"]
    assert w["name"] == "Test Intervals"
    assert w["summary"] == "1.5 km warmup, 3 x (1:00 active @ 3:42-4:10/km, 1:00 recovery), 1.5 km cooldown"
    segs = d["segments"]
    assert [s["role"] for s in segs] == ["warmup", "rep", "recovery", "rep", "recovery", "rep", "recovery", "cooldown"]
    (iv,) = d["intervals"]
    assert iv["planned_reps"] == 3 and iv["completed_reps"] == 3 and iv["in_target_reps"] == 2
    assert iv["pace_by_rep"] == ["3:58/km", "4:04/km", "4:23/km"]
    assert d["pauses"] == [{"at_s": PAUSE_AT, "duration_s": PAUSE_S}]
    hr = d["zones"]["hr"]
    assert hr["max_hr"] == 193 and hr["zones"][1] == {"zone": 2, "low": 132, "high": 150, "time_s": 700, "pct": 44.9}


def test_analyze_no_workout(monkeypatch):
    monkeypatch.setattr(client, "load_client", lambda: _FitClient(interval_fit(with_workout=False)))
    result = runner.invoke(app, ["activity", "analyze", "77", "--miles"])
    assert result.exit_code == 0, result.stdout
    d = json.loads(result.stdout)["data"]
    assert d["workout"] is None and d["intervals"] == []
    assert len(d["segments"]) == 9
    assert any("no structured workout" in n for n in d["notes"])


_WORKOUTS = [{
    "index": 0, "workoutName": "Taper Quality", "timeCreated": "2026-10-09T13:57:23.0", "sport": "RUNNING",
    "steps": [
        {"stepIndex": 0, "intensity": "WARMUP", "durationType": "DISTANCE", "durationValue": 3218.0, "targetType": "OPEN",
         "targetValue": 0.0, "targetValueLow": None, "targetValueHigh": None, "notes": None},
        {"stepIndex": 1, "intensity": "ACTIVE", "durationType": "TIME", "durationValue": 300.0, "targetType": "SPEED",
         "targetValue": 0.0, "targetValueLow": 3.284, "targetValueHigh": 3.388, "notes": None},
        {"stepIndex": 2, "intensity": "RECOVERY", "durationType": "TIME", "durationValue": 120.0, "targetType": "HEART_RATE",
         "targetValue": 0.0, "targetValueLow": 220.0, "targetValueHigh": 240.0, "notes": None},
        {"stepIndex": 3, "intensity": None, "durationType": "REPEAT_UNTIL_STEPS_CMPLT", "durationValue": 1.0,
         "targetType": None, "targetValue": 3.0, "targetValueLow": None, "targetValueHigh": None, "notes": None},
        {"stepIndex": 4, "intensity": "COOLDOWN", "durationType": "OPEN", "durationValue": None, "targetType": "OPEN",
         "targetValue": 0.0, "targetValueLow": None, "targetValueHigh": None, "notes": "Easy home"},
    ],
}]


def test_activity_workout_command(monkeypatch):
    monkeypatch.setattr(client, "api_request", lambda method, path, **kw: _WORKOUTS)
    result = runner.invoke(app, ["activity", "workout", "77", "--miles"])
    assert result.exit_code == 0, result.stdout
    d = json.loads(result.stdout)["data"]
    (w,) = d["workouts"]
    assert w["name"] == "Taper Quality" and w["sport"] == "running"
    assert w["summary"] == ("2 mi warmup, 3 x (5:00 active @ 7:55-8:10/mi, 2:00 recovery @ 120-140 bpm), "
                            "lap button cooldown")
    assert w["steps"][4] == {"step": 4, "intensity": "cooldown", "duration": {"type": "open"}, "notes": "Easy home"}
