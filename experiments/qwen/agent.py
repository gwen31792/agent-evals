"""T03 checks around Harbor's native QwenCode adapter."""

from harbor.agents.installed.qwen_code import QwenCode

from experiments.openrouter.agent import CheckedRouter
from experiments.openrouter.profiles import QWEN


class CheckedQwen(CheckedRouter, QwenCode):
    profile = QWEN
