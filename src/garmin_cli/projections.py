from __future__ import annotations

from typing import Any

from garmin_cli import state
from garmin_cli.output import round_or_none

# ── Shared unit helpers (ported from the official-API CLI) ─────

M_PER_MI = 1609.344
FEEL = {0: "very_weak", 25: "weak", 50: "normal", 75: "strong", 100: "very_strong"}


def distance(meters: Any, miles: bool) -> float | None:
    """Meters -> miles or km (2 dp), preserving None."""
    m = round_or_none(meters, 3)
    if m is None:
        return None
    return round(m / M_PER_MI, 2) if miles else round(m / 1000, 2)


def pace(speed_mps: Any, miles: bool) -> str | None:
    """m/s -> ``"m:ss/mi"`` or ``"m:ss/km"``; None for missing/zero speed."""
    v = round_or_none(speed_mps, 6)
    if not v or v <= 0:
        return None
    secs = round((M_PER_MI if miles else 1000) / v)
    return f"{secs // 60}:{secs % 60:02d}/{'mi' if miles else 'km'}"

# ── Activity projections (ported from the official-API CLI) ────
#
# Snake_case shapes with stable field names — the contract the
# coaching pipeline consumes (id, type, start_local, duration_s,
# distance_mi, te_label, hr_zones_s, rpe, feel). ``--full`` bypasses
# all projections and returns the raw payload.

_METERS_PER_MILE = 1609.34


def _dig(d: Any, path: str) -> Any:
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _lower(value: Any) -> str | None:
    return value.lower() if isinstance(value, str) else None


def _rpe(value: Any) -> float | None:
    """Garmin stores self-reported RPE as 10-100; the athlete picked 1-10."""
    v = round_or_none(value, 1)
    return round(v / 10, 1) if v is not None else None


def _feel(value: Any) -> str | None:
    """Self-reported workout feel, stored as 0/25/50/75/100."""
    v = round_or_none(value, 0)
    return FEEL.get(int(v), str(int(v))) if v is not None else None


def _hr_zone_seconds(a: dict) -> list[float] | None:
    """Activity-search time in HR zones 1-5, in seconds."""
    zones = [round_or_none(a.get(f"hrTimeInZone_{i}"), 0) for i in range(1, 6)]
    return [z or 0 for z in zones] if any(z is not None for z in zones) else None


def slim_activity(a: dict, miles: bool = False) -> dict:
    """Project one activity-search item to the slim summary shape."""
    unit = "mi" if miles else "km"
    return {
        "id": a.get("activityId"),
        "name": a.get("activityName"),
        "type": _dig(a, "activityType.typeKey"),
        "start_local": a.get("startTimeLocal"),
        "duration_s": round_or_none(a.get("duration"), 1),
        "moving_s": round_or_none(a.get("movingDuration"), 1),
        f"distance_{unit}": distance(a.get("distance"), miles),
        "pace": pace(a.get("averageSpeed"), miles),
        "avg_hr": round_or_none(a.get("averageHR"), 0),
        "max_hr": round_or_none(a.get("maxHR"), 0),
        "calories": round_or_none(a.get("calories"), 0),
        "elevation_gain_m": round_or_none(a.get("elevationGain"), 1),
        "training_load": round_or_none(a.get("activityTrainingLoad"), 1),
        "aerobic_te": round_or_none(a.get("aerobicTrainingEffect"), 1),
        "anaerobic_te": round_or_none(a.get("anaerobicTrainingEffect"), 1),
        "te_label": _lower(a.get("trainingEffectLabel")),
        "avg_cadence_spm": round_or_none(
            a.get("averageRunningCadenceInStepsPerMinute"), 0
        ),
        "hr_zones_s": _hr_zone_seconds(a),
    }


def project_activity_list(activities: list[dict], miles: bool = False) -> list[dict]:
    """Slim every activity in a list to the summary shape."""
    return [slim_activity(a, miles=miles) for a in activities]


