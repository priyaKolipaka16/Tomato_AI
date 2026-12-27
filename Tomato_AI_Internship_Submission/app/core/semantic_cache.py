import json
import time
from app.database import connect, transaction
from app.config import CACHE_TTL_SECONDS, CACHE_SIMILARITY
from app.core.embeddings import embed_text, cosine


def _request_text(messages):
    return "\n".join(f"{m.get('role')}:{m.get('content') or ''}" for m in messages)


def _metadata_key(model, temperature, max_tokens, tools, response_format, prompt_version, routing_policy):
    data = {"model": model, "temperature": temperature, "max_tokens": max_tokens,
            "tools": tools or [], "response_format": response_format or {},
            "prompt_version": prompt_version, "routing_policy": routing_policy}
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def lookup(team_id, model, messages, temperature, max_tokens, tools=None,
           response_format=None, prompt_version=None, threshold=None, routing_policy="cheapest"):
    metadata = _metadata_key(model, temperature, max_tokens, tools, response_format, prompt_version, routing_policy)
    query = _request_text(messages)
    vector = embed_text(query)
    now = time.time()
    db = connect()
    try:
        rows = db.execute("""SELECT id, embedding, response_json FROM cache_entries
            WHERE team_id = ? AND metadata_key = ? AND expires_at > ?
            ORDER BY id DESC LIMIT 250""", (team_id, metadata, now)).fetchall()
    finally:
        db.close()
    cutoff = CACHE_SIMILARITY if threshold is None else threshold
    best = None
    best_score = 0.0
    for row in rows:
        score = cosine(vector, json.loads(row["embedding"]))
        if score > best_score:
            best, best_score = row, score
    if best and best_score >= cutoff:
        return json.loads(best["response_json"]), best_score
    return None, best_score


def store(team_id, model, messages, temperature, max_tokens, response,
          tools=None, response_format=None, prompt_version=None, ttl=None, routing_policy="cheapest"):
    metadata = _metadata_key(model, temperature, max_tokens, tools, response_format, prompt_version, routing_policy)
    query = _request_text(messages)
    vector = embed_text(query)
    expires = time.time() + (CACHE_TTL_SECONDS if ttl is None else ttl)
    with transaction() as db:
        db.execute("""INSERT INTO cache_entries
            (team_id, metadata_key, query_text, embedding, response_json, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (team_id, metadata, query, json.dumps(vector), json.dumps(response), expires))
        db.execute("DELETE FROM cache_entries WHERE expires_at <= ?", (time.time(),))
        db.execute("""DELETE FROM cache_entries WHERE id IN (
            SELECT id FROM cache_entries WHERE team_id = ? ORDER BY id DESC LIMIT -1 OFFSET 1000
        )""", (team_id,))


def cache_metrics(team_id=None):
    db = connect()
    try:
        if team_id:
            total = db.execute("SELECT COUNT(*) FROM cache_entries WHERE team_id = ?", (team_id,)).fetchone()[0]
            counts = db.execute("SELECT COUNT(*) AS requests, SUM(cache_hit) AS hits FROM traces WHERE team_id = ?", (team_id,)).fetchone()
        else:
            total = db.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0]
            counts = db.execute("SELECT COUNT(*) AS requests, SUM(cache_hit) AS hits FROM traces").fetchone()
    finally:
        db.close()
    requests = int(counts["requests"] or 0)
    hits = int(counts["hits"] or 0)
    return {
        "entries": total,
        "requests": requests,
        "hits": hits,
        "hit_rate": round(hits / requests, 4) if requests else 0.0,
        "similarity_threshold": CACHE_SIMILARITY,
        "ttl_seconds": CACHE_TTL_SECONDS,
        "embedding_backend": __import__('os').getenv('TOMATO_EMBEDDING_BACKEND', 'local-hash'),
    }
