from app.ingestion import DB_EVENTS, calculate_conversion_metrics
import pandas as pd


def compute_conversion_funnel(store_id: str) -> dict:
    events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and not e["is_staff"]]
    if not events:
        return {
            "store_id": store_id,
            "funnel": {"entry": 0, "zone_visit": 0, "billing_queue": 0, "purchase": 0},
            "drop_offs": {
                "entry_to_zone": "0.0%",
                "zone_to_queue": "0.0%",
                "queue_to_purchase": "0.0%",
            },
        }

    df = pd.DataFrame(events)

    # Session unit = unique visitor_id (re-entries must not double-count)
    # ENTRY events mark the start of a session
    entries = int(df[df["event_type"] == "ENTRY"]["visitor_id"].nunique())

    # Zone visits: visitors who entered any named zone (ZONE_ENTER or ZONE_DWELL)
    zone_visits = int(
        df[df["event_type"].isin(["ZONE_ENTER", "ZONE_DWELL"])]["visitor_id"].nunique()
    )

    # Billing queue: visitors who joined the billing queue at least once
    queue = int(df[df["event_type"] == "BILLING_QUEUE_JOIN"]["visitor_id"].nunique())

    # Purchases: derived from POS correlation (unique converted visitor sessions)
    unique_visitors, conversion_rate = calculate_conversion_metrics(store_id)

    # FIX: purchases = converted visitors out of total unique visitors.
    # Use unique_visitors from POS correlation (most accurate count).
    # Fallback to entry count when POS data unavailable.
    if unique_visitors > 0:
        purchases = int(round(unique_visitors * conversion_rate))
    elif entries > 0:
        purchases = int(round(entries * conversion_rate))
    else:
        purchases = 0

    # Purchases cannot exceed the billing queue size (you can't buy without queuing)
    purchases = min(purchases, queue) if queue > 0 else purchases

    def drop_off_pct(current: int, previous: int) -> str:
        if previous <= 0:
            return "0.0%"
        pct = round((1 - current / previous) * 100, 1)
        # Clamp to [0, 100] — negative drop-off means more visitors at next stage
        # than previous (can happen with multi-camera dedup lag); cap at 0
        return f"{max(0.0, pct)}%"

    return {
        "store_id": store_id,
        "funnel": {
            "entry": entries,
            "zone_visit": zone_visits,
            "billing_queue": queue,
            "purchase": purchases,
        },
        "drop_offs": {
            "entry_to_zone": drop_off_pct(zone_visits, entries),
            "zone_to_queue": drop_off_pct(queue, zone_visits),
            "queue_to_purchase": drop_off_pct(purchases, queue) if queue > 0 else "0.0%",
        },
    }