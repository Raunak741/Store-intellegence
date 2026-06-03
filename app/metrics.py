from app.ingestion import DB_EVENTS, calculate_conversion_metrics
import pandas as pd
from datetime import timedelta


LIVE_WINDOW = timedelta(minutes=5)


def _session_seq(metadata) -> int:
    if isinstance(metadata, dict):
        try:
            return int(metadata.get("session_seq", 0))
        except (TypeError, ValueError):
            return 0
    return 0


def _latest_events_per_visitor(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    ordered = df.copy()
    if "metadata" in ordered:
        ordered["_session_seq"] = ordered["metadata"].apply(_session_seq)
    else:
        ordered["_session_seq"] = 0

    return (
        ordered.sort_values(["timestamp", "visitor_id", "_session_seq"])
        .groupby("visitor_id", as_index=False)
        .tail(1)
    )


def _store_visitor_ids(df: pd.DataFrame) -> set:
    session_events = df[df["event_type"].isin(["ENTRY", "REENTRY"])]
    if session_events.empty:
        return set(df["visitor_id"])
    return set(session_events["visitor_id"])


def calculate_live_metrics(store_id: str) -> dict:
    events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and not e["is_staff"]]
    if not events:
        return {
            "unique_visitors": 0,
            "current_occupancy": 0,
            "conversion_rate": 0.0,
            "data_confidence": "LOW",
            "avg_dwell_per_zone": {},
            "queue_depth": 0,
            "abandonment_rate": 0.0,
        }

    df = pd.DataFrame(events)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    store_visitor_ids = _store_visitor_ids(df)
    unique_visitors = len(store_visitor_ids)

    latest_time = df["timestamp"].max()
    live_cutoff = latest_time - LIVE_WINDOW
    latest_by_visitor = _latest_events_per_visitor(df)
    active_visitors = latest_by_visitor[
        (latest_by_visitor["timestamp"] >= live_cutoff)
        & (latest_by_visitor["event_type"] != "EXIT")
    ]
    current_occupancy = int(active_visitors["visitor_id"].nunique())
 
    total_unique_from_pos, conversion_rate = calculate_conversion_metrics(store_id)
    
    base_visitors = total_unique_from_pos if total_unique_from_pos > 0 else unique_visitors
    purchases = int(round(base_visitors * conversion_rate))
 
    dwell_df = df[df["dwell_ms"] > 0]
    avg_dwell = (
        dwell_df.groupby("zone_id")["dwell_ms"].mean().round(0).astype(int).to_dict()
        if not dwell_df.empty
        else {}
    ) 
    
    queue_depth = int(
        active_visitors[active_visitors["zone_id"] == "BILLING"]["visitor_id"].nunique()
    )
 
    queue_joins = int(df[df["event_type"] == "BILLING_QUEUE_JOIN"]["visitor_id"].nunique())
    if queue_joins > 0:
        abandoned = max(0, queue_joins - purchases)
        abandonment_rate = round(abandoned / queue_joins, 4)
    else:
        abandonment_rate = 0.0

    return {
        "unique_visitors": unique_visitors,
        "current_occupancy": current_occupancy,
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
 
    visit_counts = df.groupby("zone_id").size().reset_index(name="visit_count")
    dwell_df = df[df["dwell_ms"] > 0]
    if not dwell_df.empty:
        avg_dwell = dwell_df.groupby("zone_id")["dwell_ms"].mean().reset_index(name="avg_dwell_ms")
        heatmap_data = visit_counts.merge(avg_dwell, on="zone_id", how="left")
    else:
        heatmap_data = visit_counts.copy()
        heatmap_data["avg_dwell_ms"] = 0

    heatmap_data["avg_dwell_ms"] = heatmap_data["avg_dwell_ms"].fillna(0).round(0).astype(int)
 
    max_visits = heatmap_data["visit_count"].max()
    if max_visits > 0:
        heatmap_data["intensity"] = (
            heatmap_data["visit_count"] / max_visits * 100
        ).round(1)
    else:
        heatmap_data["intensity"] = 0.0
 
    heatmap_data["data_confidence"] = heatmap_data["visit_count"].apply(
        lambda c: "HIGH" if c >= 20 else "LOW"
    )

    return heatmap_data.to_dict(orient="records")
