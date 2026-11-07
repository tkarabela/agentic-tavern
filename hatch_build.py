"""Build hook: wheels carry the GUI, built from ``frontend/`` with npm (so building a wheel needs Node.js), and
the shipped cards and players (``default/``).

Editable installs (``uv sync``) skip it: there the app serves ``frontend/dist`` from the checkout.
"""

import shutil
import subprocess
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class FrontendBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if self.target_name != "wheel" or version == "editable":
            return
        frontend = Path(self.root) / "frontend"
        npm = shutil.which("npm")
        if npm is None:
            msg = "building a wheel builds the GUI, which needs Node.js (npm) on PATH"
            raise RuntimeError(msg)
        for args in (["ci"], ["run", "build"]):
            subprocess.run([npm, *args], cwd=frontend, check=True)  # noqa: S603 - fixed npm commands
        # served by config.FRONTEND_DIR from inside the installed package
        build_data["force_include"][str(frontend / "dist")] = "agentic_tavern/frontend"
        # the shipped cards and players, copied into a new data folder (settings.Paths.defaults)
        build_data["force_include"][str(Path(self.root) / "default")] = "agentic_tavern/default"
