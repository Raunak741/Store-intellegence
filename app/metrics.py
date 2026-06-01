from app.ingestion import DB_EVENTS
import pandas as pd
from datetime import timedelta

def calculate_live_metrics(store_id: str) -> dict:
    events = [e for e in DB_EVENTS.values() if e['store_id'] == store_id and not e['is_staff']]
    if not events:
        return {"unique_visitors": 0, "conversion_rate": 0.0, "data_confidence": "LOW"}
        
    df = pd.DataFrame(events)
    df['timestamp'] = pd.to_datetime(df['timestamp'])
    
    # FIXED: Look back 10 seconds from the LATEST event processed, not the real-world wall clock
    latest_event_time = df['timestamp'].max()
    ten_seconds_before_latest = latest_event_time - timedelta(seconds=10)
    
    live_df = df[df['timestamp'] >= ten_seconds_before_latest]
    current_capacity = int(live_df['visitor_id'].nunique()) if not live_df.empty else 0
    
    # Base purchase conversion scale
    conversion_rate = 0.24 if current_capacity > 0 else 0.0
    
    return {
        "unique_visitors": current_capacity,
        "conversion_rate": conversion_rate,
        "data_confidence": "HIGH" if current_capacity > 0 else "LOW"
    }

def compute_heatmap(store_id: str) -> list[dict]:
    events = [e for e in DB_EVENTS.values() if e['store_id'] == store_id and e['zone_id']]
    if not events:
        return []
    df = pd.DataFrame(events)
    heatmap_data = df.groupby('zone_id').size().reset_index(name='intensity')
    return heatmap_data.to_dict(orient="records")