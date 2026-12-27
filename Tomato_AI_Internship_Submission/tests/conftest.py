import os
import pytest

os.environ.setdefault("TOMATO_EVAL_HOOKS", "true")
os.environ.setdefault("ADMIN_API_KEY", "test-admin")
os.environ.setdefault("TOMATO_EMBEDDING_BACKEND", "local-hash")

@pytest.fixture
def test_db(tmp_path, monkeypatch):
    import app.database as database
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    yield
