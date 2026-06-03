import pytest
from datetime import datetime, timedelta, timezone
from app.ingestion import DB_EVENTS, process_batch
from app.anomalies import detect_active_anomalies
from app.models import StoreEvent


@pytest.fixture(autouse=True)
def clear_state():
    DB_EVENTS.clear()


def test_detect_active_anomalies_logging():
    timestamp = datetime.now(timezone.utc)
    events = [
        StoreEvent(
            event_id=f"uuid-billing-{idx}",
            store_id="STORE_BLR_002",
            camera_id="CAM_BILLING_05",
            visitor_id=f"VIS_raunak_{idx}",
            event_type="BILLING_QUEUE_JOIN",
            timestamp=timestamp + timedelta(seconds=idx),
            zone_id="BILLING",
            confidence=0.95,
            metadata={"session_seq": 1},
        )
        for idx in range(3)
    ]
    process_batch(events)

    anomalies = detect_active_anomalies("STORE_BLR_002")
    assert len(anomalies) == 1
    assert anomalies[0]["anomaly_type"] == "BILLING_QUEUE_SPIKE"
    assert anomalies[0]["severity"] == "WARN"
    assert "suggested_action" in anomalies[0]
