# PROMPT: "Generate a pytest file checking operational retail anomalies like BILLING_QUEUE_SPIKE alerts."
# CHANGES MADE: Tailored the mock return structure assertions to match app/anomalies.py.

import pytest
from app.anomalies import detect_active_anomalies

def test_detect_active_anomalies_logging():
    """Ensures operational alerts flag the correct mitigation procedures."""
    anomalies = detect_active_anomalies("STORE_BLR_002")
    assert len(anomalies) == 1
    assert anomalies[0]["anomaly_type"] == "BILLING_QUEUE_SPIKE"
    assert anomalies[0]["severity"] == "WARN"
    assert "suggested_action" in anomalies[0]