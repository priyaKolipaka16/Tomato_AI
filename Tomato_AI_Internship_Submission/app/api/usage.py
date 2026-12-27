from fastapi import APIRouter, Depends
from app.security import verify_api_key
from app.database import connect

router = APIRouter(tags=["Usage"])

@router.get("/v1/usage")
def usage(team_id: str = Depends(verify_api_key)):
    db = connect()
    try:
        rows = db.execute("""SELECT provider, SUM(prompt_tokens) AS prompt_tokens,
            SUM(completion_tokens) AS completion_tokens, SUM(total_tokens) AS total_tokens,
            SUM(spend_inr) AS spend_inr, COUNT(*) AS requests
            FROM usage_records WHERE team_id = ? GROUP BY provider""", (team_id,)).fetchall()
        team = db.execute("SELECT budget_inr, spent_inr, token_budget, tokens_used FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    finally:
        db.close()
    return {"team_id": team_id, "providers": [dict(r) for r in rows],
            "budget": dict(team) if team else None}
