"""
Pure summarisation and formatting helpers.

Every function here takes a raw Garmin JSON blob and returns a small dict.
No network, no I/O, no global state — which is why the test suite needs no
mocks, no fixtures and no credentials.

Garmin's responses are machine-oriented and enormous: sleep includes
per-minute movement arrays, body battery a full day of timestamped readings.
Dumping that into a model's context is slow, expensive, and measurably
degrades answer quality. These helpers cut each payload to the handful of
fields an athlete actually asks about.
"""

from datetime import date, datetime, timedelta

# Sports measured in pace (min/km) rather than speed (km/h).
PACE_SPORTS = ("running", "walking", "hiking")

# A long ultra can log hundreds of laps; cap what reaches the model.
MAX_LAPS = 60


# --------------------------------------------------------------------------
# Primitives
# --------------------------------------------------------------------------

def compact(d: dict) -> dict:
    """Drop None values so the model never sees empty fields.

    A key present with value null invites the model to hallucinate meaning;
    an absent key is unambiguous.
    """
    return {k: v for k, v in d.items() if v is not None}


def first_item(raw) -> dict:
    """Normalise Garmin's inconsistent list-vs-dict wrapping to a dict."""
    if isinstance(raw, list):
        raw = raw[0] if raw else {}
    return raw if isinstance(raw, dict) else {}


