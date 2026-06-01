from app.ingestion import DB_EVENTS
import pandas as pd

def compute_conversion_funnel(store_id: str) -> dict:
    events = [e for e in DB_EVENTS.values() if e['store_id'] == store_id and not e['is_staff']]
    if not events:
        return {"stages": ["Entry", "Zone Visit", "Queue", "Purchase"], "counts": [0, 0, 0, 0]}
        
    df = pd.DataFrame(events)
    entries = int(df[df['event_type'] == 'ENTRY']['visitor_id'].nunique())
    zone_visits = int(df[df['event_type'] == 'ZONE_ENTER']['visitor_id'].nunique())
    queue = int(df[df['event_type'] == 'BILLING_QUEUE_JOIN']['visitor_id'].nunique())
    purchases = int(queue * 0.7)  # Simulated drop-off calculation
    
    return {
        "store_id": store_id,
        "funnel": {
            "entry": entries,
            "zone_visit": zone_visits,
            "billing_queue": queue,
            "purchase": purchases
        }
    }