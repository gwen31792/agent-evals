"""Read a restricted set of shell operations from ATIF. Never evaluate shell text."""

import posixpath
import re
import shlex
from dataclasses import dataclass, field, replace
from urllib.parse import quote, urlsplit

from experiments.questions import HOST, TOPLIST

APP = "/app"
ANSWER = "/app/answer.json"


def path_key(path, cwd=APP):
    """The trial uses POSIX paths even when the scorer runs on a different host."""
    if not path or not isinstance(path, str) or re.search(r"[$`*?\x00]", path):
        return None
    if not posixpath.isabs(path) and not cwd:
        return None
    return posixpath.normpath(posixpath.join(cwd or APP, path))


def site_url(url):
    if not isinstance(url, str) or not url.startswith("https://") or re.search(r"[\s$`]", url):
        return False
    try:
        return urlsplit(url).netloc == HOST
    except ValueError:
        return False


def append_query(url, fields):
    if not fields:
        return url
    return url + ("&" if "?" in url else "?") + "&".join(fields)


@dataclass(frozen=True)
class Request:
    url: str
    dest: str | None = None
    stdout: bool = True
    head: bool = False
    failed: bool = False
    timing_only: bool = False
    document_body: bool = False


@dataclass
class Shell:
    cwd: str | None = APP
    requests: list[Request] = field(default_factory=list)
    changed: set = field(default_factory=set)
    written: set = field(default_factory=set)
    reads: list = field(default_factory=list)
    moves: dict = field(default_factory=dict)
    run_python: bool = True
    directories: set = field(default_factory=set)
    header_files: set = field(default_factory=set)

    def change(self, path, *, written=True):
        key = path_key(path, self.cwd)
        if key:
            if key in self.changed:
                # Only the last producer of a filename in a command can feed a later read.
                self.requests = [replace(r, dest=None) if r.dest == key else r for r in self.requests]
            self.changed.add(key)
            self.moves.pop(key, None)
            if written:
                self.written.add(key)
        return key

    def move(self, src, dest):
        """Record the version transferred, not just a mention of the two paths."""
        source, target = path_key(src, self.cwd), path_key(dest, self.cwd)
        if source == target and source:
            return
        if not source or not target:
            self.change(src, written=False)
            self.change(dest)
            return
        origin = self.moves.get(source, source if source not in self.changed else None)
        transfers = [i for i, req in enumerate(self.requests) if req.dest == source]
        self.change(source, written=False)
        self.change(target)
        if origin:
            self.moves[target] = origin
        for i in transfers:
            self.requests[i] = replace(self.requests[i], dest=target)


def _unwrap(words):
    """Drop literal assignments and wrappers, not arbitrarily positioned command names."""
    while words:
        if re.match(r"^[A-Za-z_]\w*=", words[0]) or words[0] in ("env", "/usr/bin/env", "command", "exec"):
            words = words[1:]
        elif words[0] == "timeout" and len(words) > 1 and re.fullmatch(r"[\d.]+[smhd]?", words[1]):
            words = words[2:]
        else:
            break
    return words


def interpreter_prefix(prefix):
    """An interpreter name inside an echo argument is not a Python invocation."""
    tail = re.split(r"[;&|\n]", prefix)[-1]
    if not tail.strip():
        return True
    try:
        words = _unwrap(shlex.split(tail))
    except ValueError:
        return False
    return not words or (len(words) == 1 and words[0].startswith("/") and words[0].endswith("/"))


