from app.ingestion import DB_EVENTS, calculate_conversion_metrics
import pandas as pd
from datetime import timedelta, datetime, timezone


def detect_active_anomalies(store_id: str) -> list[dict]:
    anomalies = []
    events = [e for e in DB_EVENTS.values() if e["store_id"] == store_id and not e["is_staff"]]

    if not events:
        return anomalies

    df = pd.DataFrame(events)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    latest_event_time = df["timestamp"].max()
 
    sorted_times = df["timestamp"].drop_duplicates().sort_values()
    if len(sorted_times) >= 2:
        # Check the gap between the last two unique event timestamps
        last_gap = sorted_times.iloc[-1] - sorted_times.iloc[-2]
        if last_gap > timedelta(minutes=30):
            anomalies.append(
                {
                    "anomaly_type": "DEAD_ZONE",
                    "severity": "CRITICAL",
                    "timestamp": latest_event_time.isoformat(),
                    "suggested_action": (
                        f"No events detected for {int(last_gap.total_seconds() / 60)} minutes. "
                        "Verify camera feeds and edge processing unit status."
                    ),
                }
            )
    elif len(sorted_times) == 1:
         
        pass   
 
    billing_events = df[df["zone_id"] == "BILLING"]
    if not billing_events.empty:
        latest_billing_time = billing_events["timestamp"].max()
        recent_window = latest_billing_time - timedelta(minutes=5)
        live_queue = billing_events[billing_events["timestamp"] >= recent_window]
        current_queue_depth = int(live_queue["visitor_id"].nunique())

        if current_queue_depth >= 3:
            anomalies.append(
                {
                    "anomaly_type": "BILLING_QUEUE_SPIKE",
                    "severity": "WARN",
                    "timestamp": latest_billing_time.isoformat(),
                    "suggested_action": (
                        f"Queue depth hit {current_queue_depth}. "
                        "Deploy store backup staff to Billing Counters immediately."
                    ),
                }
            ) 
    unique_visitors, conversion_rate = calculate_conversion_metrics(store_id)
    if unique_visitors >= 10 and conversion_rate < 0.05:
        anomalies.append(
            {
                "anomaly_type": "CONVERSION_DROP",
                "severity": "WARN",
                "timestamp": latest_event_time.isoformat(),
                "suggested_action": (
                    f"Conversion rate is {round(conversion_rate * 100, 1)}% "
                    f"across {unique_visitors} visitors — well below the 5% threshold. "
                    "Check staff coverage and promotion visibility at billing."
                ),
            }
        )

    return anomalies