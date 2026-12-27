from typing import Any
from pydantic import BaseModel, Field

class ChatRequest(BaseModel):
    model: str = "auto"
    messages: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=1024, ge=1, le=32768)
    stream: bool = False
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = "auto"
    response_format: dict[str, Any] | None = None
    prompt_name: str | None = None
    prompt_variables: dict[str, Any] = Field(default_factory=dict)

class EvalTeamRequest(BaseModel):
    rpm: int | None = Field(default=None, ge=1, le=100000)
    budget_inr: float | None = Field(default=None, gt=0)
    blocked_topics: list[str] | None = None

class PromptRequest(BaseModel):
    prompt_name: str = Field(min_length=1, max_length=100)
    prompt_text: str = Field(min_length=1, max_length=20000)
    variables: list[str] = Field(default_factory=list)
    activate: bool = True

class PromptActivationRequest(BaseModel):
    prompt_name: str
    version: int = Field(ge=1)

class DatasetRequest(BaseModel):
    dataset_name: str = Field(min_length=1, max_length=100)
    cases: list[dict[str, Any]] = Field(min_length=1, max_length=100)

class EvalRunRequest(BaseModel):
    dataset_name: str
    prompt_name: str
    prompt_versions: list[int] = Field(min_length=2, max_length=5)
    providers: list[str] = Field(default_factory=lambda: ["groq", "gemini"], min_length=2, max_length=2)

class BudgetRequest(BaseModel):
    team_id: str
    monthly_budget: float | None = Field(default=None, gt=0)
    budget_inr: float | None = Field(default=None, gt=0)

class PolicyRequest(BaseModel):
    routing_policy: str | None = None
    rpm: int | None = Field(default=None, ge=1)
    budget_inr: float | None = Field(default=None, gt=0)
    token_budget: int | None = Field(default=None, gt=0)
    blocked_topics: list[str] | None = None