def _curl(args, output, info):
    """Parse one request. Unknown options, data sources or duplicate URLs are ambiguous."""
    urls, fields = [], []
    get = head = False
    dest = fmt = None
    it = iter(args)
    for token in it:
        opt, eq, value = token.partition("=")
        if opt in ("--url", "--output", "--write-out", "--data", "--data-raw", "--data-urlencode",
                   "--request", "--header", "--user-agent", "--max-time", "--connect-timeout",
                   "--retry", "--retry-delay", "--retry-max-time", "--dump-header", "--referer",
                   "--max-redirs", "--speed-limit", "--speed-time", "--keepalive-time",
                   "--limit-rate", "--expect100-timeout"):
            if not eq:
                value = next(it)
        elif token.startswith("-") and not token.startswith("--"):
            flags = token[1:]
            while flags and flags[0] in "qsSfLkiIgGv46":
                get |= flags[0] == "G"
                head |= flags[0] == "I"
                flags = flags[1:]
            if not flags:
                continue
            opt = "-" + flags[0]
            if opt not in ("-d", "-o", "-w", "-X", "-H", "-A", "-m", "-e", "-D"):
                return None
            value = flags[1:] or next(it)
        elif token == "--get":
            get = True
            continue
        elif token == "--head":
            head = True
            continue
        elif token in ("--silent", "--show-error", "--fail", "--fail-with-body", "--location",
                       "--compressed", "--include", "--insecure", "--no-progress-meter", "--globoff",
                       "--retry-all-errors", "--retry-connrefused", "--http1.1", "--http2",
                       "--no-keepalive", "--tcp-nodelay", "--disable", "--fail-early"):
            continue
        elif token.startswith("-"):
            return None
        else:
            urls.append(token)
            continue
        if opt == "--url":
            urls.append(value)
        elif opt in ("-o", "--output"):
            dest = value
        elif opt in ("-D", "--dump-header") and value != "-":
            info.header_files.add(info.change(value))
        elif opt in ("-w", "--write-out"):
            fmt = value
        elif opt in ("-X", "--request"):
            if value.upper() not in ("GET", "HEAD"):
                return None
            head |= value.upper() == "HEAD"
        elif opt in ("-d", "--data", "--data-raw", "--data-urlencode"):
            if not value or value.startswith("@") or re.search(r"[$`]", value):
                return None
            if opt == "--data-urlencode":
                key, sep, val = value.partition("=")
                if not sep or not key or "@" in key:
                    return None
                value = key + "=" + quote(val, safe="")
            fields.append(value)
    if len(urls) != 1 or (fields and not get):
        return None
    url = append_query(urls[0], fields)
    failed = False
    if fmt:
        # Match the actual -w template, not a three-digit number in the JSON.
        parts = re.split(r"%\{(?:http_code|response_code)\}", fmt.strip().replace("\\n", "\n").strip())
        if len(parts) == 2:

            def template(part):
                return (
                    re.escape(part).replace(r"%\{size_download\}", r"\d+").replace(r"%\{url_effective\}", r"\S*")
                )

            statuses = re.findall(
                "^" + template(parts[0]) + r"([1-5]\d\d|000)" + template(parts[1]) + r"[ \t]*$", output, re.M
            )
            failed = not statuses or any(not code.startswith("2") for code in statuses)
    return url, dest, head, failed


def _wget(args):
    urls, dest = [], None
    it = iter(args)
    for word in it:
        if word in ("-O", "--output-document"):
            dest = next(it)
        elif re.fullmatch(r"-[qS]*O.+", word):
            dest = word.split("O", 1)[1]
        elif word.startswith("--output-document="):
            dest = word.split("=", 1)[1]
        elif word in ("-q", "--quiet", "-S"):
            continue
        elif word.startswith("-"):
            return None
        else:
            urls.append(word)
    if len(urls) == 1:
        return urls[0], dest, False, False


def _condition(words, info, known):
    """Return a known shell status or None. No filesystem reads are performed."""
    if words in (["true"], [":"]):
        return True
    if words == ["false"]:
        return False
    if words[:1] == ["!"]:
        value = _condition(words[1:], info, known)
        return None if value is None else not value
    if words[:1] == ["["] and words[-1:] == ["]"]:
        words = ["test", *words[1:-1]]
    if words[:1] != ["test"]:
        return None
    if words[1:2] == ["!"]:
        return _condition(["!", "test", *words[2:]], info, known)
    if len(words) != 3:
        return None
    _, flag, name = words
    path = path_key(name, info.cwd)
    if not path or path in info.changed:
        return None
    if path in (APP, "/tmp", "/") and flag in ("-d", "-e", "-f"):
        return flag != "-f"
    if path in known:
        return {"-s": known[path] > 0, "-e": True, "-f": True, "-d": False}.get(flag)
    return None


def _passthrough(words):
    if not words:
        return False
    name, *args = words
    name = posixpath.basename(name)
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", name):
        return args in (["-m", "json.tool"], ["-m", "json.tool", "--no-ensure-ascii"])
    if name == "cat":
        return args in ([], ["-"])
    if name == "head":
        return not args or bool(re.fullmatch(r"-(?:n\s*)?[1-9]\d*(?: -)?", " ".join(args)))
    return False


