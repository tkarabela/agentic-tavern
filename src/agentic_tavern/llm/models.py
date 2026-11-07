"""The two model roles of the game loop, and the provider that rebuilds them when the settings change."""

import asyncio
import time
from typing import TYPE_CHECKING

from .client import LLMClient
from .status import RolesStatus

if TYPE_CHECKING:
    from agentic_tavern.settings import LLMConfig, SettingsSource

    from .status import ModelsInfo

STATUS_TTL_S = 30.0  # how long an online check's result is reused


class Models:
    """The two model roles of the game loop: ``planner`` (JSON, decisions) and ``writer`` (prose)."""

    def __init__(self, planner: LLMClient, writer: LLMClient | None = None) -> None:
        self.planner = planner
        self.writer = writer or planner
        self._status: RolesStatus | None = None
        self._status_at = 0.0
        self._status_lock = asyncio.Lock()

    @property
    def single_model(self) -> bool:
        a, b = self.planner.config, self.writer.config
        return (a.base_url, a.model) == (b.base_url, b.model)

    async def status(self, *, refresh: bool = False) -> RolesStatus:
        """Online status per role (see ``LLMClient.check_status``), reused for ``STATUS_TTL_S`` seconds."""
        async with self._status_lock:
            status = self._status
            if refresh or status is None or time.monotonic() - self._status_at > STATUS_TTL_S:
                a, b = self.planner.config, self.writer.config
                if (a.base_url, a.api_key, a.model) == (b.base_url, b.api_key, b.model):
                    planner = writer = await self.planner.check_status()
                else:
                    planner, writer = await asyncio.gather(
                        self.planner.check_status(), self.writer.check_status()
                    )
                status = self._status = RolesStatus(planner=planner, writer=writer)
                self._status_at = time.monotonic()
            return status

    async def detect_context(self) -> None:
        await asyncio.gather(self.planner.detect_context(), self.writer.detect_context())

    def describe(self) -> ModelsInfo:
        return {
            "planner": self.planner.describe(),
            "writer": self.writer.describe(),
            "single_model": self.single_model,
        }


class ModelsProvider:
    """The process-wide model clients, rebuilt whenever the [planner] or [writer] settings change (so fixed
    credentials apply without a restart). ``fixed``: always these clients (tests)."""

    def __init__(
        self, settings: SettingsSource | None = None, *, fixed: Models | None = None
    ) -> None:
        self.settings = settings
        self._models = fixed
        self._fixed = fixed is not None
        self._configs: tuple[LLMConfig, LLMConfig] | None = None  # what _models was built from

    def get(self) -> Models:
        """The current clients; ``settings.SettingsError`` if the settings name no usable planner."""
        if self._fixed and self._models is not None:
            return self._models
        if self.settings is None:
            msg = "ModelsProvider needs settings or fixed models"
            raise RuntimeError(msg)
        configs = self.settings.get().models()
        if self._models is None or configs != self._configs:
            planner, writer = configs
            self._models = Models(LLMClient(planner), LLMClient(writer))
            self._configs = configs
        return self._models
