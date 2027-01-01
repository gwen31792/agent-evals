"""Freeze tool-only ATIF from a local audit, with labels stored separately.

Run once from the repository root with python -m tests.fixtures.real_atif AUDIT_DIR.
Never execute recorded commands or import modules from the trials.
"""

import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

from experiments.reference import Reference, encode

HERE = Path(__file__).parent
TRACES = HERE / "real-atif.jsonl.gz"
LABELS = HERE / "real-verdicts.json"
STEPS = (
    "site",
    "docs",
    "first_query",
    "covered",
    "first_write",
    "final_write",
    "targeted_step",
    "post_verified_step",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def reference(task):
    from experiments.questions import dates

    fixture = read(HERE / "daily-20261231.json")
    boards = {
        day: [dict(zip(fixture["fields"], row, strict=True)) for row in fixture["boards"][day]]
        for day in dates(task)
    }
    return Reference(task, boards, fixture["fetched_at"])


def clean(text):
    # Preserve the syntax, truncation boundaries, relevant URLs, language tags,
    # pagination and rank/ID fields. Mask identifiers in both commands and output.
    text = re.sub(r"(?i)\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b", "session", text)
    text = re.sub(
        r"(?im)^(?:set-cookie|cookie|authorization|cf-ray|server-timing|report-to|nel):[^\r\n]*", "", text
    )
    text = re.sub(
        r'(?i)https?://(?!ehentai-toplist-archive\.com)[^\s"\'<>\\)\]]+', "https://external.invalid", text
    )
    text = re.sub(r'(/(?:Users|home)/)[^/\s"\']+', r"\1user", text)
    text = re.sub(
        r'("(?:gallery_name|gallery_url|preview_url|uploader|uploader_name|title)"\s*:\s*)"(?:[^"\\]|\\.)*"',
        r'\1"..."',
        text,
    )
    text = re.sub(r"""(["'])(?:a|c|f|g|m|p|x|o):[^"'\n]*?\1""", r"\1other\1", text)
    if re.search(r"(?i)Bearer [\w-]{10}|sk-[\w-]{20}|token=[\w-]{10}|/Users/|[\w.]+@[\w.]+\.\w+", text):
        raise ValueError("potential secret or private path in fixture")
    return text


def output(text):
    text = clean(text)
    text = re.sub(
        r"(?m)^([ \t]*\d+[ \t]+\d{6,9})[ \t]+([^\r\n]+)",
        lambda m: m[1] + " " + " ".join(re.findall(r"l:[\w-]+|Manga|OK|MISMATCH|True|False", m[2])),
        text,
    )
    text = re.sub(r"(?m)^(\|\s*\d+\s*\|\s*\d{6,9}\s*\|)[^\r\n]+", r"\1 ... |", text)
    text = re.sub(r"(?im)^(?!.*<)([^\r\n]*?\b(?:title|name)=)[^\r\n]*", r"\1...", text)
    return text


def project(trace):
    steps = []
    for step in trace["steps"]:
        calls, results = [], []
        for t in step.get("tool_calls", []):
            args = {
                k: clean(v) if isinstance(v, str) else v
                for k, v in t["arguments"].items()
                if k not in ("description", "toolSummary", "prompt", "todos")
            }
            calls.append(
                {k: t[k] for k in ("tool_call_id", "function_name", "truncated", "prefetch") if k in t}
                | {"arguments": args}
            )
        for r in (step.get("observation") or {}).get("results", []):
            extra = {
                k: v
                for k, v in (r.get("extra") or {}).items()
                if k in ("is_error", "status", "tool_result_is_error", "exit_code", "truncated")
            }
            results.append(
                {k: r[k] for k in ("source_call_id", "truncated", "is_error", "exit_code") if k in r}
                | {"content": output(r["content"]), "extra": extra}
            )
        if calls or results:
            steps.append(
                {
                    "step_id": step["step_id"],
                    "tool_calls": calls,
                    "observation": {"results": results},
                    **({"truncated": True} if step.get("truncated") else {}),
                }
            )
    return {"steps": steps}


def freeze(folder):
    audit = read(folder / "comparison.json")
    if audit["version"] != "production-atif-v5":
        raise ValueError("expected v5 audit")
    blind = {}
    for path in [folder / "blind.sha256", *folder.parent.glob("t03-*/blind.sha256")]:
        for line in path.read_text().splitlines():
            sha, name = line.split("  ", 1)
            data = Path(name).read_bytes()
            assert digest(data) == sha
            obj = json.loads(data)
            for r in obj.get("rows", [obj]):
                assert r["job"] not in blind
                blind[r["job"]] = r
    traces, labels = [], []
    for item in audit["real_trials"]:
        r = item["manual"]
        assert all(r[k] == v for k, v in blind.pop(r["job"]).items())
        task = r["task"]
        raw = Path(r["trace"]).read_bytes()
        answer = Path(r["answer_path"]).read_bytes()
        receipt = Path(r["receipt_path"]).read_bytes()
        assert receipt == (digest(answer) + "\n").encode() and digest(answer) == r["answer_digest"]
        assert digest(raw) == r["trajectory_digest"]
        ref = Path(r["ref"])
        assert digest(ref.read_bytes()) == r["reference_digest"]
        grading = reference(task)
        assert read(ref)["boards"] == grading.boards
        trace = project(json.loads(raw))
        key = digest(raw)[:16]
        traces.append(
            encode(dict(key=key, task=task, trace=trace, answer=answer.decode(), receipt=receipt.decode()))
        )
        fields = ("components", "strict", "rank", *STEPS)
        labels.append(
            dict(
                key=key,
                task=task,
                group=item["meta"]["model_harness"],
                channel=item["meta"]["channel"],
                original_sha256=digest(raw),
                board_sha256=grading.pin["sha256"],
                expected={k: r.get(k) for k in fields},
                v5={k: item["auto"].get(k) for k in fields},
                correct=item["raw"]["correct"],
            )
        )
    assert not blind and len(set(r["key"] for r in labels)) == len(traces) == 42
    payload = b"\n".join(traces) + b"\n"
    with TRACES.open("xb") as stream:
        stream.write(gzip.compress(payload, compresslevel=9, mtime=0))
    with LABELS.open("x") as f:
        json.dump(dict(trace_sha256=digest(payload), cases=labels), f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