def as_list(raw) -> list:
    """Normalise Garmin's inconsistent dict-vs-list wrapping to a list of dicts.

    The mirror of first_item. The unofficial API sometimes wraps a collection
    in a dict and sometimes returns it bare; isolating that here keeps the
    quirk out of the summarisers.
    """
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def fmt_duration(sec) -> str | None:
    """3725 -> '1:02:05';  65 -> '1:05'."""
    if sec is None:
        return None
    sec = int(round(float(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def fmt_pace(mps) -> str | None:
    """3.2 m/s -> '5:12 /km'."""
    if not mps:
        return None
    sec_per_km = 1000.0 / float(mps)
    m, s = divmod(int(round(sec_per_km)), 60)
    return f"{m}:{s:02d} /km"


def monday_of(d: date) -> date:
    """The Monday of the ISO week containing d."""
    return d - timedelta(days=d.weekday())


def _km(meters) -> float | None:
    return round(float(meters) / 1000.0, 2) if meters else None


# --------------------------------------------------------------------------
# Readiness snapshot pieces
# --------------------------------------------------------------------------

def summarize_readiness(raw) -> dict:
    """Training readiness score, level and the feedback phrase."""
    d = first_item(raw)
    return compact({
        "score": d.get("score"),
        "level": d.get("level"),
        "feedback": d.get("feedbackShort") or d.get("feedbackLong"),
        "recovery_time_hours": d.get("recoveryTime"),
        "acute_load": d.get("acuteLoad"),
        "sleep_score": d.get("sleepScore"),
    })


def summarize_hrv(raw) -> dict:
    """Last night's HRV against the athlete's own balanced baseline."""
    summary = (first_item(raw).get("hrvSummary") or {})
    baseline = (summary.get("baseline") or {})
    return compact({
        "last_night_avg_ms": summary.get("lastNightAvg"),
        "last_night_5min_high_ms": summary.get("lastNight5MinHigh"),
        "status": summary.get("status"),
        "baseline_balanced_low": baseline.get("balancedLow"),
        "baseline_balanced_high": baseline.get("balancedUpper"),
    })


def summarize_body_battery(raw) -> dict:
    """Current, high and low body battery for the day."""
    d = first_item(raw)
    readings = d.get("bodyBatteryValuesArray") or []

    levels = []
    for r in readings:
        # Rows look like [timestamp, status, level, version].
        if isinstance(r, (list, tuple)) and len(r) >= 3 and r[2] is not None:
            levels.append(r[2])

    current = levels[-1] if levels else None
    return compact({
        "current": current,
        "high": max(levels) if levels else None,
        "low": min(levels) if levels else None,
        "charged": d.get("charged"),
        "drained": d.get("drained"),
    })


def summarize_daily_stats(raw) -> dict:
    """Resting HR, stress and steps for the day."""
    d = first_item(raw)
    return compact({
        "resting_hr": d.get("restingHeartRate"),
        "avg_stress": d.get("averageStressLevel"),
        "max_stress": d.get("maxStressLevel"),
        "steps": d.get("totalSteps"),
    })


# --------------------------------------------------------------------------
# Sleep
# --------------------------------------------------------------------------

def summarize_sleep(raw) -> dict:
    """Sleep score and the stage breakdown, without the per-minute arrays."""
    raw = first_item(raw)
    dto = raw.get("dailySleepDTO") or {}
    score = ((dto.get("sleepScores") or {}).get("overall") or {}).get("value")

    return compact({
        "sleep_score": score,
        "quality": ((dto.get("sleepScores") or {}).get("overall") or {}).get("qualifierKey"),
        "total_sleep": fmt_duration(dto.get("sleepTimeSeconds")),
        "deep": fmt_duration(dto.get("deepSleepSeconds")),
        "light": fmt_duration(dto.get("lightSleepSeconds")),
        "rem": fmt_duration(dto.get("remSleepSeconds")),
        "awake": fmt_duration(dto.get("awakeSleepSeconds")),
        "avg_overnight_hrv_ms": raw.get("avgOvernightHrv"),
        "resting_hr": raw.get("restingHeartRate"),
    })


# --------------------------------------------------------------------------
# Activities
# --------------------------------------------------------------------------

def summarize_activity(a: dict) -> dict:
    """One workout, with sport-appropriate units."""
    a = a or {}
    type_key = ((a.get("activityType") or {}).get("typeKey") or "").lower()
    is_pace_sport = any(s in type_key for s in PACE_SPORTS)
    speed = a.get("averageSpeed")

    return compact({
        "id": a.get("activityId"),
        "name": a.get("activityName"),
        "type": type_key or None,
        "start": a.get("startTimeLocal"),
        "distance_km": _km(a.get("distance")),
        "duration": fmt_duration(a.get("duration")),
        "avg_pace": fmt_pace(speed) if is_pace_sport else None,
        "avg_speed_kmh": round(speed * 3.6, 1) if speed and not is_pace_sport else None,
        "avg_hr": a.get("averageHR"),
        "max_hr": a.get("maxHR"),
        "elevation_gain_m": round(a["elevationGain"]) if a.get("elevationGain") else None,
        "calories": a.get("calories"),
        "aerobic_training_effect": a.get("aerobicTrainingEffect"),
        "anaerobic_training_effect": a.get("anaerobicTrainingEffect"),
    })


def summarize_activities(raw) -> list:
    """A list of workouts, newest first as Garmin returns them."""
    return [summarize_activity(a) for a in as_list(raw)]


def summarize_splits(raw) -> list:
    """Per-lap distance, duration, pace and HR."""
    laps = as_list(first_item(raw).get("lapDTOs"))
    out = []
    for i, lap in enumerate(laps[:MAX_LAPS], start=1):
        speed = lap.get("averageSpeed")
        out.append(compact({
            "lap": i,
            "distance_km": _km(lap.get("distance")),
            "duration": fmt_duration(lap.get("duration")),
            "pace": fmt_pace(speed),
            "avg_hr": lap.get("averageHR"),
            "max_hr": lap.get("maxHR"),
            "elevation_gain_m": round(lap["elevationGain"]) if lap.get("elevationGain") else None,
        }))
    return out


def summarize_hr_zones(raw) -> list:
    """Time and percentage in each heart rate zone."""
    zones = as_list(raw)
    total = sum(z.get("secsInZone") or 0 for z in zones)
    out = []
    for z in zones:
        secs = z.get("secsInZone") or 0
        out.append(compact({
            "zone": z.get("zoneNumber"),
            "low_bpm": round(z["zoneLowBoundary"]) if z.get("zoneLowBoundary") else None,
            "time": fmt_duration(secs),
            "percent": round(100.0 * secs / total, 1) if total else 0.0,
        }))
    return out


# --------------------------------------------------------------------------
# Weekly rollup
# --------------------------------------------------------------------------

def _start_date(a: dict) -> date | None:
    raw = a.get("startTimeLocal") or a.get("startTimeGMT")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "")).date()
    except ValueError:
        try:
            return datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def group_by_week(activities, first_week: date, weeks: int) -> list:
    """Bin activities into Monday-start weeks, newest first.

    Every Monday in the range is pre-seeded, so a week with no training
    appears as sessions: 0 rather than vanishing. An absent week is data:
    a gap the model can comment on.
    """
    buckets: dict[date, list] = {
        first_week + timedelta(weeks=i): [] for i in range(weeks)
    }

    for a in as_list(activities):
        d = _start_date(a)
        if d is None:
            continue
        wk = monday_of(d)
        if wk in buckets:
            buckets[wk].append(a)

    # Oldest-first, because a delta can only be computed forwards.
    rows = []
    prev_distance = None
    for wk in sorted(buckets):
        acts = buckets[wk]
        distance = sum(a.get("distance") or 0 for a in acts)
        duration = sum(a.get("duration") or 0 for a in acts)
        elevation = sum(a.get("elevationGain") or 0 for a in acts)
        hrs = [a["averageHR"] for a in acts if a.get("averageHR")]

        sports: dict[str, int] = {}
        for a in acts:
            key = ((a.get("activityType") or {}).get("typeKey") or "other").lower()
            sports[key] = sports.get(key, 0) + 1

        change = None
        if prev_distance:
            change = round(100.0 * (distance - prev_distance) / prev_distance, 1)

        rows.append(compact({
            "week_starting": wk.isoformat(),
            "sessions": len(acts),
            "distance_km": round(distance / 1000.0, 2) if distance else 0,
            "duration": fmt_duration(duration) if duration else None,
            "elevation_gain_m": round(elevation) if elevation else None,
            "avg_hr": round(sum(hrs) / len(hrs)) if hrs else None,
            "sports": sports or None,
            "distance_change_pct": change,
        }))
        prev_distance = distance

    # Humans read backwards.
    return list(reversed(rows))


# --------------------------------------------------------------------------
# Fitness and predictions
# --------------------------------------------------------------------------

def summarize_max_metrics(raw) -> dict:
    """VO2 max, running and cycling."""
    d = first_item(raw)
    generic = d.get("generic") or {}
    cycling = d.get("cycling") or {}
    return compact({
        "vo2_max_running": generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue"),
        "vo2_max_cycling": cycling.get("vo2MaxPreciseValue") or cycling.get("vo2MaxValue"),
        "fitness_age": generic.get("fitnessAge"),
    })


def summarize_training_status(raw) -> dict:
    """Garmin's training-status phrase and load balance."""
    raw = first_item(raw)
    recent = raw.get("mostRecentTrainingStatus") or {}
    per_device = recent.get("latestTrainingStatusData") or {}

    # Keyed by device id; take whichever device reported.
    data = {}
    for value in per_device.values():
        if isinstance(value, dict):
            data = value
            break

    return compact({
        "status": data.get("trainingStatusFeedbackPhrase"),
        "load_trend": data.get("loadLevelTrend"),
        "weekly_load": data.get("weeklyTrainingLoad"),
    })


def summarize_race_predictions(raw) -> dict:
    """Predicted race times, formatted."""
    d = first_item(raw)
    return compact({
        "5k": fmt_duration(d.get("time5K")),
        "10k": fmt_duration(d.get("time10K")),
        "half_marathon": fmt_duration(d.get("timeHalfMarathon")),
        "marathon": fmt_duration(d.get("timeMarathon")),
    })
