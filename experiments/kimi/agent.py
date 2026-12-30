"""T03 checks around Harbor's native KimiCode adapter."""

from harbor.agents.installed.kimi_code import KimiCode

from experiments.openrouter.agent import CheckedRouter
from experiments.openrouter.profiles import KIMI


class CheckedKimi(CheckedRouter, KimiCode):
    profile = KIMI
