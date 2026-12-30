"""Deterministic, round-specific T03 data, isolated from the fixed calibration task."""

import json
import random
import re
from dataclasses import dataclass

from experiments.pilot.archive import Archive, digest, encode


@dataclass(frozen=True)
class Snapshot:
    seed: str
    raw: bytes
    truth: bytes

    @property
    def pin(self):
        return {"seed": self.seed, "sha256": digest(self.raw), "truth_sha256": digest(self.truth)}

    def task_path(self, base):
        return f"private/rounds/{self.seed}/{digest(self.raw)}/" + base.removeprefix("private/")

    def archive(self):
        return Archive(self.raw)


def generate(seed):
    if not isinstance(seed, str) or not re.fullmatch(r"v1-[0-9a-f]{16}", seed):
        raise ValueError("invalid T03 sample seed")
    rng = random.Random(seed)
    # Gaps, unrelated identifiers and multiple pages. No complete answer on the homepage.
    ranks = sorted(rng.sample(range(1, 101), 64))
    ids = rng.sample(range(100000, 10000000), len(ranks))
    front = rng.randint(3, 7)
    zh = set(rng.sample(range(20), front) + rng.sample(range(20, 64), rng.randint(10, 17)))
    rows = [{"rank": rank, "gallery_id": ids[i],
             "tags": ["l:chinese" if i in zh else rng.choice(("l:japanese", "l:english", "l:korean"))]}
            for i, rank in enumerate(ranks)]
    # Compute the answer from the sorted population, independently of the HTTP implementation.
    expected = [{"rank": ranks[i], "gallery_id": ids[i]} for i in sorted(zh)[:10]]
    rng.shuffle(rows)
    raw = encode({"list_date": "2026-12-01", "period_type": "day", "items": rows})
    return Snapshot(seed, raw, encode(expected))


def rounds(seed, count):
    rng = random.Random(f"T03/P0/{seed}")
    return [generate(f"v1-{rng.getrandbits(64):016x}").pin for _ in range(count)]


def from_pin(pin):
    sample = generate(pin["seed"])
    if pin != sample.pin:
        raise ValueError("T03 snapshot or reference changed")
    return sample


def for_task(path, base):
    """Resolve only canonical generated paths or the original checked-in task."""
    if path == base:
        return None
    if not path.startswith("private/rounds/"):
        raise ValueError("unexpected T03 task path")
    sample = generate(path.split("/")[2])
    if path != sample.task_path(base):
        raise ValueError("unexpected T03 task snapshot")
    return sample


def prepare_config(config, pin, root):
    """Stage an immutable task and change only the validated Job's task location."""
    import yaml
    from experiments import native
    from experiments.pilot import prepare as pilot

    sample = from_pin(pin)
    base, = config["tasks"]
    agent, = config["agents"]
    host, = agent["extra_allowed_hosts"]
    dest = root / sample.task_path(base["path"])

    def build(directory):
        original = native.stage(directory, host=host)
        replacement = pilot.check_snapshot(sample.raw, json.loads(sample.truth))
        (directory / "environment/archive/toplist.json").write_bytes(sample.raw)
        (directory / "tests/expected.json").write_bytes(sample.truth)
        path = directory / "task.toml"
        path.write_text(pilot.replace_once(path.read_text(), original, replacement), encoding="utf-8")
        return replacement

    pilot.prepare(dest, build=build)
    job = config | {"tasks": [{"path": dest.relative_to(root).as_posix()}]}
    text = yaml.safe_dump(job, sort_keys=False)
    target = dest.parent / (digest(text.encode()) + ".yaml")
    if target.is_symlink():
        raise ValueError("unexpected config symlink")
    if not target.exists():
        with target.open("x", encoding="utf-8") as stream:
            stream.write(text)
    if target.read_text(encoding="utf-8") != text:
        raise ValueError("generated config changed")
    return target
