"""Archive the next prospective forecast without modifying the frozen pilot or sending email.

This orchestration file is intentionally outside the frozen runtime source hash.
"""
from datetime import date, timedelta
import os
import re

from weekly_pilot import (
    CYPRUS, UTC, GitHubArchive, Withheld, boundary, date as pilot_date,
    fetch_daily, finalized_through, freeze_forecast, load_pilot, utcnow,
)


def main():
    now = utcnow()
    local = now.astimezone(CYPRUS)
    # Early Sunday run provides several hours of slack for GitHub schedule delays.
    if local.weekday() != 6 or not 16 <= local.hour <= 23:
        print("Skipped: outside Cyprus Sunday 16:00-23:59")
        return
    pilot_id = os.environ.get("PILOT_ID", "")
    if not re.fullmatch(r"[a-z0-9-]{1,60}", pilot_id):
        raise Withheld("PILOT_ID not configured")
    store = GitHubArchive(
        os.environ.get("FORECAST_ARCHIVE_REPO"),
        os.environ.get("FORECAST_ARCHIVE_TOKEN"),
    )
    spec, spec_hash, model = load_pilot(store, pilot_id)
    target = local.date() + timedelta(days=1)
    if target > date.fromisoformat(spec["start"]) + timedelta(days=63):
        print("Pilot and reporting tail finished")
        return
    if boundary(target) <= utcnow():
        raise Withheld("Target week has already started; no backfill")
    history = fetch_daily(date(2022, 5, 16), finalized_through(now))
    record = freeze_forecast(store, spec, spec_hash, model, history, target, utcnow())
    if record["dates"][0] != target.isoformat():
        raise Withheld("Saved forecast target mismatch")
    print("Authenticated, genuine forward forecast archived; no email sent")


if __name__ == "__main__":
    try:
        main()
    except Withheld as exc:
        print(f"WITHHELD: {exc}")
        raise SystemExit(2)
    except Exception:
        print("WITHHELD: operation failed; inspect configuration privately")
        raise SystemExit(2)
