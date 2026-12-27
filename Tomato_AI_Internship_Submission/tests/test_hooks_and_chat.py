from fastapi.testclient import TestClient
from main import app
from app.core.teams import create_team
from app.routing import router as gateway_router

class MockGroq:
    def chat(self, request):
        return {"id": "mock-id", "object": "chat.completion", "model": "mock",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Mock model response"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13}}


def test_eval_hooks_and_chat(test_db, monkeypatch):
    monkeypatch.setenv("TOMATO_EVAL_HOOKS", "true")
    monkeypatch.setitem(gateway_router.PROVIDERS, "groq", MockGroq())
    team_id, api_key = create_team(rpm=30, budget_inr=5000)
    with TestClient(app) as client:
        providers = client.get("/api/eval/providers")
        assert providers.status_code == 200
        assert providers.json()["providers"] == ["groq", "gemini"]
        response = client.post("/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "auto", "messages": [{"role": "user", "content": "hello"}],
                  "temperature": 0.8, "max_tokens": 100})
        assert response.status_code == 200, response.text
        assert response.json()["provider"] == "groq"
        usage = client.get("/v1/usage", headers={"Authorization": f"Bearer {api_key}"})
        assert usage.status_code == 200


def test_team_hook_contract(test_db, monkeypatch):
    monkeypatch.setenv("TOMATO_EVAL_HOOKS", "true")
    with TestClient(app) as client:
        response = client.post("/api/eval/team", json={
            "rpm": 25,
            "budget_inr": 2500,
            "blocked_topics": ["internal-only"]
        })
    assert response.status_code == 200
    assert set(response.json()) == {"api_key"}
    assert response.json()["api_key"].startswith("tomato_")


def test_chaos_header_is_passed_through_gateway(test_db, monkeypatch):
    monkeypatch.setitem(gateway_router.PROVIDERS, "groq", MockGroq())
    class MockGemini:
        def chat(self, request):
            return {"id": "fallback-id", "choices": [{"message": {"role": "assistant", "content": "Gemini fallback response"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9}}
        def stream(self, request):
            yield "data: [DONE]\n\n"
    monkeypatch.setitem(gateway_router.PROVIDERS, "gemini", MockGemini())
    _, api_key = create_team(rpm=30, budget_inr=5000)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "X-Tomato-Chaos": "fail-provider=groq"},
            json={"model": "auto", "messages": [{"role": "user", "content": "hello"}],
                  "temperature": 0.8, "max_tokens": 100})
    assert response.status_code == 200, response.text
    assert response.json()["provider"] == "gemini"
    assert response.json()["route"]["fallback_used"] is True


def test_streaming_sse_response(test_db, monkeypatch):
    class StreamingMock:
        def chat(self, request):
            raise AssertionError("Non-streaming path should not be used")
        def stream(self, request):
            yield 'data: {"id":"stream-1","choices":[{"delta":{"content":"hello"},"index":0}]}\n\n'
            yield "data: [DONE]\n\n"
    monkeypatch.setitem(gateway_router.PROVIDERS, "groq", StreamingMock())
    _, api_key = create_team(rpm=30, budget_inr=5000)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "auto", "stream": True,
                  "messages": [{"role": "user", "content": "hello"}],
                  "temperature": 0.5, "max_tokens": 100})
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert "hello" in response.text
    assert response.text.count("[DONE]") == 1


def test_pii_is_redacted_before_provider(test_db, monkeypatch):
    captured = {}
    class CaptureGroq:
        def chat(self, request):
            captured['messages'] = request['messages']
            return {"id": "pii-test", "choices": [{"message": {"role": "assistant", "content": "received"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}
        def stream(self, request):
            return iter(())
    monkeypatch.setitem(gateway_router.PROVIDERS, "groq", CaptureGroq())
    _, api_key = create_team(rpm=30, budget_inr=5000)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "auto", "messages": [{"role": "user", "content":
                "Email priya@example.com phone 9876543210 PAN ABCDE1234F"}],
                "temperature": 0.8, "max_tokens": 100})
    assert response.status_code == 200
    provider_text = captured['messages'][0]['content']
    assert "priya@example.com" not in provider_text
    assert "9876543210" not in provider_text
    assert "ABCDE1234F" not in provider_text
