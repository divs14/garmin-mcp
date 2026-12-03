"""
Measure the payload reduction the summarisation layer achieves.

Fetches each endpoint, persists the raw capture to benchmarks/raw/, runs it
through its summariser, and reports bytes and tokens before and after.

Two notes on honesty:

1. Raw captures are persisted so anyone can re-run or hand-inspect them.
   A reduction claim nobody can reproduce is just a nice-sounding number.

2. Token counts use tiktoken's cl100k_base because Anthropic does not
   publish Claude's tokenizer. Byte figures are exact; token figures are
   an approximation, and that distinction is stated rather than blurred.

Usage:
    uv run python benchmarks/measure.py
    uv run python benchmarks/measure.py --activity-id 1234567890
    uv run python benchmarks/measure.py --day 2026-11-30
"""

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from garmin_mcp import utils  # noqa: E402
from garmin_mcp.client import NotLoggedInError, get_client  # noqa: E402

RAW_DIR = Path(__file__).resolve().parent / "raw"

try:
    import tiktoken

    _ENC = tiktoken.get_encoding("cl100k_base")
except Exception:  # tiktoken missing or encoding unavailable
    _ENC = None


def count_tokens(text: str) -> int:
    """Approximate token count, or 0 when tiktoken is unavailable."""
    if _ENC is None:
        return 0
    return len(_ENC.encode(text))


def measure(name: str, summarize, fn, *args) -> dict | None:
    """Fetch one endpoint, persist the raw capture, and measure the reduction."""
    try:
        raw = fn(*args)
    except NotLoggedInError:
        raise
    except Exception as exc:
        print(f"  {name:26} SKIPPED ({type(exc).__name__}: {exc})", file=sys.stderr)
        return None

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    (RAW_DIR / f"{name}.json").write_text(
        json.dumps(raw, indent=2, default=str), encoding="utf-8"
    )

    cut = summarize(raw)

    raw_text = json.dumps(raw, separators=(",", ":"), default=str)
    cut_text = json.dumps(cut, separators=(",", ":"), default=str)

    raw_b, cut_b = len(raw_text.encode()), len(cut_text.encode())
    raw_tok, cut_tok = count_tokens(raw_text), count_tokens(cut_text)

    return {
        "endpoint": name,
        "raw_b": raw_b,
        "cut_b": cut_b,
        "b_pct": (100.0 * (raw_b - cut_b) / raw_b) if raw_b else 0.0,
        "raw_tok": raw_tok,
        "cut_tok": cut_tok,
        "tok_pct": (100.0 * (raw_tok - cut_tok) / raw_tok) if raw_tok else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--day",
        default=(date.today() - timedelta(days=1)).isoformat(),
        help="Date as YYYY-MM-DD. Defaults to yesterday, because today's "
             "metrics may not have synced yet.",
    )
    parser.add_argument(
        "--activity-id",
        type=int,
        help="Also measure the splits and HR-zone endpoints for this activity.",
    )
    args = parser.parse_args()

    if _ENC is None:
        print(
            "Note: tiktoken not installed — token columns will read 0. "
            "Install with `uv add tiktoken` for token estimates.\n",
            file=sys.stderr,
        )

    try:
        c = get_client()
    except NotLoggedInError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    d = args.day
    cases = [
        ("training_readiness", utils.summarize_readiness, c.get_training_readiness, d),
        ("hrv", utils.summarize_hrv, c.get_hrv_data, d),
        ("body_battery", utils.summarize_body_battery, c.get_body_battery, d),
        ("daily_stats", utils.summarize_daily_stats, c.get_stats, d),
        ("sleep", utils.summarize_sleep, c.get_sleep_data, d),
        ("activities", utils.summarize_activities, c.get_activities, 0, 10),
        ("max_metrics", utils.summarize_max_metrics, c.get_max_metrics, d),
        ("training_status", utils.summarize_training_status, c.get_training_status, d),
        ("race_predictions", utils.summarize_race_predictions, c.get_race_predictions),
    ]

    if args.activity_id:
        cases += [
            ("activity_splits", utils.summarize_splits,
             c.get_activity_splits, args.activity_id),
            ("activity_hr_zones", utils.summarize_hr_zones,
             c.get_activity_hr_in_timezones, args.activity_id),
        ]

    rows = []
    for name, summarize, fn, *fn_args in cases:
        row = measure(name, summarize, fn, *fn_args)
        if row:
            rows.append(row)

    if not rows:
        print("No endpoints returned data.", file=sys.stderr)
        sys.exit(1)

    header = (
        f"{'endpoint':26}{'raw B':>9}{'cut B':>9}{'B -%':>8}"
        f"{'raw tok':>10}{'cut tok':>9}{'tok -%':>9}"
    )
    print(f"\nday: {d}\n")
    print(header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r['endpoint']:26}{r['raw_b']:>9}{r['cut_b']:>9}{r['b_pct']:>7.1f}%"
            f"{r['raw_tok']:>10}{r['cut_tok']:>9}{r['tok_pct']:>8.1f}%"
        )

    tot_raw_b = sum(r["raw_b"] for r in rows)
    tot_cut_b = sum(r["cut_b"] for r in rows)
    tot_raw_t = sum(r["raw_tok"] for r in rows)
    tot_cut_t = sum(r["cut_tok"] for r in rows)

    print("-" * len(header))
    print(
        f"{'TOTAL':26}{tot_raw_b:>9}{tot_cut_b:>9}"
        f"{100.0 * (tot_raw_b - tot_cut_b) / tot_raw_b:>7.1f}%"
        f"{tot_raw_t:>10}{tot_cut_t:>9}"
        f"{(100.0 * (tot_raw_t - tot_cut_t) / tot_raw_t) if tot_raw_t else 0.0:>8.1f}%"
    )
    print(
        f"\nRaw captures written to {RAW_DIR}"
        "\nByte figures are exact. Token figures are approximate: they use "
        "tiktoken's\ncl100k_base as a proxy, because Claude's tokenizer is "
        "not published."
    )


if __name__ == "__main__":
    main()
