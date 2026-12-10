"""The record of one LLM request, kept in ingestion runs and in every game step."""

from pydantic import BaseModel, ConfigDict


class LLMCall(BaseModel):
    # as for the state models: responses always contain every field (see ``models.BaseModel``)
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    stage: str
    label: str = ""
    attempt: int = 1
    model: str = ""  # the model asked for (the configured name)
    # what answered: a hosted model can change under an unchanged name, and a router serves what it has loaded
    served_model: str = ""  # the model name in the provider's response, when it gives one
    fingerprint: str = ""  # the response's system_fingerprint, when it gives one
    host: str = ""  # the endpoint's host[:port]; never the key
    # answered from a recording by ``llm.replay`` (a fork's earlier turns): the engine that wrote this trace line did
    # not play the call, and the three fields above are the recording's
    replayed: bool = False
    role: str = ""  # planner | writer
    mode: str = ""  # json | schema (json_schema output) | prose
    messages: list[dict] = []
    raw_response: str = ""
    first_token_s: float | None = None
    ok: bool = False
    pending: bool = False  # the request is still in flight: not yet ok, and not failed
    error: str = ""
    latency_s: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None  # prompt tokens served from the provider's prefix cache
    params: dict = {}  # temperature / max_tokens / extra_body actually sent (after per-role overrides)
    # TASK-103: the stage's ``thinking`` level, and the level sent where the model has no word for it ("" if none)
    thinking: str = ""
    # part of completion_tokens: as the server reported it, else counted from ``reasoning`` (see below)
    reasoning_tokens: int | None = None
    # the model's reasoning as the server returned it apart from the answer (``reasoning_content``, or ``reasoning``
    # on OpenRouter); empty when it sent none, or hid it (TASK-049.4)
    reasoning: str = ""
    # reasoning_tokens counted from ``reasoning`` (characters / 4) because the server reported no count
    reasoning_estimated: bool = False
    cached: bool = False
    context_warning: str = (
        ""  # the server probably cut the prompt to fit its context (see ``context``)
    )