def _split_summaries(rows: Any) -> list[dict]:
    if not isinstance(rows, list):
        return []
    return [
        {
            "type": _lower(r.get("splitType")),
            "count": r.get("noOfSplits"),
            "distance_m": round_or_none(r.get("distance"), 1),
            "duration_s": round_or_none(r.get("duration"), 1),
        }
        for r in rows
        if isinstance(r, dict)
    ]


def project_activity(activity: dict, miles: bool = False) -> dict:
    """Project one activity detail payload (``summaryDTO`` shape).

    Falls back to the summary projection when the payload is a bare
    search item without a ``summaryDTO``.
    """
    s = activity.get("summaryDTO")
    if not isinstance(s, dict):
        return slim_activity(activity, miles=miles)
    unit = "mi" if miles else "km"
    stride = round_or_none(s.get("strideLength"), 2)
    return {
        "id": activity.get("activityId"),
        "name": activity.get("activityName"),
        "type": _dig(activity, "activityTypeDTO.typeKey"),
        "location": activity.get("locationName"),
        "start_local": s.get("startTimeLocal"),
        "start_gmt": s.get("startTimeGMT"),
        "duration_s": round_or_none(s.get("duration"), 1),
        "moving_s": round_or_none(s.get("movingDuration"), 1),
        "elapsed_s": round_or_none(s.get("elapsedDuration"), 1),
        f"distance_{unit}": distance(s.get("distance"), miles),
        "pace": pace(s.get("averageSpeed"), miles),
        "avg_speed_mps": round_or_none(s.get("averageSpeed"), 3),
        "avg_hr": round_or_none(s.get("averageHR"), 0),
        "max_hr": round_or_none(s.get("maxHR"), 0),
        "avg_power": round_or_none(s.get("averagePower"), 0),
        "normalized_power": round_or_none(s.get("normalizedPower"), 0),
        "calories": round_or_none(s.get("calories"), 0),
        "elevation_gain_m": round_or_none(s.get("elevationGain"), 1),
        "elevation_loss_m": round_or_none(s.get("elevationLoss"), 1),
        "aerobic_te": round_or_none(s.get("trainingEffect"), 1),
        "anaerobic_te": round_or_none(s.get("anaerobicTrainingEffect"), 1),
        "te_label": _lower(s.get("trainingEffectLabel")),
        "aerobic_te_message": _lower(s.get("aerobicTrainingEffectMessage")),
        "anaerobic_te_message": _lower(s.get("anaerobicTrainingEffectMessage")),
        "training_load": round_or_none(s.get("activityTrainingLoad"), 1),
        "rpe": _rpe(s.get("directWorkoutRpe")),
        "feel": _feel(s.get("directWorkoutFeel")),
        "compliance_score": s.get("directWorkoutComplianceScore"),
        "gap_pace": pace(s.get("avgGradeAdjustedSpeed"), miles),
        "avg_cadence_spm": round_or_none(s.get("averageRunCadence"), 0),
        "stride_length_m": round(stride / 100, 2) if stride is not None else None,
        "gct_ms": round_or_none(s.get("groundContactTime"), 0),
        "vertical_oscillation_cm": round_or_none(s.get("verticalOscillation"), 1),
        "vertical_ratio_pct": round_or_none(s.get("verticalRatio"), 1),
        "intensity_min": {
            "moderate": s.get("moderateIntensityMinutes"),
            "vigorous": s.get("vigorousIntensityMinutes"),
        },
        "body_battery_change": s.get("differenceBodyBattery"),
        "stamina_start_pct": round_or_none(s.get("beginPotentialStamina"), 0),
        "stamina_end_pct": round_or_none(s.get("endPotentialStamina"), 0),
        "split_summaries": _split_summaries(activity.get("splitSummaries")),
        "lap_count": _dig(activity, "metadataDTO.lapCount"),
        "file_format": _dig(activity, "metadataDTO.fileFormat.formatKey"),
        "device_manufacturer": _dig(activity, "metadataDTO.manufacturer"),
    }


