"""Exercise the pinned Harbor installer in a fresh sandbox. No user credentials."""

import asyncio

from experiments import native
from .prepare import DESTINATION, HERE, HOST, prepare


def check_policies(plan):
    native.check_policies(plan, HOST)


async def check():
    import yaml
    from .run import check_scope

    config = yaml.safe_load((HERE / "job.yaml").read_text(encoding="utf-8"))
    check_scope(config)
    prepare()
    await native.check_installation(config, DESTINATION, HOST, "codex")


if __name__ == "__main__":
    asyncio.run(check())
