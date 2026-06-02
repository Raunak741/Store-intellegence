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

    # ── 1. DEAD ZONE Anomaly ──────────────────────────────────────────────────
    # FIX: The pipeline replays video with historical timestamps (e.g. April 2026).
    # Comparing datetime.now() against those timestamps would ALWAYS fire DEAD_ZONE.
    # Instead: check whether the gap between the LATEST and SECOND-LATEST distinct
    # event timestamps exceeds 30 minutes. This detects a genuine dead period in
    # the stream regardless of wall-clock offset.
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
        # Only one event ever — treat the whole session as a potential dead zone
        pass  # Not enough data to conclude dead zone

    # ── 2. BILLING QUEUE SPIKE Anomaly ───────────────────────────────────────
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

    # ── 3. CONVERSION DROP Anomaly ────────────────────────────────────────────
    # Without 7-day historical data in the in-memory store, we approximate using
    # a rule-of-thumb: if conversion_rate < 0.05 (5%) and there are enough visitors
    # to be statistically meaningful, flag it.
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