def project_activity_samples(details: dict) -> dict:
    """Turn a details payload's index-addressed metric rows into named columns."""
    descriptors = details.get("metricDescriptors") or []
    keys = [
        d.get("key")
        for d in sorted(descriptors, key=lambda d: d.get("metricsIndex", 0))
        if isinstance(d, dict)
    ]
    rows = []
    for row in details.get("activityDetailMetrics") or []:
        values = row.get("metrics") or []
        rows.append(
            {k: (values[i] if i < len(values) else None) for i, k in enumerate(keys)}
        )
    return {"metrics": keys, "count": len(rows), "samples": rows}


def project_sleep(sleep: dict) -> dict:
    """Project sleep data to a curated summary.

    Keys produced (when source data is available):
        duration_hours, deep_pct, light_pct, rem_pct, awake_pct,
        sleep_score, resting_hr.

    Falls back to the raw payload when the input is non-empty but
    no known keys matched (e.g. API contract drift).
    """
    dto = sleep.get("dailySleepDTO") or {}
    total_sec = dto.get("sleepTimeSeconds")
    if not total_sec:
        result: dict[str, Any] = {}
    else:
        result = {
            "duration_hours": round(total_sec / 3600, 2),
        }

        stages: list[tuple[str, str]] = [
            ("deep_pct", "deepSleepSeconds"),
            ("light_pct", "lightSleepSeconds"),
            ("rem_pct", "remSleepSeconds"),
            ("awake_pct", "awakeSleepSeconds"),
        ]
        for key, src in stages:
            sec = dto.get(src)
            if sec is not None:
                result[key] = round(sec / total_sec * 100, 2)

        sleep_score_val = None
        sleep_scores = dto.get("sleepScores")
        if isinstance(sleep_scores, dict):
            overall = sleep_scores.get("overall")
            if isinstance(overall, dict):
                val = overall.get("value")
                if isinstance(val, (int, float)):
                    sleep_score_val = val
        if sleep_score_val is not None:
            result["sleep_score"] = sleep_score_val
        else:
            overall = sleep.get("overallSleepScore")
            if isinstance(overall, dict):
                result["sleep_score"] = overall.get("value")

        rr = sleep.get("restingHeartRate")
        if rr is not None:
            result["resting_hr"] = rr

    # Fall back to raw payload to prevent silent data loss
    if not result and sleep:
        return sleep
    return result


def project_summary(stats: dict) -> dict:
    """Project a daily stats summary to a curated view.

    Keys produced (when source data is available):
        steps, step_goal_pct, distance_km, active_minutes,
        highly_active_minutes, moderate_intensity_minutes,
        vigorous_intensity_minutes, resting_hr, hr_range, floors, calories,
        avg_spo2, avg_respiration, avg_stress, max_stress, body_battery,
        body_battery_high, body_battery_low.

    Falls back to the raw payload when the input is non-empty but
    no known keys matched (e.g. API contract drift).
    """
    result: dict[str, Any] = {}

    steps = stats.get("totalSteps")
    if steps is not None:
        result["steps"] = steps
        goal = stats.get("dailyStepGoal") or stats.get("stepGoal")
        if goal:
            result["step_goal_pct"] = round(steps / goal * 100, 1)

    dist = stats.get("totalDistanceMeters")
    if dist is not None:
        result["distance_km"] = round(dist / 1000, 2)

    active = stats.get("activeSeconds")
    if active is not None:
        result["active_minutes"] = round(active / 60)

    highly = stats.get("highlyActiveSeconds")
    if highly is not None:
        result["highly_active_minutes"] = round(highly / 60)

    moderate = stats.get("moderateIntensityMinutes")
    if moderate is not None:
        result["moderate_intensity_minutes"] = moderate

    vigorous = stats.get("vigorousIntensityMinutes")
    if vigorous is not None:
        result["vigorous_intensity_minutes"] = vigorous

    rr = stats.get("restingHeartRate")
    if rr is not None:
        result["resting_hr"] = rr

    hr_min = stats.get("minHeartRate")
    hr_max = stats.get("maxHeartRate")
    if hr_min is not None and hr_max is not None:
        result["hr_range"] = f"{hr_min}-{hr_max}"

    floors = stats.get("floorsAscended")
    if floors is not None:
        result["floors"] = floors

    cals = stats.get("totalKilocalories")
    if cals is None:
        cals = stats.get("caloriesOut")
    if cals is not None:
        result["calories"] = round(cals)

    spo2 = stats.get("averageSpo2")
    if spo2 is not None:
        result["avg_spo2"] = spo2

    resp = stats.get("avgWakingRespirationValue")
    if resp is not None:
        result["avg_respiration"] = resp

    avg_stress = stats.get("averageStressLevel")
    if avg_stress is not None:
        result["avg_stress"] = avg_stress

    max_stress = stats.get("maxStressLevel")
    if max_stress is not None:
        result["max_stress"] = max_stress

    bb_recent = stats.get("bodyBatteryMostRecentValue")
    if bb_recent is not None:
        result["body_battery"] = bb_recent

    bb_high = stats.get("bodyBatteryHighestValue")
    if bb_high is not None:
        result["body_battery_high"] = bb_high

    bb_low = stats.get("bodyBatteryLowestValue")
    if bb_low is not None:
        result["body_battery_low"] = bb_low

    # Fall back to raw payload to prevent silent data loss
    if not result and stats:
        return stats
    return result


