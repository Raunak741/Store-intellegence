import pandas as pd
import os
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Tuple, List

# Dynamically find the project root directory
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSONL_PATH = os.path.join(BASE_DIR, "data", "sample_events.jsonl")

def load_events():
    if not os.path.exists(JSONL_PATH):
        print(f"Error: Could not find file at {JSONL_PATH}")
        return

    with open(JSONL_PATH, "r") as file:
        for line_number, line in enumerate(file, 1):
            clean_line = line.strip()
            if not clean_line:
                continue
            
            try:
                event = json.loads(clean_line)
                
                # Evaluation Check: Staff Exclusion Logic
                if event.get("is_staff"):
                    continue
                    
                print(f"Processing valid user event: {event['event_id']}")
                
            except json.JSONDecodeError:
                print(f"Malformed JSON on line {line_number}")

if __name__ == "__main__":
    load_events()

# In-memory storage components for fast lookups
DB_EVENTS: Dict[str, Dict[str, Any]] = {}
POS_REGISTRY: List[Dict[str, Any]] = []

def process_batch(events: List[Any]) -> Tuple[int, List[Dict[str, Any]]]:
    """Processes batch inputs, validates incoming fields, writes to JSONL log, and enforces entry idempotency."""
    success_count = 0
    errors = []

    # NEW: Ensure the data directory exists before trying to write
    os.makedirs(os.path.dirname(JSONL_PATH), exist_ok=True)

    # NEW: Open the file in append mode ('a') with buffering=1 for instant live-writing
    with open(JSONL_PATH, "a", buffering=1) as log_file:
        for event in events:
            try:
                if event.event_id in DB_EVENTS:
                    success_count += 1
                    continue   

                # Generate a clean dictionary from the Pydantic model
                event_dict = event.model_dump()
                
                # NEW: Convert the event to a JSON string (safely handling datetimes)
                if hasattr(event, "model_dump_json"):
                    json_str = event.model_dump_json()
                else:
                    json_str = json.dumps(event_dict, default=str)
                
                # NEW: Write the new event as a single line to the JSONL file
                log_file.write(json_str + "\n")

                # Store in-memory for analytics and dashboards
                DB_EVENTS[event.event_id] = event_dict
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
        # Resolve full path to avoid Docker relative pathing issues
        full_path = os.path.join(BASE_DIR, csv_path)
        df = pd.read_csv(full_path) 
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        global POS_REGISTRY
        POS_REGISTRY = df.to_dict(orient="records")
        print(f"Loaded {len(POS_REGISTRY)} POS transactions.")
    except Exception as e:
        print(f"POS Log link warning: {e}. Falling back to live transactions engine state.")


def calculate_conversion_metrics(store_id: str) -> Tuple[int, float]:
    """
    Correlates visitor sessions with POS data using a 5-minute look-back window.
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