import statistics
from fastapi import APIRouter, Depends, HTTPException
from app.schemas import BudgetRequest, PolicyRequest
from app.security import require_admin
from app.database import connect, transaction
from app.core.teams import update_team_policy
from app.core.circuit_breaker import BREAKERS
from app.core.tracing import trace_queue_metrics
from app.core.semantic_cache import cache_metrics
from app.core.teams import create_team
from app.security import hash_key

router = APIRouter(prefix="/v1/admin", tags=["Admin"])

@router.post("/budgets")
def set_budget(request: BudgetRequest, _: bool = Depends(require_admin)):
    amount = request.budget_inr if request.budget_inr is not None else request.monthly_budget
    if amount is None:
        raise HTTPException(status_code=422, detail="budget_inr is required")
    with transaction() as db:
        db.execute("""INSERT INTO teams(team_id, rpm, budget_inr, token_budget)
            VALUES (?, 60, ?, 2000000)
            ON CONFLICT(team_id) DO UPDATE SET budget_inr = excluded.budget_inr""",
            (request.team_id, amount))
    return {"message": "Budget configured", "budget": get_budget_data(request.team_id)}


def get_budget_data(team_id):
    db = connect()
    try:
        row = db.execute("SELECT team_id, budget_inr, spent_inr, token_budget, tokens_used FROM teams WHERE team_id = ?",
                         (team_id,)).fetchone()
    finally:
        db.close()
    if not row:
        return None
    data = dict(row)
    data["remaining_budget_inr"] = max(0, data["budget_inr"] - data["spent_inr"])
    data["remaining_tokens"] = max(0, data["token_budget"] - data["tokens_used"])
    return data

@router.get("/budgets/{team_id}")
def get_budget(team_id: str, _: bool = Depends(require_admin)):
    result = get_budget_data(team_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Team not found")
    return result

@router.post("/budgets/reset")
def reset_budget(team_id: str, _: bool = Depends(require_admin)):
    with transaction() as db:
        cur = db.execute("UPDATE teams SET spent_inr = 0, tokens_used = 0 WHERE team_id = ?", (team_id,))
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="Team not found")
    return {"message": "Budget usage reset", "team_id": team_id}

@router.patch("/teams/{team_id}/policy")
def set_policy(team_id: str, request: PolicyRequest, _: bool = Depends(require_admin)):
    try:
        update_team_policy(team_id, request.routing_policy, request.rpm,
                           request.budget_inr, request.token_budget, request.blocked_topics)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"team_id": team_id, "policy": request.model_dump(exclude_none=True)}

@router.get("/metrics")
def metrics(_: bool = Depends(require_admin)):
    db = connect()
    try:
        rows = db.execute("SELECT latency_ms, gateway_overhead_ms, status, spend_inr, team_id FROM traces").fetchall()
        team_spend = db.execute("SELECT team_id, SUM(spent_inr) AS spend_inr FROM teams GROUP BY team_id").fetchall()
    finally:
        db.close()
    latencies = sorted(float(r["latency_ms"]) for r in rows)
    overheads = sorted(float(r["gateway_overhead_ms"]) for r in rows)
    errors = sum(1 for r in rows if r["status"] != "success")
    def percentile(values, p):
        if not values:
            return 0.0
        index = min(len(values) - 1, max(0, int(round((len(values) - 1) * p))))
        return round(values[index], 2)
    total = len(rows)
    return {
        "requests": total,
        "p50_latency_ms": percentile(latencies, 0.50),
        "p95_latency_ms": percentile(latencies, 0.95),
        "p50_gateway_overhead_ms": percentile(overheads, 0.50),
        "p95_gateway_overhead_ms": percentile(overheads, 0.95),
        "error_rate_percent": round(errors * 100 / total, 2) if total else 0,
        "spend_by_team_inr": [dict(r) for r in team_spend],
        "circuit_breakers": {name: breaker.snapshot() for name, breaker in BREAKERS.items()},
        "cache": cache_metrics(),
        "trace_pipeline": trace_queue_metrics(),
    }


@router.get("/teams")
def list_teams(_: bool = Depends(require_admin)):
    db = connect()
    try:
        rows = db.execute("SELECT team_id, rpm, budget_inr, spent_inr, token_budget, tokens_used, routing_policy, created_at FROM teams ORDER BY team_id").fetchall()
    finally:
        db.close()
    return {"teams": [dict(row) for row in rows]}

@router.post("/teams")
def create_admin_team(request: dict, _: bool = Depends(require_admin)):
    team_id, api_key = create_team(
        rpm=request.get("rpm"), budget_inr=request.get("budget_inr"),
        blocked_topics=request.get("blocked_topics"),
        routing_policy=request.get("routing_policy", "cheapest"),
        token_budget=request.get("token_budget"))
    return {"team_id": team_id, "api_key": api_key}

@router.post("/teams/{team_id}/keys")
def rotate_team_key(team_id: str, _: bool = Depends(require_admin)):
    import secrets
    api_key = "tomato_" + secrets.token_urlsafe(32)
    with transaction() as db:
        exists = db.execute("SELECT 1 FROM teams WHERE team_id = ?", (team_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Team not found")
        db.execute("UPDATE api_keys SET active = 0 WHERE team_id = ?", (team_id,))
        db.execute("INSERT INTO api_keys(key_hash, team_id, label) VALUES (?, ?, 'rotated')",
                   (hash_key(api_key), team_id))
    return {"team_id": team_id, "api_key": api_key}
