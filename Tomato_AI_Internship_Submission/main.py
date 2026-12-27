from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.database import init_db, seed_environment_teams
from app.core.tracing import start_trace_worker, stop_trace_worker
from app.api.chat import router as chat_router
from app.api.eval_hooks import router as eval_hooks_router
from app.api.usage import router as usage_router
from app.api.prompts import router as prompts_router
from app.api.traces import router as traces_router
from app.api.admin import router as admin_router
from app.api.evals import router as evals_router
from app.api.refund_agent import router as refund_agent_router
from app.api.dashboard import router as dashboard_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_environment_teams()
    start_trace_worker()
    yield
    stop_trace_worker()

app = FastAPI(title="Tomato AI Platform", version="2.0.0",
              description="OpenAI-compatible multi-provider LLM gateway and internal AI control plane",
              lifespan=lifespan)

app.include_router(chat_router)
app.include_router(eval_hooks_router)
app.include_router(usage_router)
app.include_router(prompts_router)
app.include_router(traces_router)
app.include_router(admin_router)
app.include_router(evals_router)
app.include_router(refund_agent_router)
app.include_router(dashboard_router)

@app.get("/", tags=["Home"])
def home():
    return {"service": "Tomato AI Platform", "status": "running", "docs": "/docs", "dashboard": "/admin"}

@app.get("/health", tags=["Home"])
def health():
    return {"status": "ok"}
