from app.routing import router as gateway_router

class MockGroq:
    def chat(self, request):
        raise AssertionError("Chaos header should skip Groq before it is called")

    def stream(self, request):
        raise AssertionError("Not used")

class MockGemini:
    def chat(self, request):
        return {"id": "mock", "choices": [{"message": {"role": "assistant", "content": "fallback worked"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}}

    def stream(self, request):
        yield "data: [DONE]\\n\\n"


def test_chaos_header_falls_back(monkeypatch):
    monkeypatch.setitem(gateway_router.PROVIDERS, "groq", MockGroq())
    monkeypatch.setitem(gateway_router.PROVIDERS, "gemini", MockGemini())
    result, provider, route = gateway_router.route_chat_completion(
        {"model": "auto", "messages": [{"role": "user", "content": "hello"}]},
        policy="cheapest", chaos_header="fail-provider=groq")
    assert provider == "gemini"
    assert route["fallback_used"] is True
    assert result["choices"][0]["message"]["content"] == "fallback worked"
