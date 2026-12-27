import threading
import time
from app.config import CIRCUIT_FAILURES, CIRCUIT_RESET_SECONDS

class CircuitBreaker:
    def __init__(self, failure_threshold=CIRCUIT_FAILURES, reset_seconds=CIRCUIT_RESET_SECONDS):
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self.failures = 0
        self.opened_at = None
        self.state = "closed"
        self.lock = threading.Lock()

    def allow(self):
        with self.lock:
            if self.state == "closed":
                return True
            if time.monotonic() - self.opened_at >= self.reset_seconds:
                self.state = "half_open"
                return True
            return False

    def success(self):
        with self.lock:
            self.failures = 0
            self.state = "closed"
            self.opened_at = None

    def failure(self):
        with self.lock:
            self.failures += 1
            if self.failures >= self.failure_threshold:
                self.state = "open"
                self.opened_at = time.monotonic()

    def snapshot(self):
        with self.lock:
            return {"state": self.state, "failures": self.failures,
                    "opened_at_monotonic": self.opened_at}

BREAKERS = {"groq": CircuitBreaker(), "gemini": CircuitBreaker()}
