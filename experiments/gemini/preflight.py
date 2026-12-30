"""Exercise the pinned Antigravity CLI installer without model credentials."""

import asyncio

from experiments.native import check_installation
from .prepare import DESTINATION, HARNESS, HOST, prepare


async def check():
    job = HARNESS.load_job()
    prepare()
    await check_installation(job, DESTINATION, HOST, HARNESS.executable)


if __name__ == "__main__":
    asyncio.run(check())
