"""GLM alone uses Harbor's OpenCode V2 adapter with the shared T03 checks."""

from harbor.agents.installed.opencode_v2 import OpenCodeV2

from experiments.openrouter.agent import CheckedRouter
from experiments.openrouter.profiles import GLM


class CheckedOpenCodeV2(CheckedRouter, OpenCodeV2):
    profile = GLM

    def _native_config(self):
        config = super()._native_config()
        config["update"] = "disable"
        # Keep maintenance requests on the trial model as well.
        model = {"providerID": "openrouter", "model": self.model_connection.model_id}
        config["agents"] = {name: {"model": model} for name in ("title", "summary", "compaction")}
        config["policies"].extend([
            {"action": "provider.use", "resource": "*", "effect": "deny"},
            {"action": "provider.use", "resource": "openrouter", "effect": "allow"},
        ])
        return config

    def probe_config(self):
        # Harbor discovers its private npm binary during setup. It isn't on PATH.
        return {"cli": self._executable, "config": self._native_config()}
