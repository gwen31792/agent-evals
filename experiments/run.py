"""Select a single T03 native harness. Without a selection, only dry runs are allowed."""

import argparse

from experiments.claude import run as claude
from experiments.codex import run as codex
from experiments.gemini import run as gemini

AGENTS = {"codex": codex, "claude": claude, "gemini": gemini}


def run(name, *, live=False, smoke_only=False):
    if live and smoke_only:
        raise ValueError("select either --run or --smoke")
    return AGENTS[name].run(live=live, smoke_only=smoke_only)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    agents = list(AGENTS)
    parser.add_argument("--agent", choices=agents)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="check one or all jobs without inference")
    mode.add_argument("--smoke", action="store_true", help="install and probe one CLI against local fixtures")
    mode.add_argument("--run", action="store_true", help="start ONE billable trial")
    args = parser.parse_args(argv)
    if not args.agent and not args.dry_run:
        parser.error("--run and --smoke require an explicit --agent")
    for name in ([args.agent] if args.agent else agents):
        print(f"T03 / {name}", flush=True)
        status = run(name, live=args.run, smoke_only=args.smoke)
        if status:
            return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
