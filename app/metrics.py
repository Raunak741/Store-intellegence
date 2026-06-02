from app.ingestion import DB_EVENTS, calculate_conversion_metrics
import pandas as pd
from datetime import timedelta


def calculate_live_metrics(store_id: str) -> dict:
    events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and not e["is_staff"]]
    if not events:
        return {
            "unique_visitors": 0,
            "conversion_rate": 0.0,
            "data_confidence": "LOW",
            "avg_dwell_per_zone": {},
            "queue_depth": 0,
            "abandonment_rate": 0.0,
        }

    df = pd.DataFrame(events)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    unique_visitors = int(df["visitor_id"].nunique())

    # POS-correlated conversion
    total_unique_from_pos, conversion_rate = calculate_conversion_metrics(store_id)
    # Use POS-derived unique count when available, else fall back to event count
    base_visitors = total_unique_from_pos if total_unique_from_pos > 0 else unique_visitors
    purchases = int(round(base_visitors * conversion_rate))

    # Avg dwell per zone — only from events with positive dwell_ms
    dwell_df = df[df["dwell_ms"] > 0]
    avg_dwell = (
        dwell_df.groupby("zone_id")["dwell_ms"].mean().round(0).astype(int).to_dict()
        if not dwell_df.empty
        else {}
    )

    # Active queue depth: unique visitors who emitted BILLING_QUEUE_JOIN
    # in the last 5 minutes of the event stream (not wall clock)
    latest_time = df["timestamp"].max()
    live_window = latest_time - timedelta(minutes=5)
    recent_events = df[df["timestamp"] >= live_window]
    queue_depth = int(
        recent_events[recent_events["event_type"] == "BILLING_QUEUE_JOIN"]["visitor_id"].nunique()
    )

    # Abandonment rate: visitors who joined billing queue but did NOT convert
    # FIX: use purchased count derived from POS, not unique_visitors * rate
    # to avoid negative values when purchases > queue_joins
    queue_joins = int(df[df["event_type"] == "BILLING_QUEUE_JOIN"]["visitor_id"].nunique())
    if queue_joins > 0:
        abandoned = max(0, queue_joins - purchases)
        abandonment_rate = round(abandoned / queue_joins, 4)
    else:
        abandonment_rate = 0.0

    return {
        "unique_visitors": unique_visitors,
        "conversion_rate": conversion_rate,
        "data_confidence": "LOW" if unique_visitors < 20 else "HIGH",
        "avg_dwell_per_zone": avg_dwell,
        "queue_depth": queue_depth,
        "abandonment_rate": abandonment_rate,
    }


def compute_heatmap(store_id: str) -> list[dict]:
    events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and e.get("zone_id")]
    if not events:
        return []

    df = pd.DataFrame(events)

    # Aggregate: visit count + avg dwell per zone
    visit_counts = df.groupby("zone_id").size().reset_index(name="visit_count")
    dwell_df = df[df["dwell_ms"] > 0]
    if not dwell_df.empty:
        avg_dwell = dwell_df.groupby("zone_id")["dwell_ms"].mean().reset_index(name="avg_dwell_ms")
        heatmap_data = visit_counts.merge(avg_dwell, on="zone_id", how="left")
    else:
        heatmap_data = visit_counts.copy()
        heatmap_data["avg_dwell_ms"] = 0

    heatmap_data["avg_dwell_ms"] = heatmap_data["avg_dwell_ms"].fillna(0).round(0).astype(int)

    # Normalise visit intensity to 0–100
    max_visits = heatmap_data["visit_count"].max()
    if max_visits > 0:
        heatmap_data["intensity"] = (
            heatmap_data["visit_count"] / max_visits * 100
        ).round(1)
    else:
        heatmap_data["intensity"] = 0.0

    # Include data_confidence flag per zone
    heatmap_data["data_confidence"] = heatmap_data["visit_count"].apply(
        lambda c: "HIGH" if c >= 20 else "LOW"
    )

    return heatmap_data.to_dict(orient="records")