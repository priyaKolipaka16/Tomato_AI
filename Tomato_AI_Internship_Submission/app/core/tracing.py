import logging
import queue
import threading
from app.config import TRACE_QUEUE_SIZE
from app.database import transaction

logger = logging.getLogger("tomato.tracing")
_trace_queue = queue.Queue(maxsize=TRACE_QUEUE_SIZE)
_worker = None
_stop = threading.Event()
_dropped = 0
_dropped_lock = threading.Lock()


def _write_trace(item):
    with transaction() as db:
        db.execute("""INSERT OR REPLACE INTO traces
            (request_id, team_id, route_policy, provider, status, cache_hit,
             fallback_used, prompt_tokens, completion_tokens, total_tokens,
             spend_inr, latency_ms, gateway_overhead_ms, error_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (item["request_id"], item["team_id"], item.get("route_policy"), item.get("provider"),
             item.get("status", "success"), int(item.get("cache_hit", False)),
             int(item.get("fallback_used", False)), item.get("prompt_tokens", 0),
             item.get("completion_tokens", 0), item.get("total_tokens", 0),
             item.get("spend_inr", 0), item.get("latency_ms", 0),
             item.get("gateway_overhead_ms", 0), item.get("error_type")))


def _run():
    while not _stop.is_set() or not _trace_queue.empty():
        try:
            item = _trace_queue.get(timeout=0.25)
        except queue.Empty:
            continue
        try:
            _write_trace(item)
        except Exception:
            logger.exception("Trace write failed")
        finally:
            _trace_queue.task_done()


def start_trace_worker():
    global _worker
    if _worker and _worker.is_alive():
        return
    _stop.clear()
    _worker = threading.Thread(target=_run, name="tomato-trace-worker", daemon=True)
    _worker.start()


def enqueue_trace(item):
    global _dropped
    try:
        _trace_queue.put_nowait(dict(item))
        return True
    except queue.Full:
        with _dropped_lock:
            _dropped += 1
        return False


def stop_trace_worker(timeout=5):
    _stop.set()
    if _worker:
        _worker.join(timeout=timeout)


def trace_queue_metrics():
    with _dropped_lock:
        dropped = _dropped
    return {"queue_depth": _trace_queue.qsize(), "dropped_traces": dropped}
