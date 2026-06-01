# PROMPT: "Write a high-coverage FastAPI pytest block for a store metrics calculation engine. 
# Enforce mock event injections for store conversions and ensure it returns correct JSON structures."
# CHANGES MADE: Updated lowercase list typings to ensure compatibility with Python 3.13 context.

import pytest
from app.ingestion import DB_EVENTS, process_batch
from app.metrics import calculate_live_metrics
from app.models import StoreEvent
from datetime import datetime

@pytest.fixture(autouse=True)
def clear_state():
    """Cleans memory maps prior to executing testing validation loops."""
    DB_EVENTS.clear()

def test_calculate_live_metrics_empty_store():
    """Validates that zero-traffic stores degrade gracefully without throwing exceptions."""
    result = calculate_live_metrics("STORE_BLR_002")
    assert result["unique_visitors"] == 0
    assert result["conversion_rate"] == 0.0
    assert result["data_confidence"] == "LOW"

def test_calculate_live_metrics_with_traffic():
    """Validates metrics calculation when live traffic is processed."""
    mock_event = StoreEvent(
        event_id="uuid-unique-111",
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_raunak_01",
        event_type="ENTRY",
        timestamp=datetime.utcnow(),
        confidence=0.95,
        metadata={"session_seq": 1}
    )
    
    process_batch([mock_event])
    result = calculate_live_metrics("STORE_BLR_002")
    
    assert result["unique_visitors"] == 1
    assert result["data_confidence"] == "LOW"  # Low confidence because total samples < 20