"""Generate an explicitly late, separately archived forecast using the original frozen model.

Never present this as a timely prospective pilot forecast or include it in pilot scoring.
"""
from datetime import date, datetime, timedelta
import base64
import gzip
import json
import os
import pickle
import re

import pandas as pd
import numpy as np
from weekly_pilot import (
    CYPRUS, GitHubArchive, Withheld, MODEL, WEEKS, boundary, digest, encoded,
    fetch_daily, finalized_through, forecast, runtime_identity, utcnow,
)


def load_late_model(store, pilot_id):
    """Verify immutable model provenance, but allow a separately marked runtime drift."""
    saved = store.read(f"{pilot_id}/pilot.json")
    if saved is None:
        raise Withheld("Frozen pilot missing")
    body, persisted = saved
    spec = json.loads(body)
    start = date.fromisoformat(spec["start"])
    created = datetime.fromisoformat(spec["created_at"])
    if (spec["pilot_id"] != pilot_id or spec["weeks"] != WEEKS
            or spec["model_family"] != MODEL or persisted >= boundary(start)
            or created >= boundary(start)):
        raise Withheld("Frozen model provenance invalid")
    compressed = base64.b64decode(spec["model_gzip_base64"], validate=True)
    if digest(compressed) != spec["model_sha256"]:
        raise Withheld("Frozen model integrity check failed")
    # The runtime mismatch must be disclosed; this output is never scored as prospective.
    drift = spec["runtime"] != runtime_identity()
    return spec, digest(body), pickle.loads(gzip.decompress(compressed)), drift


def main():
    now = utcnow()
    local = now.astimezone(CYPRUS)
    target = date(2026, 11, 30)
    if not target <= local.date() <= target + timedelta(days=6):
        raise Withheld("Late forecast only permitted during 2026-11-30 to 2026-12-06 Cyprus dates")
    pilot_id = os.environ.get("PILOT_ID", "")
    if not re.fullmatch(r"[a-z0-9-]{1,60}", pilot_id):
        raise Withheld("PILOT_ID not configured")
    store = GitHubArchive(os.environ.get("FORECAST_ARCHIVE_REPO"),
                          os.environ.get("FORECAST_ARCHIVE_TOKEN"))
    spec, spec_hash, model, runtime_drift = load_late_model(store, pilot_id)
    key = f"{pilot_id}/late-forecasts/{target.isoformat()}.json"
    if store.read(key):
        print("Late forecast already archived; no duplicate")
        return
    history = fetch_daily(date(2022, 5, 16), finalized_through(now))
    if history.index[-1].date() != finalized_through(now):
        raise Withheld("Required finalized history unavailable")
    predicted, baseline = forecast(model, pd.Timestamp(spec["origin"]), history,
                                   target, spec["bias"])
    if not np.isfinite(predicted).all() or (predicted < 0).any():
        raise Withheld("Invalid predictions")
    record = {
        "schema": 1, "status": "late_forecast_not_prospective",
        "excluded_from_pilot_scoring": True,
        "runtime_drift_from_frozen_pilot": runtime_drift,
        "pilot_sha256": spec_hash, "created_at": now.isoformat(),
        "history_end": str(history.index[-1].date()),
        "history_sha256": digest(history.to_csv().encode()),
        "dates": [(target + timedelta(days=i)).isoformat() for i in range(7)],
        "predicted": predicted.tolist(), "baseline": baseline.tolist(),
        "lower": np.maximum(0, predicted - spec["radius"]).tolist(),
        "upper": (predicted + spec["radius"]).tolist(),
    }
    store.create(key, encoded(record))
    print("Late forecast generated with frozen model and archived separately; not emailed")


if __name__ == "__main__":
    try:
        main()
    except Withheld as exc:
        print(f"WITHHELD: {exc}")
        raise SystemExit(2)
    except Exception:
        print("WITHHELD: operation failed; inspect configuration privately")
        raise SystemExit(2)
