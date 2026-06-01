from fastapi import FastAPI, HTTPException, status, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.models import StoreEvent
import app.ingestion as ingest
import app.metrics as metrics
import app.funnel as funnel
import app.anomalies as anomalies
import app.health as health

app = FastAPI(title="Apex Retail Store Intelligence API")
templates = Jinja2Templates(directory="templates")

# DEBUGGING CORE: Prints the exact field mismatch causing 422 errors directly to the console
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    print("\n--- 🚨 SCHEMA VALIDATION ERROR DETECTED 🚨 ---")
    print(exc.errors())
    print("---------------------------------------------\n")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": exc.errors()}
    )

@app.on_event("startup")
async def startup_event():
    ingest.load_pos_transactions("data/pos_transactions.csv")

@app.post("/events/ingest", status_code=status.HTTP_200_OK)
async def ingest_events(events: list[StoreEvent]):
    success_count, errors = ingest.process_batch(events)
    if errors:
        return {"status": "partial_success", "ingested": success_count, "errors": errors}
    return {"status": "success", "ingested": success_count}

@app.get("/stores/{store_id}/metrics")
async def get_store_metrics(store_id: str):
    return metrics.calculate_live_metrics(store_id)

@app.get("/stores/{store_id}/funnel")
async def get_store_funnel(store_id: str):
    return funnel.compute_conversion_funnel(store_id)

@app.get("/stores/{store_id}/heatmap")
async def get_store_heatmap(store_id: str):
    return metrics.compute_heatmap(store_id)

@app.get("/stores/{store_id}/anomalies")
async def get_store_anomalies(store_id: str):
    return anomalies.detect_active_anomalies(store_id)

@app.get("/health")
async def get_health():
    return health.check_status()

@app.get("/dashboard", response_class=HTMLResponse)
async def serve_dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")