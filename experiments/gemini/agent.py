"""Antigravity CLI with an in-place OpenRouter tool check."""

from harbor.agents.installed.antigravity_cli import AntigravityCli

from experiments.openrouter.agent import CheckedRouter
from .prepare import HARNESS


class CheckedGemini(CheckedRouter, AntigravityCli):
    profile = HARNESS
