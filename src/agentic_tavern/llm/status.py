"""What the GUI shows about the models: each role's online status and its model and context size."""

from enum import StrEnum
from typing import TypedDict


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


class ModelInfo(TypedDict):
    """One role's model as shown in the GUI (``LLMClient.describe``)."""

    model: str
    source: str
    context: int | None
    context_source: str
    context_low: bool
    recommended_context: int


class ModelsInfo(TypedDict):
    planner: ModelInfo
    writer: ModelInfo
    single_model: bool
