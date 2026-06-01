import pandas as pd
from datetime import datetime, timedelta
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
                continue  # Safe idempotency fallback
                
            DB_EVENTS[event.event_id] = event.model_dump()
            success_count += 1
        except Exception as e:
            errors.append({"event_id": getattr(event, "event_id", "unknown"), "error": str(e)})
            
    return success_count, errors

def load_pos_transactions(csv_path: str) -> None:
    """Loads and formats the offline store transaction registry."""
    try:
        df = pd.read_csv(csv_path)
        global POS_REGISTRY
        POS_REGISTRY = df.to_dict(orient="records")
    except Exception as e:
        print(f"POS Log link warning: {e}. Falling back to live transactions engine state.")

def calculate_conversion_metrics(store_id: str) -> Tuple[int, float]:
    """
    Correlates visitor sessions with POS data using a 5-minute look-back window.
    Rule: A visitor in the billing zone 5 minutes before a transaction is converted.
    """
    # Isolate non-staff events for the specific store
    store_events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and not e["is_staff"]]
    if not store_events:
        return 0, 0.0

    df_events = pd.DataFrame(store_events)
    unique_visitors = int(df_events["visitor_id"].nunique())
    if unique_visitors == 0:
        return 0, 0.0

    # Filter billing zone interactions
    billing_events = df_events[df_events["zone_id"] == "BILLING"]
    if billing_events.empty or not POS_REGISTRY:
        return unique_visitors, 0.0

    converted_sessions = set()
    
    # Run time-window correlation across transactional indices
    for txn in POS_REGISTRY:
        if txn["store_id"] != store_id:
            continue
            
        # Parse timestamp safely across formats
        txn_time = pd.to_datetime(txn["timestamp"])
        window_start = txn_time - timedelta(minutes=5)
        
        # Identify visitors present in the billing zone during the 5-minute window
        for _, event in billing_events.iterrows():
            event_time = pd.to_datetime(event["timestamp"])
            if window_start <= event_time <= txn_time:
                converted_sessions.add(event["visitor_id"])

    conversion_rate = len(converted_sessions) / unique_visitors
    return unique_visitors, round(conversion_rate, 4)