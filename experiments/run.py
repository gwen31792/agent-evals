"""Select a single production-site native harness. Without a selection, only dry runs are allowed."""

import argparse

from experiments.questions import TASKS
from experiments.codex import run as codex
from experiments.openrouter.profiles import PROFILES

AGENTS = {"codex": codex, **PROFILES}


def run(name, *, live=False, smoke_only=False, task="t03"):
    if live and smoke_only:
        raise ValueError("select either --run or --smoke")
    return AGENTS[name].run(live=live, smoke_only=smoke_only, task=task)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    agents = list(AGENTS)
    parser.add_argument("--task", type=str.lower, choices=TASKS, default="t03")
    parser.add_argument("--agent", choices=agents)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="check one or all jobs without inference")
    mode.add_argument("--smoke", action="store_true", help="install and probe one CLI against local fixtures")
    mode.add_argument("--run", action="store_true", help="start ONE billable trial")
    args = parser.parse_args(argv)
    if not args.agent and not args.dry_run:
        parser.error("--run and --smoke require an explicit --agent")
    for name in ([args.agent] if args.agent else agents):
        print(f"{args.task.upper()} / {name}", flush=True)
        status = run(name, live=args.run, smoke_only=args.smoke, task=args.task)
        if status:
            return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
