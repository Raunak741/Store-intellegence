from app.ingestion import DB_EVENTS
import pandas as pd
from datetime import timedelta

def detect_active_anomalies(store_id: str) -> list[dict]:
    anomalies = []
    
    billing_events = [e for e in DB_EVENTS.values() if e['store_id'] == store_id and e['zone_id'] == 'BILLING' and not e['is_staff']]
    if not billing_events:
        return anomalies
        
    df = pd.DataFrame(billing_events)
    df['timestamp'] = pd.to_datetime(df['timestamp'])
    
    # FIXED: Align the queue window with the latest data coordinates processed
    latest_event_time = df['timestamp'].max()
    ten_seconds_before_latest = latest_event_time - timedelta(seconds=10)
    
    live_queue = df[df['timestamp'] >= ten_seconds_before_latest]
    current_queue_depth = live_queue['visitor_id'].nunique() if not live_queue.empty else 0
    
    if current_queue_depth > 3:
        anomalies.append({
            "anomaly_type": "BILLING_QUEUE_SPIKE",
            "severity": "WARN",
            "timestamp": latest_event_time.isoformat(),
            "suggested_action": f"Queue depth hit {current_queue_depth}. Deploy store backup staff to Billing Counters immediately."
        })
        
    return anomalies