_SPLIT_TYPE_LABELS: dict[str, str] = {
    "INTERVAL_WARMUP": "Warmup",
    "INTERVAL_ACTIVE": "Interval",
    "INTERVAL_COOLDOWN": "Cooldown",
    "INTERVAL_REST": "Rest",
    "RWD_RUN": "Run",
    "RWD_WALK": "Walk",
    "RWD_STAND": "Pause",
    "RWD_OTHER": "Other",
}


def _format_pace(duration_min: float, distance_mi: float) -> str:
    """Return pace as mm:ss per mile, or '--' when not meaningful."""
    if distance_mi <= 0 or duration_min <= 0:
        return "--"
    pace = duration_min / distance_mi
    mins = int(pace)
    secs = round((pace - mins) * 60)
    return f"{mins}:{secs:02d}"


def _lap_intensity_label(raw: str) -> str:
    """Map lap intensityType to a human label."""
    labels = {
        "INTERVAL": "Interval",
        "ACTIVE": "Active",
        "REST": "Rest",
        "WARMUP": "Warmup",
        "COOLDOWN": "Cooldown",
        "RECOVERY": "Recovery",
    }
    return labels.get(raw, raw)


def project_splits(activity: dict) -> dict:
    """Project per-lap data from ``get_activity_splits()`` to curated fields.

    Expects the ``lapDTOs`` payload returned by the Garmin Connect
    ``/splits`` endpoint (rich per-lap data with cadence, power,
    stride, ground contact time, etc.).
    """
    laps_raw: list[dict] = activity.get("lapDTOs") or []

    laps = []
    total_mi = 0.0
    total_dur_s = 0.0
    for s in laps_raw:
        distance_m = s.get("distance") or 0
        distance_mi = round(distance_m / 1609.34, 2)
        duration_sec = s.get("duration") or 0
        duration_min = round(duration_sec / 60, 1)
        pace_str = _format_pace(duration_min, distance_mi)

        total_mi += distance_mi
        total_dur_s += duration_sec

        intensity = _lap_intensity_label(s.get("intensityType", ""))

        entry: dict[str, Any] = {
            "distance_mi": distance_mi,
            "duration_min": duration_min,
            "pace_per_mi": pace_str,
            "lap_type": intensity,
        }

        # Remap Garmin API field names to stable output keys
        for src, dest in [
            ("averageHR", "avg_hr"),
            ("maxHR", "max_hr"),
            ("averageRunCadence", "cadence"),
            ("strideLength", "stride_length"),
            ("verticalOscillation", "vertical_oscillation"),
            ("averagePower", "avg_power"),
            ("normalizedPower", "normalized_power"),
            ("groundContactTime", "ground_contact_ms"),
            ("calories", "calories"),
            ("movingDuration", "moving_duration_s"),
        ]:
            val = s.get(src)
            if val is not None:
                entry[dest] = val if dest != "cadence" else round(val)
            else:
                entry[dest] = None

        laps.append(entry)

    # Date comes from the first lap's startTimeGMT if available
    date = laps_raw[0].get("startTimeGMT") if laps_raw else None

    return {
        "date": date,
        "total_distance_mi": round(total_mi, 2),
        "total_duration_sec": round(total_dur_s, 1),
        "lap_count": len(laps),
        "splits": laps,
    }


