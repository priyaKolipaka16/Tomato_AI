from app.core.semantic_cache import store, lookup


def test_cache_is_team_isolated(test_db):
    response = {"choices": [{"message": {"content": "A safe response"}}]}
    store("team-a", "auto", [{"role": "user", "content": "how do returns work"}],
          0.0, 100, response, ttl=60)
    found, score = lookup("team-a", "auto", [{"role": "user", "content": "how do returns work"}],
                          0.0, 100, threshold=0.9)
    assert found["choices"][0]["message"]["content"] == "A safe response"
    other, _ = lookup("team-b", "auto", [{"role": "user", "content": "how do returns work"}],
                      0.0, 100, threshold=0.9)
    assert other is None
