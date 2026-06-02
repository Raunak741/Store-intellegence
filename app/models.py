from pydantic import BaseModel, Field, field_validator
from typing import Optional
from datetime import datetime


class EventMetadata(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: int


class StoreEvent(BaseModel):
    event_id: str = Field(..., description="Globally unique UUIDv4")
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: str
    timestamp: datetime
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = Field(..., ge=0.0, le=1.0)
    metadata: EventMetadata

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        allowed = {
            "ENTRY",
            "EXIT",
            "ZONE_ENTER",
            "ZONE_EXIT",
            "ZONE_DWELL",
            "BILLING_QUEUE_JOIN",
            "BILLING_QUEUE_ABANDON",
            "REENTRY",
        }
        if v not in allowed:
            raise ValueError(f"event_type must be one of {allowed}, got '{v}'")
        return v

    @field_validator("dwell_ms")
    @classmethod
    def dwell_must_be_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("dwell_ms must be >= 0")
        return v