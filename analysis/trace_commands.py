"""Conservative normalization of tool arguments and literal shell structure.

Shell/JS/Python strings remain data. No command substitution or host file access.
All parts belong to the original ATIF decision, including sequential downloads.
"""

import ast
import json
import re
from urllib.parse import urlsplit

from .trace_shell import path_key, site_url

_JS_CALL = re.compile(
    r"""(?:\bcmd\s*:\s*|await\s+eval\(load\((?:'[^']*'|"[^"]*")\)\)\(\s*)"""
    r"""(?P<literal>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`)"""
    r"""[\s})\];.a-zA-Z_]*\Z""",
    re.S,
)
_HERE = re.compile(r"""(?m)(?:^|[;&]\s*)cat\s*>\s*([\w./-]+\.py)\s*<<\s*(['"])(\w+)\2\s*?\n""")
_RUN = re.compile(r"""^\s*python(?:3(?:\.\d+)?)?\s+(?:-I\s+)?([\w./-]+\.py)(?=\s*(?:$|[;\n]|&&))""")
_LOOP = re.compile(
    r"(?m)(?:^|(?<=;))\s*for\s+(\w+)\s+in\s+([\w. -]+);\s*do\s+(?:echo;\s*)?"
    r"((?:curl|wget)\s+[^;\n]+?)(?:;\s*(?:echo|wc|head|tail)\b[^;\n]*)*"
    r'(?:;\s*python3? -c "[^"]{1,4096}")?(?:;|(?<=&))\s*done\b'
)
_PY = re.compile(r"""\bpython(?:3(?:\.\d+)?)?\s+(?:-I\s+)?(?:-\s*)?<<\s*['"]?(\w+)['"]?[ \t]*\n""")
_CD = re.compile(r"""^\s*cd\s+([/\w.-]+)\s*(;|&&|\n)\s*""")
_MKDIR = re.compile(r"""^\s*mkdir\s+-p\s+([/\w. -]+?)\s*(;|&&|\n)\s*""")
_VAR = re.compile(r"""^\s*(\w+)=['"]?(https://[^'"\s;`$]+)['"]?\s*(?:;|&&|\n)\s*""")


def unwrap(name, args):
    if name == "tool_call":
        nested = args.get("arguments", {})
        if isinstance(nested, str):
            try:
                nested = json.loads(nested)
            except (ValueError, RecursionError):
                return name, {}
        return str(args.get("name", "")).lower(), nested if isinstance(nested, dict) else {}
    return name, args


def literal_command(text):
    """Accept a single literal cmd argument, not JavaScript interpolations."""
    if "await " not in text or len(text) > 65536:
        return None
    m = _JS_CALL.search(text)
    if not m:
        return None
    raw = m["literal"]
    if raw.startswith("`"):
        if "${" not in raw:
            return raw[1:-1].replace("\\n", "\n").replace("\\`", "`")
    else:
        try:
            node = ast.parse(raw, mode="eval").body
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
        except (SyntaxError, ValueError, RecursionError):
            pass
    return None


def inner_result(text):
    """Unwrap only a tool envelope, never the site's own JSON."""
    text = re.sub(r"(?m)^Output \(stdout and stderr combined\): ", "", text)
    head, marker, content = text.partition("Output:\n")
    candidate = content if marker and "Script completed" in head else text
    if candidate.lstrip().startswith("{") and '"exit_code"' in candidate:
        try:
            obj = json.loads(candidate)
        except (ValueError, RecursionError):
            return text, None
        if isinstance(obj.get("output"), str) and type(obj.get("exit_code")) is int:
            return obj["output"], obj["exit_code"]
    return text, None


def fetch_failed(url, text):
    """A tool envelope can report a redirect or HTTP failure despite an exit code of zero."""
    if not url:
        return False
    if re.search(r"(?im)^(?:Status:\s*(?!2\d\d)\d{3}\b|Failed to fetch URL)", text):
        return True
    declared = re.match(r"^URL:\s*(\S+)(?:\s+\(final: ([^)]*)\))?", text)
    if not declared:
        return False
    try:
        if not site_url(declared[1]) or urlsplit(declared[1]).path.rstrip("/") != urlsplit(url).path.rstrip("/"):
            return True
        final = declared[2]
        if final and not site_url(final):
            return True
        for u in (declared[1], final):
            if (
                u
                and urlsplit(url).query
                and (urlsplit(u).query != urlsplit(url).query or urlsplit(u).path != urlsplit(url).path)
            ):
                return True
    except ValueError:
        return True
    return False


def _substitute(text, key, value):
    # Don't substitute inside single-quoted strings. A literal quoted URL is
    # data, even if its query contains shell metacharacters.
    var = re.compile(r"\$(?:" + re.escape(key) + r"\b|\{" + re.escape(key) + r"\})")
    return re.sub(
        r"""'[^']*'|"[^"]*"|[^"']+""",
        lambda m: m[0] if m[0].startswith("'") else var.sub(lambda _: value, m[0]),
        text,
    )