def _pipeline(info, tokens, output, known):
    parts = [[]]
    redirect = None
    it = iter(tokens)
    for token in it:
        if token == "|":
            parts.append([])
        elif token in (">", ">>"):
            target = next(it)
            if parts[-1] and parts[-1][-1] == "2":
                parts[-1].pop()
                continue
            info.change(target)
            redirect = target if token == ">" else False
        else:
            parts[-1].append(token)
    first = _unwrap(parts[0])
    if not first:
        return
    if len(parts) == 1 and (first[0] in ("true", "false", ":", "!", "test", "[")):
        return _condition(first, info, known)
    tool, *args = first
    tool = posixpath.basename(tool)
    if (tool == "echo" and not args) or (tool == "printf" and args in (["\\n"], [""])):
        return True
    # Do not attribute the output of another command to a preceding request.
    # Literal whitespace and status-only commands above leave its body intact.
    if tool not in ("curl", "wget", "cd", "set") and info.requests:
        info.requests = [replace(r, stdout=False) for r in info.requests]
    if (tool in ("python", "python3") and len(args) == 3
            and args[:2] == ["-m", "json.tool"] and not args[2].startswith("-")):
        info.reads.append(("json.tool", args, path_key(args[2], info.cwd)))
        return
    if tool == "mkdir" and args[:1] == ["-p"] and all(path_key(a, info.cwd) for a in args[1:]):
        info.directories.update(path_key(a, info.cwd) for a in args[1:])
    if tool == "cd":
        info.cwd = path_key(args[0], info.cwd) if len(args) == 1 else None
        return True if info.cwd in (APP, "/tmp", "/") or info.cwd in info.directories else None
    if tool in ("cp", "mv"):
        paths = [w for w in args if not w.startswith("-")]
        if len(paths) >= 2:
            if tool == "mv" and len(paths) == 2:
                info.move(*paths)
            else:
                info.change(paths[-1])
            if tool == "mv" and len(paths) > 2:
                for path in paths[:-1]:
                    info.change(path, written=False)
        return
    if (
        tool in ("head", "tail", "cut", "grep")
        and args
        and not args[-1].startswith("-")
        and not (len(args) == 2 and args[0] in ("-n", "-c") and args[-1].isdigit())
    ):
        info.reads.append((tool, args, path_key(args[-1], info.cwd)))
    if tool in ("cat", "jq") and args:
        info.reads.append((tool, args, path_key(args[-1], info.cwd)))
    for part in parts:
        if part and part[0] == "tee":
            for name in part[1:]:
                if not name.startswith("-"):
                    info.change(name)
    if tool == "curl":
        spec = _curl(args, output, info)
    elif tool == "wget":
        spec = _wget(args)
    elif not args and site_url(first[0]):  # ATIF direct fetch with a bare URL
        spec = first[0], None, False, False
    else:
        if tool not in ("cat", "jq", "wc", "head", "tail", "ls", "stat", "grep", "sha256sum",
                        "echo", "printf", "set", "tee", "pwd", "true", "false"):
            for arg in args:
                if not arg.startswith("-"):
                    info.change(arg, written=False)
        return
    if not spec:
        # Curl can take several operands. A sole site URL after an already
        # consumed -o target has its own stdout, but cannot supply silent rows.
        if (
            tool == "curl"
            and "-o" in args
            and len(args) > 2
            and site_url(args[-1])
            and urlsplit(args[-1]).path != TOPLIST
            and len(parts) == 1
            and not any(site_url(a) for a in args[:-1])
            and len(args) > args.index("-o") + 2
            and re.search(r"(?m)^# .+", output)
        ):
            info.requests.append(Request(args[-1], document_body=True))
        # An unknown option must not erase an earlier, independently
        # corroborated request. This hint cannot establish a file or rows.
        candidates = [arg for arg in args if arg.startswith(("http://", "https://"))]
        if (tool == "curl" and len(candidates) == 1 and site_url(candidates[0])
                and len(parts) == 1 and redirect is None
                and not any(arg.startswith(("-o", "--output", "-I", "--head", "--config", "-K")) for arg in args)):
            info.requests.append(Request(candidates[0], stdout=False, timing_only=True))
        return
    url, dest, head, failed = spec
    stdout = dest in (None, "-")
    if not stdout:
        dest = info.change(dest)
    elif len(parts) == 1 and redirect is not None:
        dest, stdout = path_key(redirect, info.cwd), False
    elif len(parts) == 2 and parts[1][:1] == ["tee"] and len(parts[1]) == 2:
        dest = path_key(parts[1][1], info.cwd)
        stdout = redirect is None
    elif len(parts) > 1:
        dest = None
        stdout = redirect is None and (all(_passthrough(part) for part in parts[1:]) or
                  (len(parts) == 2 and parts[1][:1] == ["jq"]
                   and all(opt != "--null-input" and not re.match(r"^-\w*n", opt) for opt in parts[1][1:])))
    else:
        dest = None
    if site_url(url):
        info.requests.append(Request(url, dest, stdout, head, failed))


