"""The record of one LLM request, kept in ingestion runs and in every game step."""

from pydantic import BaseModel, ConfigDict


class LLMCall(BaseModel):
    # as for the state models: responses always contain every field (see ``models.BaseModel``)
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    stage: str
    label: str = ""
    attempt: int = 1
    model: str = ""
    role: str = ""  # planner | writer
    mode: str = ""  # json | schema (json_schema output) | prose
    messages: list[dict] = []
    raw_response: str = ""
    first_token_s: float | None = None
    ok: bool = False
    error: str = ""
    latency_s: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None  # prompt tokens served from the provider's prefix cache
    params: dict = {}  # temperature / max_tokens / extra_body actually sent (after per-role overrides)
    reasoning_tokens: int | None = None
    cached: bool = False
    context_warning: str = (
        ""  # the server probably cut the prompt to fit its context (see ``context``)
    )
