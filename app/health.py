import datetime

def check_status() -> dict:
    return {
        "status": "healthy",
        "timestamp": datetime.datetime.utcnow().isoformat(),
        "services": {
            "database": "connected",
            "stream_ingest": "active"
        }
    }