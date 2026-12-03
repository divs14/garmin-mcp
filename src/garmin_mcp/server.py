"""
FastMCP server exposing six read-only, athlete-focused Garmin tools.

Tool boundaries are drawn around athlete questions, not Garmin endpoints:
"should I train hard today?" needs readiness, HRV, body battery and resting
HR together, so one tool fans out to four endpoints and returns one object.

IMPORTANT: with the stdio transport, stdout *is* the protocol channel. A
stray print() corrupts a JSON-RPC frame and the client drops the connection
with an opaque parse error. All logging goes to stderr.
"""

import functools
import logging
import sys
from datetime import date, timedelta

from mcp.server.fastmcp import FastMCP

from . import utils
from .client import NotLoggedInError, get_client

logging.basicConfig(stream=sys.stderr, level=logging.INFO)
log = logging.getLogger("garmin-mcp")

mcp = FastMCP("garmin")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _handle_auth(fn):
    """Turn 'you never logged in' into a readable payload, not a stack trace."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except NotLoggedInError as exc:
            return {"error": str(exc)}
    return wrapper


def _section(summarize, fn, *args):
    """Run one Garmin call with per-endpoint fault isolation.

    A missing body-battery reading is a local problem and should degrade one
    field. An expired token is global and must be reported once, at the top,
    by _handle_auth — hence the deliberate re-raise.
    """
    try:
        return summarize(fn(*args))
    except NotLoggedInError:
        raise
    except Exception as exc:
        log.warning("Garmin call %s failed: %s", getattr(fn, "__name__", fn), exc)
        return {"error": f"{type(exc).__name__}: {exc}"}


def _day(day: str | None) -> str:
    """Default to today, in the YYYY-MM-DD form Garmin expects."""
    return day or date.today().isoformat()


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------

@mcp.tool()
@_handle_auth
def get_readiness_snapshot(day: str | None = None) -> dict:
    """Whether the athlete is recovered enough to train hard today.

    Combines training readiness (score, level, feedback), overnight HRV
    against the personal balanced baseline, body battery, resting heart
    rate, stress and steps into one snapshot.

    Args:
        day: Date as YYYY-MM-DD. Defaults to today.
    """
    c = get_client()
    d = _day(day)
    return {
        "day": d,
        "readiness": _section(utils.summarize_readiness, c.get_training_readiness, d),
        "hrv": _section(utils.summarize_hrv, c.get_hrv_data, d),
        "body_battery": _section(utils.summarize_body_battery, c.get_body_battery, d),
        "daily": _section(utils.summarize_daily_stats, c.get_stats, d),
    }


@mcp.tool()
@_handle_auth
def get_sleep_summary(day: str | None = None) -> dict:
    """Sleep score, total sleep, deep/light/REM/awake split and overnight HRV.

    Args:
        day: Date as YYYY-MM-DD. Defaults to today (i.e. last night's sleep).
    """
    c = get_client()
    d = _day(day)
    return {
        "day": d,
        "sleep": _section(utils.summarize_sleep, c.get_sleep_data, d),
    }


@mcp.tool()
@_handle_auth
def get_recent_activities(limit: int = 10, activity_type: str | None = None) -> dict:
    """Recent workouts with distance, duration, pace or speed, HR and training effect.

    Runs and walks report avg_pace (min/km); rides report avg_speed_kmh.
    Each result includes an `id` you can pass to get_activity_breakdown.

    Args:
        limit: How many workouts to return, 1-20. Defaults to 10.
        activity_type: Optional filter, e.g. "running", "cycling", "swimming".
    """
    c = get_client()
    limit = max(1, min(limit, 20))
    raw = c.get_activities(0, limit, activity_type) if activity_type else c.get_activities(0, limit)
    return {
        "count": limit,
        "activity_type": activity_type,
        "activities": utils.summarize_activities(raw),
    }


@mcp.tool()
@_handle_auth
def get_activity_breakdown(activity_id: int) -> dict:
    """Lap splits and heart-rate zone distribution for one workout.

    Returns per-lap distance, duration, pace and HR (capped at 60 laps),
    plus time and percentage spent in each HR zone.

    Args:
        activity_id: The `id` from get_recent_activities.
    """
    c = get_client()
    return {
        "activity_id": activity_id,
        "splits": _section(utils.summarize_splits, c.get_activity_splits, activity_id),
        "hr_zones": _section(
            utils.summarize_hr_zones, c.get_activity_hr_in_timezones, activity_id
        ),
    }


@mcp.tool()
@_handle_auth
def get_weekly_training_summary(weeks: int = 4) -> dict:
    """Week-by-week training load, newest first, with week-over-week change.

    Monday-start weeks. Each week reports sessions, distance, duration,
    elevation, average HR, the sport mix, and percentage distance change
    versus the previous week — the number that flags load spikes.
    Weeks with no training appear with sessions: 0.

    Args:
        weeks: How many weeks back to cover, 1-12. Defaults to 4
            (three full weeks plus the current partial one).
    """
    c = get_client()
    weeks = max(1, min(weeks, 12))

    today = date.today()
    first_week = utils.monday_of(today) - timedelta(weeks=weeks - 1)

    raw = c.get_activities_by_date(first_week.isoformat(), today.isoformat())
    return {
        "weeks": weeks,
        "from": first_week.isoformat(),
        "to": today.isoformat(),
        "summary": utils.group_by_week(raw, first_week, weeks),
    }


@mcp.tool()
@_handle_auth
def get_fitness_and_race_predictions() -> dict:
    """Current VO2 max, Garmin training status, and predicted race times.

    Predictions cover 5K, 10K, half marathon and marathon.
    """
    c = get_client()
    today = date.today().isoformat()
    return {
        "fitness": _section(utils.summarize_max_metrics, c.get_max_metrics, today),
        "training_status": _section(
            utils.summarize_training_status, c.get_training_status, today
        ),
        "race_predictions": _section(
            utils.summarize_race_predictions, c.get_race_predictions
        ),
    }


def main() -> None:
    """Entry point: run the server on the stdio transport."""
    mcp.run()


if __name__ == "__main__":
    main()
