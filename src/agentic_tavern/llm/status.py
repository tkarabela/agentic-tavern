"""What the GUI shows about the models: each role's online status and its model and context size."""

from enum import StrEnum
from typing import NotRequired, TypedDict


class OnlineStatus(StrEnum):
    OK = "ok"
    AUTH_ERROR = "auth_error"
    UNREACHABLE = "unreachable"
    ERROR = "error"


class RoleStatus(TypedDict):
    """Result of an online check (``LLMClient.check_status``)."""

    status: OnlineStatus
    message: str


class RolesStatus(TypedDict):
    planner: RoleStatus
    writer: RoleStatus


class EndpointInfo(TypedDict):
    """One model as shown in the GUI (``LLMClient.describe``)."""

    model: str
    source: str
    context: int | None
    context_source: str
    context_low: bool
    recommended_context: int


class ModelInfo(EndpointInfo):
    """One role's model, and the models its routed stages run on, by stage (TASK-008; only when there are some).
    A game's seed step records it, so a replay gives each routed stage the context it was played with."""

    routes: NotRequired[dict[str, EndpointInfo]]


class ModelsInfo(TypedDict):
    planner: ModelInfo
    writer: ModelInfo
    single_model: bool