def project_training_status(status: dict) -> dict:
    """Project training status data to a curated summary.

    Keys produced (when source data is available):
        status, load, load_ratio, hrv_status, hrv_avg,
        acute_load, chronic_load, focus.

    Falls back to the raw payload when the input is non-empty but
    no known keys matched (e.g. API contract drift).
    """
    result: dict[str, Any] = {}

    ts = status.get("trainingStatus")
    if ts:
        result["status"] = ts

    load = status.get("currentLoad")
    if load is not None:
        result["load"] = load

    lr = status.get("loadRatio")
    if lr is not None:
        result["load_ratio"] = lr

    hrv_s = status.get("hrvStatus")
    if hrv_s:
        result["hrv_status"] = hrv_s

    hrv = status.get("hrv7dAvg")
    if hrv is not None:
        result["hrv_avg"] = hrv

    al = status.get("acuteLoad")
    if al is not None:
        result["acute_load"] = al

    cl = status.get("chronicLoad")
    if cl is not None:
        result["chronic_load"] = cl

    focus = status.get("focus")
    if focus:
        result["focus"] = focus

    # Fall back to raw payload to prevent silent data loss
    if not result and status:
        return status
    return result


def project_weekly_volume(data: dict) -> dict:
    """Project a weekly running volume summary dict.

    Keys produced (when source data is available):
        week_total_mi, previous_week_mi, four_week_avg_mi,
        run_count, longest_run_mi, total_duration_hours, avg_daily_mi.
    """
    return data


def project_respiration(resp: dict) -> dict:
    """Project a day's respiration payload to its summary scalars.

    The raw payload carries per-minute sample arrays (tens of KB); the
    summary values are what callers actually use.
    """
    result: dict[str, Any] = {}
    mapping = [
        ("calendarDate", "date"),
        ("avgWakingRespirationValue", "avg_waking"),
        ("avgSleepRespirationValue", "avg_sleep"),
        ("highestRespirationValue", "highest"),
        ("lowestRespirationValue", "lowest"),
    ]
    for src, dest in mapping:
        val = resp.get(src)
        if val is not None:
            result[dest] = val
    if not result and resp:
        return resp
    return result


def project_spo2(spo2: dict) -> dict:
    """Project a day's SpO2 payload to its summary scalars."""
    result: dict[str, Any] = {}
    mapping = [
        ("calendarDate", "date"),
        ("averageSpO2", "avg_spo2"),
        ("lowestSpO2", "lowest_spo2"),
        ("latestSpO2", "latest_spo2"),
        ("avgSleepSpO2", "avg_sleep_spo2"),
        ("lastSevenDaysAvgSpO2", "avg_7d_spo2"),
    ]
    for src, dest in mapping:
        val = spo2.get(src)
        if val is not None:
            result[dest] = val
    if not result and spo2:
        return {"date": spo2.get("calendarDate"), "no_data": True}
    return result


def project_resting_hr(rows: list) -> list:
    """Slim ``get_rhr_daily`` rows to ``{date, resting_hr}``."""
    result = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        result.append(
            {"date": row.get("calendarDate"), "resting_hr": row.get("value")}
        )
    return result


def project_vo2max(entries: list) -> list:
    """Project max-metrics entries to per-day VO2max rows.

    Each entry's ``generic`` block carries the running VO2max; a
    ``cycling`` block, when present, is projected alongside.
    """
    result = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        generic = entry.get("generic") or {}
        cycling = entry.get("cycling") or {}
        row: dict[str, Any] = {
            "date": generic.get("calendarDate") or cycling.get("calendarDate")
        }
        if generic.get("vo2MaxValue") is not None:
            row["vo2_max"] = generic["vo2MaxValue"]
        if generic.get("vo2MaxPreciseValue") is not None:
            row["vo2_max_precise"] = generic["vo2MaxPreciseValue"]
        if generic.get("sport"):
            row["sport"] = generic["sport"]
        if generic.get("fitnessAge") is not None:
            row["fitness_age"] = generic["fitnessAge"]
        if cycling.get("vo2MaxValue") is not None:
            row["cycling_vo2_max"] = cycling["vo2MaxValue"]
        result.append(row)
    return result


