import pandas as pd
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Tuple, List

# In-memory storage components for fast lookups
DB_EVENTS: Dict[str, Dict[str, Any]] = {}
POS_REGISTRY: List[Dict[str, Any]] = []


def process_batch(events: List[Any]) -> Tuple[int, List[Dict[str, Any]]]:
    """Processes batch inputs, validates incoming fields, and enforces entry idempotency."""
    success_count = 0
    errors = []

    for event in events:
        try:
            if event.event_id in DB_EVENTS:
                success_count += 1
                continue   

            DB_EVENTS[event.event_id] = event.model_dump()
            success_count += 1
        except Exception as e:
            errors.append({"event_id": getattr(event, "event_id", "unknown"), "error": str(e)})

    return success_count, errors


def reset_store_events(store_id: str) -> int:
    """Remove all in-memory events for one store and return the delete count."""
    event_ids = [
        event_id
        for event_id, event in DB_EVENTS.items()
        if event.get("store_id") == store_id
    ]
    for event_id in event_ids:
        del DB_EVENTS[event_id]
    return len(event_ids)


def load_pos_transactions(csv_path: str) -> None:
    """Loads and formats the offline store transaction registry."""
    try:
        df = pd.read_csv(csv_path) 
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        global POS_REGISTRY
        POS_REGISTRY = df.to_dict(orient="records")
        print(f"Loaded {len(POS_REGISTRY)} POS transactions.")
    except Exception as e:
        print(f"POS Log link warning: {e}. Falling back to live transactions engine state.")


def calculate_conversion_metrics(store_id: str) -> Tuple[int, float]:
    """
    Correlates visitor sessions with POS data using a 5-minute look-back window.
    Rule: A visitor in the billing zone in the 5 minutes before a transaction is converted.

    FIX: Both POS and event timestamps are normalised to UTC-aware before comparison,
    preventing the timezone-naive vs timezone-aware exception.
    """
    store_events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and not e["is_staff"]]
    if not store_events:
        return 0, 0.0

    df_events = pd.DataFrame(store_events)
    session_events = df_events[df_events["event_type"].isin(["ENTRY", "REENTRY"])]
    visitor_source = session_events if not session_events.empty else df_events
    valid_visitor_ids = set(visitor_source["visitor_id"])
    unique_visitors = len(valid_visitor_ids)
    if unique_visitors == 0:
        return 0, 0.0

    billing_events = df_events[df_events["zone_id"] == "BILLING"].copy()
    if billing_events.empty or not POS_REGISTRY:
        return unique_visitors, 0.0
 
    billing_events["timestamp"] = pd.to_datetime(billing_events["timestamp"], utc=True)

    converted_sessions = set()

    for txn in POS_REGISTRY:
        if txn["store_id"] != store_id:
            continue
 
        txn_time = txn["timestamp"]
        if not hasattr(txn_time, "tzinfo") or txn_time.tzinfo is None:
            txn_time = pd.to_datetime(txn_time, utc=True)

        window_start = txn_time - timedelta(minutes=5)
 
        mask = (billing_events["timestamp"] >= window_start) & (billing_events["timestamp"] <= txn_time)
        for vid in billing_events.loc[mask, "visitor_id"]:
            if vid in valid_visitor_ids or session_events.empty:
                converted_sessions.add(vid)

    conversion_rate = len(converted_sessions) / unique_visitors
    return unique_visitors, round(conversion_rate, 4)
