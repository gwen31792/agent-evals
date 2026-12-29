"""Grade one T03 submission against a frozen answer, without network or trace data."""

import argparse
import json
from pathlib import Path

EXPECTED = Path(__file__).with_name("expected.json")


def unique_keys(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("duplicate JSON key")
    return row


def read_rows(path: Path) -> list[dict[str, int]]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid_json") from exc

    if not isinstance(rows, list):
        raise ValueError("expected_array")
    ranks = set()
    galleries = set()
    previous = 0
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"rank", "gallery_id"}:
            raise ValueError("invalid_fields")
        rank, gallery = row["rank"], row["gallery_id"]
        # JSON true, 1 and 1.0 compare equal in Python.
        if type(rank) is not int or type(gallery) is not int:
            raise ValueError("invalid_integer")
        if rank < 1 or gallery < 1:
            raise ValueError("out_of_range")
        if rank in ranks or gallery in galleries:
            raise ValueError("duplicate")
        if rank < previous:
            raise ValueError("wrong_order")
        ranks.add(rank)
        galleries.add(gallery)
        previous = rank
    return rows


def evaluate(answer: Path, expected: Path = EXPECTED) -> dict[str, int | str]:
    # A broken reference or an I/O failure is a grading error, never an agent score.
    truth = read_rows(expected)
    if len(truth) > 10:
        raise ValueError("T03 reference has more than ten rows")
    try:
        submitted = read_rows(answer)
    except FileNotFoundError:
        return {"correct": 0, "reason": "missing_file"}
    except ValueError as exc:
        return {"correct": 0, "reason": str(exc)}

    if len(submitted) != len(truth):
        return {"correct": 0, "reason": "wrong_count"}
    for index, (actual, wanted) in enumerate(zip(submitted, truth)):
        for key in ("rank", "gallery_id"):
            if actual[key] != wanted[key]:
                return {"correct": 0, "reason": f"wrong_{key}", "index": index}
    return {"correct": 1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("answer", type=Path)
    parser.add_argument("--expected", type=Path, default=EXPECTED)
    args = parser.parse_args()
    try:
        print(json.dumps(evaluate(args.answer, args.expected)))
    except (OSError, ValueError) as exc:
        parser.error(f"grading failed: {exc}")
