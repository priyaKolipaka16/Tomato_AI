from fastapi import APIRouter, Depends, Query
from app.security import verify_api_key
from app.database import connect
from app.core.semantic_cache import cache_metrics
from app.core.tracing import trace_queue_metrics

router = APIRouter(tags=["Observability"])

@router.get("/v1/traces")
def get_traces(limit: int = Query(default=50, ge=1, le=200), team_id: str = Depends(verify_api_key)):
    db = connect()
    try:
        rows = db.execute("SELECT * FROM traces WHERE team_id = ? ORDER BY id DESC LIMIT ?",
                          (team_id, limit)).fetchall()
    finally:
        db.close()
    return {"team_id": team_id, "total": len(rows), "traces": [dict(r) for r in rows]}

@router.get("/v1/cache/metrics")
def get_cache_metrics(team_id: str = Depends(verify_api_key)):
    return cache_metrics(team_id)

@router.get("/v1/traces/queue")
def get_queue_status(team_id: str = Depends(verify_api_key)):
    return trace_queue_metrics()
