from fastapi import HTTPException
from app.database import transaction

def reserve_check(team_id: str, estimated_cost_inr: float, estimated_tokens: int):
    with transaction() as db:
        row = db.execute("SELECT budget_inr, spent_inr, token_budget, tokens_used FROM teams WHERE team_id = ?", (team_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=403, detail="Team is not configured")
        if row["spent_inr"] + estimated_cost_inr > row["budget_inr"]:
            raise HTTPException(status_code=429, detail={"error": "budget_exceeded", "budget_inr": row["budget_inr"], "spent_inr": row["spent_inr"]})
        if row["tokens_used"] + estimated_tokens > row["token_budget"]:
            raise HTTPException(status_code=429, detail={"error": "token_budget_exceeded", "token_budget": row["token_budget"], "tokens_used": row["tokens_used"]})
        db.execute("UPDATE teams SET spent_inr = spent_inr + ?, tokens_used = tokens_used + ? WHERE team_id = ?",
                   (estimated_cost_inr, estimated_tokens, team_id))

def release_reservation(team_id: str, reserved_cost: float, reserved_tokens: int):
    with transaction() as db:
        db.execute("UPDATE teams SET spent_inr = MAX(0, spent_inr - ?), tokens_used = MAX(0, tokens_used - ?) WHERE team_id = ?",
                   (reserved_cost, reserved_tokens, team_id))

def record_usage(request_id, team_id, provider, model, prompt_tokens, completion_tokens, spend_inr,
                 reserved_cost=0.0, reserved_tokens=0):
    total = prompt_tokens + completion_tokens
    with transaction() as db:
        db.execute("""INSERT INTO usage_records
            (request_id, team_id, provider, model, prompt_tokens, completion_tokens, total_tokens, spend_inr)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (request_id, team_id, provider, model, prompt_tokens, completion_tokens, total, spend_inr))
        db.execute("""UPDATE teams SET spent_inr = MAX(0, spent_inr - ?) + ?,
            tokens_used = MAX(0, tokens_used - ?) + ? WHERE team_id = ?""",
            (reserved_cost, spend_inr, reserved_tokens, total, team_id))
