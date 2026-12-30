"""Claude Code with an in-place OpenRouter tool check."""

from harbor.agents.installed.claude_code import ClaudeCode

from experiments.openrouter.agent import CheckedRouter
from .prepare import HARNESS


class CheckedClaude(CheckedRouter, ClaudeCode):
    profile = HARNESS