def _loop(m):
    key, words, body = m.groups()
    values = words.split()
    if not 0 < len(values) <= 64 or len(values) * len(body) > 65536:
        return m[0]
    lines = [_substitute(body, key, v) for v in values]
    if body.rstrip().endswith("&") and not all(re.search(r"\s-o\s+", s) for s in lines):
        return m[0]
    return "\n".join(lines) + ("\n" if lines[-1].endswith("&") else "")


def prepare(cmd, cwd, directories, saved, step, ok):
    """Resolve proven paths, literal loops and create-then-run scripts."""
    if len(cmd) > 131072:
        return "", cwd
    cmd = re.sub(r"^\s*(?:date|set -e)\s*(?:;|\n|&&)\s*", "", cmd)
    while True:
        if m := _MKDIR.match(cmd):
            if not ok:
                break
            for part in m[1].split():
                if path := path_key(part, cwd):
                    directories.add(path)
        elif m := _CD.match(cmd):
            path = path_key(m[1], cwd)
            if path not in directories:
                break
            cwd = path
        elif m := _VAR.match(cmd):
            if not site_url(m[2]):
                break
            cmd = _substitute(cmd[m.end() :], m[1], m[2])
            continue
        else:
            break
        cmd = cmd[m.end() :]
    # Only literal loops whose background jobs are joined before consumption.
    cmd = re.sub(r"(?<!\S)2>&1(?=\s|$)", "", cmd)
    if "for " in cmd:

        def unroll(m):
            if "python" in m[0] and re.search(r"json\.dump\(|\bwrite\b|answer\.json|urlopen|requests\.", m[0]):
                return m[0]
            if m[3].rstrip().endswith("&") and not re.match(r"\s*;\s*wait\b", cmd[m.end() :]):
                return m[0]
            return _loop(m)

        cmd = _LOOP.sub(unroll, cmd)
        cmd = re.sub(r"&\n\s*;\s*wait\b", "&\nwait", cmd)
    # Split a complete Python -c inspection followed by an independent transfer.
    head = re.match(r"""^python3?\s+-c\s+(?:"[^"]*"|'[^']*')\s*\n(?=curl\s)""", cmd)
    if head and not re.search(r"json\.dump\(|write|urlopen|requests\.|answer\.json", head[0]):
        cmd = cmd[head.end() :]
    if m := _HERE.match(cmd):
        end = re.search(r"(?m)^" + re.escape(m[3]) + r"[ \t]*$", cmd[m.end() :])
        if end:
            program = cmd[m.end() : m.end() + end.start()]
            rest = cmd[m.end() + end.end() :].lstrip()
            run = _RUN.match(rest)
            if run and path_key(run[1], cwd) == path_key(m[1], cwd):
                cmd = "python3 - <<'SOURCE'\n" + program + "SOURCE\n" + rest[run.end() :]
    if m := _RUN.match(cmd):
        program = saved.get(path_key(m[1], cwd))
        if program and program[0] < step:
            cmd = "python3 - <<'SOURCE'\n" + program[1] + "\nSOURCE\n" + cmd[m.end() :]
    return cmd, cwd, directories


def _readonly(tail):
    """Only strip an output inspection, never a second potential producer."""
    tail = re.sub(r"^(?:\s|;|&&)+", "", tail)
    if not tail:
        return True
    if re.search(r"\$\(|`|>|\b(?:exec|eval|tee|mv|cp|rm)\b", tail):
        return False
    if match := re.search(r"\bpython(?:3)?\s+(?:-I\s+)?(?:-\s*)?(?:<<|-c\s)", tail):
        if not _readonly(tail[: match.start()].strip()):
            return False
        from .trace_source import _python

        parsed = _python(tail[match.start() :])
        if not parsed:
            return False
        try:
            tree = ast.parse(parsed[1])
        except (ValueError, SyntaxError, RecursionError):
            return False
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                if name == "open":
                    if (
                        node.keywords
                        or len(node.args) > 1
                        and not (isinstance(node.args[1], ast.Constant) and node.args[1].value == "r")
                    ):
                        return False
                elif not name.endswith(".keys") and name not in (
                    "print",
                    "json.load",
                    "isinstance",
                    "len",
                    "int",
                    "set",
                    "type",
                    "all",
                    "sorted",
                    "list",
                    "dict",
                ):
                    return False
        return True
    return all(
        re.fullmatch(r"(?:cat|echo|wc|python3? -m json\.tool)\s+[^;&|<>\n]*", part.strip())
        for part in re.split(r";|\n|&&", tail)
        if part.strip()
    )


def split_program(cmd):
    """Remove a read-only suffix but retain one analyzable program and its prefix."""
    if m := _PY.search(cmd):
        end = re.search(r"(?m)^" + re.escape(m[1]) + r"[ \t]*$", cmd[m.end() :])
        if end:
            stop = m.end() + end.end()
            if _readonly(cmd[stop:]):
                return cmd[:stop]
    # A shell -c argument may contain newlines. Only strip a trailing cat
    # following a matching closing quote, not a line in the program.
    if re.search(r"\bpython(?:3)?\s+(?:-I\s+)?-c\s+", cmd):
        return re.sub(r"""(?<=['"])\s*&&\s*cat\s+[\w/.-]+\s*$""", "", cmd)
    return cmd