def project_hr_zones(profiles: list) -> list:
    """Project heart-rate zone profiles to explicit per-zone bands.

    Upstream gives zone *floors* only; each zone's band is
    ``floor[i] .. floor[i+1] - 1`` and the top zone runs to the
    profile's max HR. Every zone dict carries ``low`` and ``high`` —
    the shape the coaching pipeline reads (``zones[].high``).
    """
    result = []
    for prof in profiles or []:
        if not isinstance(prof, dict):
            continue
        floors = [prof.get(f"zone{i}Floor") for i in range(1, 6)]
        max_hr = prof.get("maxHeartRateUsed")
        zones = []
        for i, low in enumerate(floors):
            if low is None:
                continue
            if i + 1 < len(floors) and floors[i + 1] is not None:
                high = floors[i + 1] - 1
            else:
                high = max_hr
            zones.append({"zone": i + 1, "low": low, "high": high})
        result.append(
            {
                "sport": prof.get("sport"),
                "training_method": prof.get("trainingMethod"),
                "max_hr": max_hr,
                "lactate_threshold_hr": prof.get("lactateThresholdHeartRateUsed"),
                "resting_hr": prof.get("restingHeartRateUsed"),
                "zones": zones,
            }
        )
    return result


def _format_duration(total_seconds: float) -> str:
    total_seconds = int(round(total_seconds))
    h, rem = divmod(total_seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def project_race_predictions(pred: dict) -> dict:
    """Project race predictions to seconds + display strings per distance."""
    result: dict[str, Any] = {}
    if pred.get("calendarDate"):
        result["date"] = pred["calendarDate"]
    for src, dest in [
        ("time5K", "5k"),
        ("time10K", "10k"),
        ("timeHalfMarathon", "half_marathon"),
        ("timeMarathon", "marathon"),
    ]:
        val = pred.get(src)
        if val is not None:
            result[f"{dest}_s"] = val
            result[f"{dest}_time"] = _format_duration(val)
    if not result and pred:
        return pred
    return result


# ── Generic dispatcher (used by command infrastructure) ────────


def project(kind: str, payload: Any, miles: bool = False) -> Any:
    """Dispatch *payload* through the appropriate projection.

    When ``state.full`` is ``True`` the raw payload is returned unchanged.

    Supported *kind* values:
        activity, activity_list, sleep, summary, training_status,
        weekly_volume.
    All other kinds pass through unchanged (but still respect the
    ``--full`` flag).
    """
    if state.full:
        return payload

    if kind == "activity" and isinstance(payload, dict):
        return project_activity(payload, miles=miles)
    if kind == "activity_list" and isinstance(payload, list):
        return project_activity_list(payload, miles=miles)
    if kind == "sleep" and isinstance(payload, dict):
        return project_sleep(payload)
    if kind == "summary" and isinstance(payload, dict):
        return project_summary(payload)
    if kind == "training_status" and isinstance(payload, dict):
        return project_training_status(payload)
    if kind == "splits" and isinstance(payload, dict):
        return project_splits(payload)
    if kind == "weekly_volume" and isinstance(payload, dict):
        return project_weekly_volume(payload)
    if kind == "respiration" and isinstance(payload, dict):
        return project_respiration(payload)
    if kind == "spo2" and isinstance(payload, dict):
        return project_spo2(payload)
    if kind == "resting_hr" and isinstance(payload, list):
        return project_resting_hr(payload)
    if kind == "vo2max" and isinstance(payload, list):
        return project_vo2max(payload)
    if kind == "hr_zones" and isinstance(payload, list):
        return project_hr_zones(payload)
    if kind == "race_predictions" and isinstance(payload, dict):
        return project_race_predictions(payload)
    # Remaining kinds (heart_rate, steps, body_battery, hrv, stress,
    # weight, readiness, records, progress) pass through raw so
    # projection functions can be added later without touching callers.
    return payload