def inspect_shell(cmd, output="", cwd=APP, *, known_files=None):
    info = Shell(cwd)
    known = known_files or {}
    status, connector = None, None

    def enabled():
        if connector in ("&&", "||"):
            return None if status is None else status == (connector == "&&")
        return True

    pending, races = set(), set()
    last_transfer = False

    def consume(words, background=False):
        nonlocal status, last_transfer
        if not words:
            return
        run = enabled()
        if (
            run is None
            and connector == "&&"
            and not info.requests
            and words[0] in ("curl", "wget")
            and re.match(r"^(?:pwd|ls\s+[-\w/ .]+)\s*&&", cmd)
            and re.search(r"(?i)<html|^HTTP/|<!doctype|^link:", output, re.M)
        ):
            run = True
        if (
            run is None
            and connector == "&&"
            and info.requests
            and output.strip()
            and (last_transfer or words[0] in ("curl", "wget") and re.search(r"&&\s*echo\s", cmd))
            and words[0] in ("curl", "wget")
            and "||" not in cmd
            and not re.search(r"(?im)^(?:curl:|.*exit(?:ed with)? code:? [1-9])", output)
        ):
            # A following response is positive evidence of an executed chain.
            if re.search(r"(?i)list_date|matched_count|archive|http.\d [1-5]\d\d", output):
                run = True
        if (
            run is None
            and connector == "&&"
            and (words[0] in ("head", "cat", "wc")
                 or words[0] in ("python", "python3") and words[1:3] == ["-m", "json.tool"])
            and info.requests
            and output.strip()
            and "||" not in cmd
            and path_key(words[words.index("|") - 1] if "|" in words else words[-1], info.cwd) in info.changed
        ):
            # A subsequent read is corroborated independently by its content.
            run = True
        last_transfer = False
        if run is True:
            if words == ["wait"]:
                pending.clear()
                status = None
                return
            start = len(info.requests)
            status = _pipeline(info, words, output, known)
            last_transfer = len(info.requests) > start
            for request in info.requests[start:]:
                if request.dest in pending:
                    races.add(request.dest)
                if background and request.dest:
                    pending.add(request.dest)
        elif run is None:
            # A conditional change may invalidate an old binding, but cannot
            # establish that the new request ran or supplied the file.
            possible = Shell(info.cwd)
            possible_status = _pipeline(possible, words, output, known)
            for path in possible.changed:
                info.change(path, written=path in possible.written)
            status = (
                possible_status
                if possible_status is not None and possible_status == (connector == "||")
                else None
            )

    try:
        for line in cmd.replace("\\\n", "").splitlines():
            lexer = shlex.shlex(line, posix=True, punctuation_chars="|;&<>")
            lexer.whitespace_split = True
            words = []
            for token in lexer:
                if token in (";", "&&", "||", "&"):
                    consume(words, token == "&")
                    connector = token
                    words = []
                else:
                    words.append(token)
            if words:
                consume(words)
                connector = None
        # A file from an unjoined writer cannot be consumed deterministically.
        # A later wait joins the writers but cannot order racing replacements.
        unsafe = pending | races
        if unsafe:
            info.requests = [replace(r, dest=None) if r.dest in unsafe else r for r in info.requests]
        info.run_python = enabled() is True
        # A nonempty consumer response, not mere presence after &&, can
        # corroborate chained -s/-o downloads which themselves emit nothing.
        if (
            enabled() is None
            and last_transfer
            and connector == "&&"
            and output.strip()
            and info.requests
            and all(r.dest and not r.failed for r in info.requests)
            and re.search(r"(?m)^\s*(?:\{|\[|\d+\s+\d+|[\w -]+:|[\w.]+\s+\d+)", output)
            and not re.search(r"(?m)^(?:curl:|.*?: command not found)", output)
        ):
            info.run_python = True
    except (ValueError, StopIteration):
        return Shell(cwd, run_python=False)
    return info
