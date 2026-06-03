
import pytest
from app.ingestion import DB_EVENTS, process_batch
from app.metrics import calculate_live_metrics
from app.models import StoreEvent
from datetime import datetime, timedelta, timezone

@pytest.fixture(autouse=True)
def clear_state(): 
    DB_EVENTS.clear()

def test_calculate_live_metrics_empty_store(): 
    result = calculate_live_metrics("STORE_BLR_002")
    assert result["unique_visitors"] == 0
    assert result["current_occupancy"] == 0
    assert result["conversion_rate"] == 0.0
    assert result["data_confidence"] == "LOW"

def test_calculate_live_metrics_with_traffic(): 
    mock_event = StoreEvent(
        event_id="uuid-unique-111",
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_raunak_01",
        event_type="ENTRY",
        timestamp=datetime.now(timezone.utc),
        confidence=0.95,
        metadata={"session_seq": 1}
    )
    
    process_batch([mock_event])
    result = calculate_live_metrics("STORE_BLR_002")
    
    assert result["unique_visitors"] == 1
    assert result["current_occupancy"] == 1
    assert result["data_confidence"] == "LOW"  


def test_current_occupancy_excludes_exited_visitors():
    timestamp = datetime.now(timezone.utc)
    entry = StoreEvent(
        event_id="uuid-entry-111",
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_raunak_01",
        event_type="ENTRY",
        timestamp=timestamp,
        confidence=0.95,
        metadata={"session_seq": 1},
    )
    exit_event = StoreEvent(
        event_id="uuid-exit-111",
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_raunak_01",
        event_type="EXIT",
        timestamp=timestamp + timedelta(seconds=15),
        confidence=1.0,
        metadata={"session_seq": 2},
    )

    process_batch([entry, exit_event])
    result = calculate_live_metrics("STORE_BLR_002")

    assert result["unique_visitors"] == 1
    assert result["current_occupancy"] == 0


def test_unique_visitors_prefers_entry_sessions_over_floor_fragments():
    timestamp = datetime.now(timezone.utc)
    entry = StoreEvent(
        event_id="uuid-entry-222",
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_entry_01",
        event_type="ENTRY",
        timestamp=timestamp,
        confidence=0.95,
        metadata={"session_seq": 1},
    )
    floor_fragment = StoreEvent(
        event_id="uuid-floor-fragment-222",
        store_id="STORE_BLR_002",
        camera_id="CAM_FLOOR_01",
        visitor_id="VIS_floor_fragment_01",
        event_type="ZONE_ENTER",
        timestamp=timestamp + timedelta(seconds=1),
        zone_id="ZONE_CENTER",
        confidence=0.9,
        metadata={"session_seq": 1},
    )

    process_batch([entry, floor_fragment])
    result = calculate_live_metrics("STORE_BLR_002")

    assert result["unique_visitors"] == 1
