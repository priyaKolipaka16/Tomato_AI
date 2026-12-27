from fastapi.testclient import TestClient
from main import app
from app.core.teams import create_team
from app.routing import router as gateway_router

class MockProvider:
    def chat(self, request):
        return {"id": "eval-mock", "choices": [{"message": {"role": "assistant", "content": "A refund is reviewed based on the order and delivery status."}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 10, "total_tokens": 22}}
    def stream(self, request):
        yield "data: [DONE]\n\n"


def test_prompt_dataset_and_background_eval(test_db, monkeypatch):
    monkeypatch.setitem(gateway_router.PROVIDERS, "groq", MockProvider())
    monkeypatch.setitem(gateway_router.PROVIDERS, "gemini", MockProvider())
    _, key = create_team(rpm=100, budget_inr=5000)
    headers = {"Authorization": f"Bearer {key}"}
    with TestClient(app) as client:
        v1 = client.post("/v1/prompts/", headers=headers, json={
            "prompt_name": "refund_eval", "prompt_text": "You are a helpful refund assistant.", "variables": []})
        v2 = client.post("/v1/prompts/", headers=headers, json={
            "prompt_name": "refund_eval", "prompt_text": "You are a careful refund support assistant.", "variables": []})
        assert v1.status_code == 200 and v2.status_code == 200
        data = client.post("/v1/evals/datasets", headers=headers, json={
            "dataset_name": "refund-smoke", "cases": [{
                "input": "How is a refund reviewed?", "expected_keywords": ["refund", "order"]
            }]})
        assert data.status_code == 200
        run = client.post("/v1/evals/runs", headers=headers, json={
            "dataset_name": "refund-smoke", "prompt_name": "refund_eval",
            "prompt_versions": [1, 2], "providers": ["groq", "gemini"]})
        assert run.status_code == 202
        detail = client.get("/v1/evals/runs/" + run.json()["run_id"], headers=headers)
        assert detail.status_code == 200
        assert detail.json()["status"] == "completed"
        assert len(detail.json()["results"]) == 4
