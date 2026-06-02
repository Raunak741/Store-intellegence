from datetime import datetime, timezone, timedelta
from app.ingestion import DB_EVENTS
import pandas as pd


def check_status() -> dict:
    status_dict = {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "services": {
            "database": "connected",
            "stream_ingest": "active",
        },
        "store_feeds": {},
    }

    if not DB_EVENTS:
        return status_dict

    df = pd.DataFrame(DB_EVENTS.values())
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    # FIX: compare each store's latest event against WALL CLOCK, not against
    # other stores. If all stores are stale, the old code reported them all
    # as ACTIVE (lag = 0). Now we correctly flag them all as STALE.
    now_utc = datetime.now(timezone.utc)

    for store_id in df["store_id"].unique():
        store_df = df[df["store_id"] == store_id]
        latest_store_time = store_df["timestamp"].max()

        lag = now_utc - latest_store_time
        feed_status = "STALE_FEED" if lag > timedelta(minutes=10) else "ACTIVE"

        status_dict["store_feeds"][store_id] = {
            "last_event_timestamp": latest_store_time.isoformat(),
            "feed_status": feed_status,
            "lag_seconds": int(lag.total_seconds()),
        }

        if feed_status == "STALE_FEED":
            status_dict["status"] = "degraded"

    return status_dict