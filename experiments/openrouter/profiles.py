"""OpenRouter clients. Each Job owns its model ID and version pin."""

from pathlib import Path

from experiments.claude.prepare import HARNESS as CLAUDE
from experiments.gemini.prepare import HARNESS as GEMINI
from .config import HOST, Harness


def chat(name, harness, executable, adapter, vendor, token_env, **options):
    return Harness(
        here=Path(__file__).resolve().parents[1] / name, harness=harness, executable=executable,
        adapter=adapter, vendor=vendor, token_env=token_env, base_url=f"https://{HOST}/api/v1",
        protocol="openai_chat_completions", **options,
    )


DEEPSEEK = chat("deepseek", "deepseek-harness", "dsh", "CheckedDeepSeek", "deepseek",
                "DSH_HARBOR_API_KEY", disable_web=True)
KIMI = chat("kimi", "kimi-code", "kimi", "CheckedKimi", "moonshotai", "KIMI_MODEL_API_KEY")
QWEN = chat("qwen", "qwen-coder", "qwen", "CheckedQwen", "qwen", "OPENAI_API_KEY")
GLM = chat("glm", "opencode-v2", "opencode", "CheckedOpenCodeV2", "z-ai", "OPENAI_API_KEY", disable_web=True)
OPEN_WEIGHTS = {p.here.name: p for p in (DEEPSEEK, KIMI, QWEN, GLM)}
PROFILES = {p.here.name: p for p in (CLAUDE, GEMINI, *OPEN_WEIGHTS.values())}
