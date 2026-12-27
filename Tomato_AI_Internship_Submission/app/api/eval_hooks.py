import os
from fastapi import APIRouter, HTTPException
from app.schemas import EvalTeamRequest
from app.core.teams import create_team
from app.routing.router import get_provider_names
from app.config import env_bool

router = APIRouter(tags=["Evaluation Hooks"])


def _enabled():
    if not env_bool("TOMATO_EVAL_HOOKS", False):
        raise HTTPException(status_code=404, detail="Evaluation hooks are disabled")


@router.post("/api/eval/team")
def create_evaluation_team(request: EvalTeamRequest):
    _enabled()
    _, api_key = create_team(
        rpm=request.rpm,
        budget_inr=request.budget_inr,
        blocked_topics=request.blocked_topics,
    )
    return {"api_key": api_key}


@router.get("/api/eval/providers")
def evaluation_providers():
    _enabled()
    return {"providers": get_provider_names()}
