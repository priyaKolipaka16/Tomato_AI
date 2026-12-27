import json
import time
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from app.schemas import DatasetRequest, EvalRunRequest
from app.security import verify_api_key
from app.database import connect, transaction
from app.routing.router import route_chat_completion, get_provider_names
from app.core.costing import calculate_cost_inr

router = APIRouter(prefix="/v1/evals", tags=["Evaluation Runner"])

@router.post("/datasets")
def create_dataset(request: DatasetRequest, team_id: str = Depends(verify_api_key)):
    for index, case in enumerate(request.cases, 1):
        if not isinstance(case.get("input"), str) or not case["input"].strip():
            raise HTTPException(status_code=422, detail=f"Case {index} requires input")
        if not isinstance(case.get("expected_keywords", []), list):
            raise HTTPException(status_code=422, detail=f"Case {index} expected_keywords must be a list")
    with transaction() as db:
        db.execute("""INSERT INTO eval_datasets(team_id, dataset_name, cases_json)
            VALUES (?, ?, ?) ON CONFLICT(team_id, dataset_name)
            DO UPDATE SET cases_json = excluded.cases_json""",
            (team_id, request.dataset_name, json.dumps(request.cases)))
    return {"message": "Evaluation dataset saved", "dataset_name": request.dataset_name,
            "cases": len(request.cases)}


def _run_eval(run_id, team_id, dataset_name, prompt_name, versions, providers):
    db = connect()
    try:
        dataset = db.execute("SELECT cases_json FROM eval_datasets WHERE team_id = ? AND dataset_name = ?",
                             (team_id, dataset_name)).fetchone()
        if not dataset:
            raise ValueError("Dataset not found")
        cases = json.loads(dataset["cases_json"])
    finally:
        db.close()
    results = []
    for provider in providers:
        for version in versions:
            db = connect()
            try:
                prompt = db.execute("""SELECT template FROM prompts WHERE team_id = ?
                    AND prompt_name = ? AND version = ?""", (team_id, prompt_name, version)).fetchone()
            finally:
                db.close()
            if not prompt:
                continue
            for index, case in enumerate(cases):
                started = time.perf_counter()
                output, score, spend, error = "", 0.0, 0.0, None
                used_provider = provider
                try:
                    system = prompt["template"].format_map(case.get("variables", {}))
                    result, actual_provider, _ = route_chat_completion({
                        "model": provider,
                        "messages": [{"role": "system", "content": system},
                                     {"role": "user", "content": case["input"]}],
                        "temperature": 0.0, "max_tokens": 400, "stream": False
                    }, policy="quality", preferred_provider=provider)
                    used_provider = actual_provider
                    output = ((result.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                    expected = case.get("expected_keywords", [])
                    score = 100.0 if not expected else round(100 * sum(1 for word in expected if word.casefold() in output.casefold()) / len(expected), 2)
                    usage = result.get("usage") or {}
                    spend = calculate_cost_inr(actual_provider, int(usage.get("prompt_tokens", 0)),
                                               int(usage.get("completion_tokens", 0)))
                except Exception as exc:
                    error = type(exc).__name__
                latency = (time.perf_counter() - started) * 1000
                results.append({"provider": used_provider, "prompt_version": version,
                                "case_index": index, "score": score, "latency_ms": latency,
                                "spend_inr": spend, "output_text": output, "error": error})
    successful = [r for r in results if not r["error"]]
    summary = {}
    for provider in providers:
        for version in versions:
            subset = [r for r in successful if r["provider"] == provider and r["prompt_version"] == version]
            key = f"{provider}:prompt_v{version}"
            summary[key] = {
                "accuracy_score": round(sum(r["score"] for r in subset) / len(subset), 2) if subset else 0,
                "average_latency_ms": round(sum(r["latency_ms"] for r in subset) / len(subset), 2) if subset else 0,
                "total_cost_inr": round(sum(r["spend_inr"] for r in subset), 6),
                "successful_cases": len(subset),
            }
    with transaction() as db:
        for item in results:
            db.execute("""INSERT INTO eval_results
                (run_id, provider, prompt_version, case_index, score, latency_ms, spend_inr, output_text, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, item["provider"], item["prompt_version"], item["case_index"],
                 item["score"], item["latency_ms"], item["spend_inr"], item["output_text"], item["error"]))
        db.execute("UPDATE eval_runs SET status = ?, summary_json = ?, completed_at = ? WHERE run_id = ?",
                   ("completed", json.dumps(summary), datetime.now(timezone.utc).isoformat(), run_id))


@router.post("/runs", status_code=202)
def create_eval_run(request: EvalRunRequest, background: BackgroundTasks,
                    team_id: str = Depends(verify_api_key)):
    if any(provider not in get_provider_names() for provider in request.providers):
        raise HTTPException(status_code=400, detail="Unsupported provider in comparison")
    if len(set(request.prompt_versions)) < 2:
        raise HTTPException(status_code=400, detail="Provide at least two prompt versions")
    db = connect()
    try:
        dataset = db.execute("SELECT 1 FROM eval_datasets WHERE team_id = ? AND dataset_name = ?",
                             (team_id, request.dataset_name)).fetchone()
        for version in request.prompt_versions:
            exists = db.execute("SELECT 1 FROM prompts WHERE team_id = ? AND prompt_name = ? AND version = ?",
                                (team_id, request.prompt_name, version)).fetchone()
            if not exists:
                raise HTTPException(status_code=404, detail=f"Prompt version {version} not found")
    finally:
        db.close()
    if not dataset:
        raise HTTPException(status_code=404, detail="Evaluation dataset not found")
    run_id = "eval_" + uuid.uuid4().hex
    with transaction() as db:
        db.execute("INSERT INTO eval_runs(run_id, team_id, dataset_name, status) VALUES (?, ?, ?, 'pending')",
                   (run_id, team_id, request.dataset_name))
    background.add_task(_run_eval, run_id, team_id, request.dataset_name,
                        request.prompt_name, request.prompt_versions, request.providers)
    return {"run_id": run_id, "status": "pending"}

@router.get("/runs/{run_id}")
def get_eval_run(run_id: str, team_id: str = Depends(verify_api_key)):
    db = connect()
    try:
        run = db.execute("SELECT * FROM eval_runs WHERE run_id = ? AND team_id = ?", (run_id, team_id)).fetchone()
        if not run:
            raise HTTPException(status_code=404, detail="Evaluation run not found")
        rows = db.execute("SELECT * FROM eval_results WHERE run_id = ? ORDER BY provider, prompt_version, case_index",
                          (run_id,)).fetchall()
    finally:
        db.close()
    result = dict(run)
    result["summary"] = json.loads(result["summary_json"]) if result["summary_json"] else None
    result["results"] = [dict(row) for row in rows]
    return result
