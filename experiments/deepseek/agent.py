"""T03 checks around Harbor's native DeepSeekHarness adapter."""

from harbor.agents.installed.deepseek_harness import DeepSeekHarness

from experiments.openrouter.agent import CheckedRouter
from experiments.openrouter.profiles import DEEPSEEK


class CheckedDeepSeek(CheckedRouter, DeepSeekHarness):
    profile = DEEPSEEK

    def probe_config(self):
        connection = self.model_connection
        return self._dump_patch_yaml(self._build_patch_document(
            model_id=connection.model_id, provider=connection.provider,
            base_url=self._resolve_base_url(connection), wire_protocol=self._resolve_wire_protocol(connection),
        ))
