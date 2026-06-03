import time
import uuid
import logging
import structlog
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.exceptions import RequestValidationError
from app.models import StoreEvent
import app.ingestion as ingest
import app.metrics as metrics
import app.funnel as funnel
import app.anomalies as anomalies
import app.health as health
 
structlog.configure(
    processors=[
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.stdlib.BoundLogger,
    logger_factory=structlog.stdlib.LoggerFactory(),
)
logger = structlog.get_logger()

app = FastAPI(
    title="Apex Retail Store Intelligence API",
    version="1.0.0",
    description="Real-time store analytics from CCTV event streams",
)
templates = Jinja2Templates(directory="templates")

 
@app.middleware("http")
async def log_requests(request: Request, call_next):
    trace_id = str(uuid.uuid4())
    request.state.trace_id = trace_id
    start = time.time()
    response = await call_next(request)
    latency_ms = round((time.time() - start) * 1000, 2)

    logger.info(
        "request",
        trace_id=trace_id,
        method=request.method,
        path=request.url.path,
        store_id=request.path_params.get("store_id"),
        status_code=response.status_code,
        latency_ms=latency_ms,
    )
    return response
 
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning(
        "validation_error",
        trace_id=getattr(request.state, "trace_id", "unknown"),
        errors=exc.errors(),
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": exc.errors()},
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.error(
        "unhandled_exception",
        trace_id=getattr(request.state, "trace_id", "unknown"),
        error=str(exc),
        path=request.url.path,
    )
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "error": "service_unavailable",
            "message": "An internal error occurred. Please retry.",
            "trace_id": getattr(request.state, "trace_id", "unknown"),
        },
    )

 
@app.on_event("startup")
async def startup_event():
    ingest.load_pos_transactions("data/pos_transactions.csv")
    logger.info("startup", status="ready", pos_transactions=len(ingest.POS_REGISTRY))

 
@app.post("/events/ingest", status_code=status.HTTP_200_OK)
async def ingest_events(request: Request, events: list[StoreEvent]):
    """
    Accepts batches of up to 500 events.
    Idempotent by event_id — safe to call twice with the same payload.
    Returns partial success when some events are malformed.
    """
    if len(events) > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Batch size exceeds limit of 500 events.",
        )

    success_count, errors = ingest.process_batch(events)

    logger.info(
        "ingest",
        trace_id=getattr(request.state, "trace_id", "unknown"),
        event_count=len(events),
        ingested=success_count,
        errors=len(errors),
    )

    if errors:
        return {
            "status": "partial_success",
            "ingested": success_count,
            "errors": errors,
        }
    return {"status": "success", "ingested": success_count}


@app.delete("/stores/{store_id}/events", status_code=status.HTTP_200_OK)
async def reset_store_events(request: Request, store_id: str):
    """
    Clear in-memory events for one store before re-processing a recording.
    This keeps repeated demo runs from stacking stale visitor IDs.
    """
    deleted = ingest.reset_store_events(store_id)
    logger.info(
        "reset_store_events",
        trace_id=getattr(request.state, "trace_id", "unknown"),
        store_id=store_id,
        deleted=deleted,
    )
    return {"status": "success", "store_id": store_id, "deleted": deleted}


@app.get("/stores/{store_id}/metrics")
async def get_store_metrics(store_id: str):
    """
    Live metrics: unique visitors, conversion rate, avg dwell per zone,
    queue depth, abandonment rate.
    Staff events excluded. Real-time — not cached.
    """
    return metrics.calculate_live_metrics(store_id)


@app.get("/stores/{store_id}/funnel")
async def get_store_funnel(store_id: str):
    """
    Conversion funnel: Entry → Zone Visit → Billing Queue → Purchase.
    Session-based — re-entries do not double-count a visitor.
    """
    return funnel.compute_conversion_funnel(store_id)


@app.get("/stores/{store_id}/heatmap")
async def get_store_heatmap(store_id: str):
    """
    Zone visit frequency + avg dwell, normalised 0–100.
    Includes data_confidence flag per zone.
    """
    return metrics.compute_heatmap(store_id)


@app.get("/stores/{store_id}/anomalies")
async def get_store_anomalies(store_id: str):
    """
    Active anomalies: DEAD_ZONE, BILLING_QUEUE_SPIKE, CONVERSION_DROP.
    Each includes severity and suggested_action.
    """
    return anomalies.detect_active_anomalies(store_id)


@app.get("/health")
async def get_health():
    """
    Service status, last event timestamp per store, STALE_FEED if > 10 min lag.
    Compares against wall clock — not relative to other stores.
    """
    return health.check_status()


@app.get("/dashboard", response_class=HTMLResponse)
async def serve_dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")
