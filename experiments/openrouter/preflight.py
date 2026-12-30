"""Install one native CLI and prove tool delivery against the loopback fixture."""

import argparse
import asyncio

from experiments.native import check_installation
from .config import HOST
from .profiles import PROFILES


async def check(profile):
    job = profile.load_job()
    profile.prepare()
    await check_installation(job, profile.destination, HOST, profile.executable)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=PROFILES)
    asyncio.run(check(PROFILES[parser.parse_args().name]))
