import os
from dotenv import load_dotenv

load_dotenv()


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default

DB_PATH = os.getenv("TOMATO_DB_PATH", "./tomato.db")
USD_INR_RATE = env_float("USD_INR_RATE", 85.0)
CACHE_TTL_SECONDS = env_int("TOMATO_CACHE_TTL_SECONDS", 300)
CACHE_SIMILARITY = env_float("TOMATO_CACHE_SIMILARITY", 0.94)
TRACE_QUEUE_SIZE = env_int("TOMATO_TRACE_QUEUE_SIZE", 10000)
DEFAULT_RPM = env_int("TOMATO_DEFAULT_RPM", 60)
DEFAULT_BUDGET_INR = env_float("TOMATO_DEFAULT_BUDGET_INR", 10000.0)
DEFAULT_TOKEN_BUDGET = env_int("TOMATO_DEFAULT_TOKEN_BUDGET", 2_000_000)
PROVIDER_TIMEOUT = env_float("TOMATO_PROVIDER_TIMEOUT", 45.0)
MAX_PROVIDER_RETRIES = env_int("TOMATO_MAX_PROVIDER_RETRIES", 2)
CIRCUIT_FAILURES = env_int("TOMATO_CIRCUIT_FAILURES", 3)
CIRCUIT_RESET_SECONDS = env_int("TOMATO_CIRCUIT_RESET_SECONDS", 30)
MAX_REPAIR_ATTEMPTS = env_int("TOMATO_MAX_REPAIR_ATTEMPTS", 1)
