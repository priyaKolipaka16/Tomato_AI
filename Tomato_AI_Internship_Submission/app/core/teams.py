import json
import secrets
from app.database import connect, transaction
from app.security import hash_key
from app.config import DEFAULT_RPM, DEFAULT_BUDGET_INR, DEFAULT_TOKEN_BUDGET


def create_team(rpm=None, budget_inr=None, blocked_topics=None, routing_policy="cheapest", token_budget=None):
    team_id = "eval_" + secrets.token_hex(8)
    api_key = "tomato_" + secrets.token_urlsafe(32)
    with transaction() as db:
        db.execute("""INSERT INTO teams
            (team_id, rpm, budget_inr, token_budget, blocked_topics, routing_policy)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (team_id, rpm or DEFAULT_RPM,
             budget_inr if budget_inr is not None else DEFAULT_BUDGET_INR,
             token_budget or DEFAULT_TOKEN_BUDGET,
             json.dumps(blocked_topics or []), routing_policy))
        db.execute("INSERT INTO api_keys(key_hash, team_id) VALUES (?, ?)",
                   (hash_key(api_key), team_id))
    return team_id, api_key


def get_team(team_id):
    db = connect()
    try:
        row = db.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
        return dict(row) if row else None
    finally:
        db.close()


def update_team_policy(team_id, routing_policy=None, rpm=None, budget_inr=None, token_budget=None, blocked_topics=None):
    allowed = {"cheapest", "fastest", "quality"}
    if routing_policy is not None and routing_policy not in allowed:
        raise ValueError("routing_policy must be cheapest, fastest or quality")
    fields, values = [], []
    for name, value in (("routing_policy", routing_policy), ("rpm", rpm),
                        ("budget_inr", budget_inr), ("token_budget", token_budget)):
        if value is not None:
            fields.append(f"{name} = ?")
            values.append(value)
    if blocked_topics is not None:
        fields.append("blocked_topics = ?")
        values.append(json.dumps(blocked_topics))
    if not fields:
        return
    values.append(team_id)
    with transaction() as db:
        cur = db.execute(f"UPDATE teams SET {', '.join(fields)} WHERE team_id = ?", values)
        if not cur.rowcount:
            raise ValueError("Team not found")
