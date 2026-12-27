import json
from fastapi import APIRouter, Depends, HTTPException
from app.schemas import PromptRequest, PromptActivationRequest
from app.security import verify_api_key
from app.database import connect, transaction

router = APIRouter(tags=["Prompt Registry"])

@router.post("/v1/prompts/")
@router.post("/v1/prompts")
def create_prompt(request: PromptRequest, team_id: str = Depends(verify_api_key)):
    with transaction() as db:
        row = db.execute("SELECT COALESCE(MAX(version), 0) AS v FROM prompts WHERE team_id = ? AND prompt_name = ?",
                         (team_id, request.prompt_name)).fetchone()
        version = int(row["v"]) + 1
        if request.activate:
            db.execute("UPDATE prompts SET is_active = 0 WHERE team_id = ? AND prompt_name = ?",
                       (team_id, request.prompt_name))
        db.execute("""INSERT INTO prompts(team_id, prompt_name, version, template, variables, is_active)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (team_id, request.prompt_name, version, request.prompt_text,
             json.dumps(request.variables), int(request.activate)))
    return {"message": "Prompt version created", "prompt_name": request.prompt_name,
            "version": version, "is_active": request.activate}

@router.get("/v1/prompts/{prompt_name}")
def read_prompt(prompt_name: str, team_id: str = Depends(verify_api_key)):
    db = connect()
    try:
        row = db.execute("""SELECT prompt_name, version, template, variables, created_at
            FROM prompts WHERE team_id = ? AND prompt_name = ? AND is_active = 1
            ORDER BY version DESC LIMIT 1""", (team_id, prompt_name)).fetchone()
    finally:
        db.close()
    if not row:
        raise HTTPException(status_code=404, detail="Active prompt not found")
    return {**dict(row), "variables": json.loads(row["variables"])}

@router.get("/v1/prompts/{prompt_name}/history")
def prompt_history(prompt_name: str, team_id: str = Depends(verify_api_key)):
    db = connect()
    try:
        rows = db.execute("""SELECT version, template, variables, is_active, created_at
            FROM prompts WHERE team_id = ? AND prompt_name = ? ORDER BY version DESC""",
            (team_id, prompt_name)).fetchall()
    finally:
        db.close()
    return {"prompt_name": prompt_name, "versions": [
        {**dict(row), "variables": json.loads(row["variables"])} for row in rows]}

@router.post("/v1/prompts/activate")
def activate_prompt(request: PromptActivationRequest, team_id: str = Depends(verify_api_key)):
    with transaction() as db:
        exists = db.execute("""SELECT 1 FROM prompts WHERE team_id = ? AND prompt_name = ? AND version = ?""",
                            (team_id, request.prompt_name, request.version)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Prompt version not found")
        db.execute("UPDATE prompts SET is_active = 0 WHERE team_id = ? AND prompt_name = ?",
                   (team_id, request.prompt_name))
        db.execute("UPDATE prompts SET is_active = 1 WHERE team_id = ? AND prompt_name = ? AND version = ?",
                   (team_id, request.prompt_name, request.version))
    return {"message": "Prompt version promoted", "prompt_name": request.prompt_name,
            "active_version": request.version}
