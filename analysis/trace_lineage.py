"""Static provenance for scripts that print projections, page counts or file reads.

Values are bounded literal request parameters or *origins*, never live responses.
Only explicitly modelled operators propagate an origin. Unknown branches cannot
supply requests or writes. No importing, evaluating, or running transcript code.
"""

import ast
import re
from dataclasses import dataclass, field, replace
from urllib.parse import quote, urlencode

from .trace_conditions import field_name
from .trace_pages import query, reconstruct
from .trace_shell import ANSWER, Shell, _curl, path_key, site_url
from .trace_source import _call, _generated_rows, _projection, _python


@dataclass(frozen=True)
class Value:
    kind: str
    origins: frozenset
    columns: tuple = ()

    def as_kind(self, kind):
        return replace(self, kind=kind)


def origins(val):
    return val.origins if isinstance(val, Value) else frozenset()


def union(values):
    return frozenset().union(*(origins(x) for x in values))


def is_kind(v, *kinds):
    return isinstance(v, Value) and v.kind in kinds


def ref(kind, name):
    return Value("stream", frozenset([(kind, name)]))


@dataclass
class Evidence:
    urls: list = field(default_factory=list)
    consumed: set = field(default_factory=set)
    projected: set = field(default_factory=set)
    written: set = field(default_factory=set)
    stored: dict = field(default_factory=dict)
    compared: set = field(default_factory=set)
    writes: int = 0
    paged: set = field(default_factory=set)
    validated: list = field(default_factory=list)
    before_write: set = field(default_factory=set)
    empty: set = field(default_factory=set)
    counts: set = field(default_factory=set)
    totals: set = field(default_factory=set)


UNKNOWN = object()
STOP = object()
BREAK = object()
ROW = ("rows", "projection")


class Lineage:
    """Follow literals along bounded control flow; visit data loops symbolically."""

    def __init__(self, boards, cwd, output):
        self.boards = boards
        self.cwd = cwd
        self.output = output
        self.env = {}
        self.files = {}
        self.functions = {}
        self.active = set()
        self.e = Evidence()
        self.budget = 24000
        self.guards = frozenset()
        self.reading_rows = False

    def tick(self):
        self.budget -= 1
        if self.budget < 0:
            raise ValueError("analysis budget exceeded")

    def bind(self, var, val):
        if isinstance(var, ast.Name):
            self.functions.pop(var.id, None)
            self.env[var.id] = val
        elif isinstance(var, (ast.Tuple, ast.List)):
            if is_kind(val, "row"):
                val = [Value(key, val.origins) for key in val.columns]
            if not isinstance(val, (tuple, list)) or len(val) != len(var.elts):
                val = [UNKNOWN] * len(var.elts)
            for target, item in zip(var.elts, val):
                self.bind(target, item)
        elif isinstance(var, ast.Subscript) and isinstance(var.value, ast.Name):
            key, obj = self.value(var.slice), self.value(var.value)
            if isinstance(obj, dict) and type(key) in (str, int):
                obj[key] = val
            elif is_kind(key, "gallery_id") and (
                is_kind(val, "row", "rank") or isinstance(val, dict) and is_kind(val.get("rank"), "rank")
            ):
                self.env[var.value.id] = Value("index", union([key, val, obj]))
            else:
                self.env[var.value.id] = UNKNOWN

    def fetched(self, url):
        if len(self.e.urls) >= 128:
            raise ValueError("too many request origins")
        if self.reading_rows or not site_url(url) or len(url) > 8192:
            return UNKNOWN
        self.e.urls.append(url)
        return ref("url", url)

    def next_url(self, val):
        if len(val.origins) == 1:
            kind, url = next(iter(val.origins))
            if kind == "url":
                page = reconstruct(url, self.boards, extended=True)
                if page:
                    self.e.paged.add(url)
                    return page.next_url
                params = query(url)
                if params and params.get("list_date") in self.boards:
                    day = re.escape(params["list_date"])
                    if re.search(
                        rf"(?im)^{day}[^\n]{{0,150}}(?:matches|matched_count|items)\s*[:=]\s*0\b", self.output
                    ):
                        self.e.empty.add(("url", url))
                        self.e.paged.add(url)
                        return None
        return UNKNOWN

    def sub(self, val, key):
        if type(key) is int and isinstance(val, (tuple, list, str, range)):
            return val[key] if -len(val) <= key < len(val) else UNKNOWN
        if isinstance(val, dict) and type(key) in (int, str):
            return val.get(key, UNKNOWN)
        if is_kind(val, "page"):
            if key == "items":
                return val.as_kind("rows")
            if key == "next":
                return self.next_url(val)
        if is_kind(val, "index") and is_kind(key, "gallery_id"):
            return Value("rank" if val.columns == ("rank",) else "row", union([val, key]))
        if is_kind(val, "row"):
            if type(key) is int and -len(val.columns) <= key < len(val.columns):
                key = val.columns[key]
            if isinstance(key, str) and val.columns and isinstance(val.columns[0], tuple):
                return dict(val.columns).get(key, UNKNOWN)
            if key in ("rank", "gallery_id", "tags", "tags_zh", "gallery_type"):
                return val.as_kind(key)
        return UNKNOWN

    def entry(self, v):
        if is_kind(v, *ROW):
            return v.as_kind("row")
        if is_kind(v, "index", "ids"):
            return v.as_kind("gallery_id")
        return UNKNOWN

    def join(self, a, b):
        if a == [] and is_kind(b, *ROW):
            return b
        if is_kind(a, *ROW) and is_kind(b, *ROW):
            return Value("rows", union([a, b]), a.columns if a.columns == b.columns else ())
        if is_kind(a, "ids", "index") and is_kind(b, "ids", "index"):
            return Value("ids", union([a, b]))
        return UNKNOWN

    def dependencies(self, node):
        """Only a candidate-ID lookup can introduce another row collection."""
        if isinstance(node, ast.BoolOp):
            # A positive language check may gate an ID test. The earlier page
            # is consulted only if there is a candidate with that language.
            first = node.values[0]
            if (
                isinstance(node.op, ast.And)
                and len(node.values) == 2
                and isinstance(first, ast.Compare)
                and len(first.ops) == 1
                and isinstance(first.ops[0], ast.In)
            ):
                condition = self.value(first.left)
                tags = self.value(first.comparators[0])
                if is_kind(tags, "tags") and isinstance(condition, str) and condition.startswith("l:"):
                    for kind, where in origins(tags):
                        url = where if kind == "url" else self.files.get(where)
                        page = reconstruct(url, self.boards, extended=True) if url else None
                        if (
                            page
                            and query(url).get("view") == "full"
                            and any(
                                (page.date, r["rank"], r["gallery_id"]) in page.rows and condition in r["tags"]
                                for r in self.boards[page.date]
                            )
                        ):
                            return self.dependencies(node.values[1])
            return self.dependencies(first)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            if isinstance(node.ops[0], (ast.In, ast.NotIn)):
                key, bag = self.value(node.left), self.value(node.comparators[0])
                if is_kind(key, "gallery_id") and is_kind(bag, "ids", "index"):
                    return origins(bag)
        if _call(node) == "all" and node.args and isinstance(node.args[0], ast.GeneratorExp):
            return origins(self.comprehension(node.args[0], check=True))
        return frozenset()

    def projected(self, val):
        if isinstance(val, dict) and "rank" in val and "gallery_id" in val:
            if not all(is_kind(val[k], k) for k in ("rank", "gallery_id")):
                return UNKNOWN
            if origins(val["rank"]) != origins(val["gallery_id"]):
                return UNKNOWN
            return val["rank"].as_kind("row")
        if isinstance(val, dict) and is_kind(val.get("gallery_id"), "gallery_id"):
            # A candidate record may carry other named ranks until the final projection.
            ranks = [v for v in val.values() if is_kind(v, "rank")]
            ranks += [x for v in val.values() if isinstance(v, list) for x in v if is_kind(x, "rank")]
            if ranks:
                return Value("row", origins(val["gallery_id"]) | union(ranks), tuple(val.items()))
        if isinstance(val, tuple):
            cols = tuple(v.kind if isinstance(v, Value) else None for v in val)
            if "rank" in cols and "gallery_id" in cols:
                return Value("row", union(val), cols)
        return val

    def comprehension(self, node, check=False):
        if len(node.generators) != 1:
            return UNKNOWN
        (gen,) = node.generators
        seq = self.value(gen.iter)
        env = self.env
        self.env = self.env.copy()
        try:
            if isinstance(seq, (list, tuple, range, str)) and len(seq) <= 128:
                if gen.ifs or isinstance(node, ast.DictComp) and not isinstance(gen.target, ast.Name):
                    return UNKNOWN
                result = [] if not isinstance(node, ast.DictComp) else {}
                for v in seq:
                    self.bind(gen.target, v)
                    if check:
                        result.append(Value("guard", self.dependencies(node.elt)))
                    elif isinstance(result, dict):
                        key = self.value(node.key)
                        if type(key) not in (int, str):
                            return UNKNOWN
                        result[key] = self.value(node.value)
                    else:
                        result.append(self.value(node.elt))
                if check:
                    return Value("guard", union(result))
                return result
            entry = self.entry(seq)
            if entry is UNKNOWN or any(isinstance(n, ast.Constant) and not n.value for n in gen.ifs):
                return UNKNOWN
            self.bind(gen.target, entry)
            inputs = origins(seq) | (self.dependencies(gen.ifs[0]) if gen.ifs else frozenset())
            if isinstance(node, ast.DictComp):
                key, val = self.value(node.key), self.value(node.value)
                if is_kind(key, "gallery_id") and is_kind(val, "row", "rank"):
                    return Value("index", inputs, ("rank",) if is_kind(val, "rank") else ())
                return UNKNOWN
            if isinstance(gen.target, ast.Name) and _projection(node.elt, gen.target.id):
                return Value("projection", inputs, entry.columns)
            val = self.projected(self.value(node.elt))
            if is_kind(val, "row"):
                return Value("projection", inputs | origins(val), val.columns)
            if is_kind(val, "gallery_id"):
                return Value("ids", inputs)
            return UNKNOWN
        finally:
            self.env = env

    def value(self, node):
        self.tick()
        if isinstance(node, ast.Name):
            return self.env.get(node.id, UNKNOWN)
        if isinstance(node, ast.Constant) and type(node.value) in (str, int, bool, type(None)):
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [self.value(x) for x in node.elts]
            return tuple(values) if isinstance(node, ast.Tuple) else values
        if isinstance(node, ast.Dict):
            if any(key is None for key in node.keys):
                return UNKNOWN
            return {self.value(k): self.value(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.BinOp):
            a, b = self.value(node.left), self.value(node.right)
            if isinstance(node.op, ast.Add):
                if type(a) is type(b) and type(a) in (str, int):
                    if type(a) is int or len(a) + len(b) <= 8192:
                        return a + b
                return self.join(a, b)
            if (
                isinstance(node.op, (ast.BitAnd, ast.Sub))
                and is_kind(a, "ids", "index")
                and is_kind(b, "ids", "index")
            ):
                return self.join(a, b)
        if isinstance(node, ast.JoinedStr):
            parts = []
            for part in node.values:
                if isinstance(part, ast.Constant):
                    parts.append(part.value)
                else:
                    v = self.value(part.value)
                    spec = self.value(part.format_spec) if part.format_spec else ""
                    if type(v) not in (str, int) or spec not in ("", "d", "02d", "03d", "04d"):
                        return UNKNOWN
                    parts.append(format(v, spec))
            return "".join(parts) if sum(map(len, parts)) <= 8192 else UNKNOWN
        if isinstance(node, ast.IfExp):
            flag = self.test(node.test)
            if flag is UNKNOWN:
                return UNKNOWN
            return self.value(node.body if flag else node.orelse)
        if isinstance(node, ast.Subscript):
            seq = self.value(node.value)
            if isinstance(node.slice, ast.Slice):
                sl = node.slice
                end = self.value(sl.upper) if sl.upper else None
                if sl.lower or sl.step or (end is not None and (type(end) is not int or end <= 0)):
                    return UNKNOWN
                if isinstance(seq, (list, tuple, str)):
                    return seq[:end]
                # A raw response slice must be bounded by the primary page analysis.
                if is_kind(seq, "projection"):
                    return seq
                return UNKNOWN
            return self.sub(seq, self.value(node.slice))
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return self.comprehension(node)
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.Attribute) and node.attr in ("stdout", "text", "content"):
            v = self.value(node.value)
            if is_kind(v, "stream"):
                return v
        return UNKNOWN

    def function(self, fn, args, kw):
        if fn in self.active or len(self.active) >= 8:
            return UNKNOWN
        params = [v.arg for v in fn.args.args]
        scope = {k: self.value(v) for k, v in zip(reversed(params), reversed(fn.args.defaults))}
        scope.update(zip(params, args))
        scope.update(kw)
        env = self.env
        self.env = env | scope
        self.active.add(fn)
        try:
            if isinstance(fn, ast.Lambda):
                return self.value(fn.body)
            return self.block(fn.body)
        finally:
            self.active.remove(fn)
            self.env = env

    def call(self, node):
        name = _call(node)
        args = [self.value(n.value if isinstance(n, ast.Starred) else n) for n in node.args]
        kw = {x.arg: self.value(x.value) for x in node.keywords}
        v = args[0] if args else UNKNOWN
        if name in self.functions:
            return self.function(self.functions[name], args, kw)
        if name in ("urllib.request.Request", "Request"):
            return v if set(kw) <= {"headers", "method"} and kw.get("method", "GET") == "GET" else UNKNOWN
        if name in ("urlopen", "urllib.request.urlopen", "requests.get", "httpx.get"):
            if len(args) != 1 or not set(kw) <= {"timeout", "headers", "params"}:
                return UNKNOWN
            if "params" in kw and isinstance(v, str):
                v += "?" + urlencode(kw["params"])
            return self.fetched(v)
        if name in ("subprocess.run", "subprocess.check_output") and isinstance(v, list) and v[:1] == ["curl"]:
            if all(isinstance(i, str) for i in v) and not kw.get("shell"):

                spec = _curl(v[1:], "", Shell())
                if spec and not any(spec[1:]):
                    return self.fetched(spec[0])
        if name in ("open", "Path", "pathlib.Path") and (p := path_key(v, self.cwd)):
            return ref("file", p)
        if name in ("json.load", "json.loads"):
            if ast.unparse(node.args[0]) == "sys.stdin":
                v = ref("pipe", "")
            if is_kind(v, "stream"):
                if ("file", ANSWER) in v.origins:
                    return v.as_kind("answer")
                self.e.consumed.update(v.origins)
                return v.as_kind("page")
        if name == "json.dumps":
            return self.projected(v)
        if name in ("dict", "list", "sorted", "tuple", "set", "int", "str"):
            if name == "dict":
                return kw or (dict(v) if isinstance(v, dict) else {})
            if not args and name == "list":
                return []
            if name == "set" and is_kind(v, "index", "ids"):
                return v.as_kind("ids")
            if name == "str" and type(v) in (int, str):
                return str(v)
            if is_kind(v, *ROW, "rank", "gallery_id", "ids") or isinstance(v, (str, list, tuple)):
                return v
        if name == "sum" and isinstance(v, list) and v and all(is_kind(x, *ROW) for x in v):
            return Value("rows", union(v))
        if name == "range" and all(type(x) is int for x in args):
            seq = range(*args)
            return seq if len(seq) <= 4096 else UNKNOWN
        if (
            name == "set.intersection"
            and isinstance(v, list)
            and v
            and all(is_kind(x, "ids", "index") for x in v)
        ):
            return Value("ids", union(v))
        if name in ("urlencode", "urllib.parse.urlencode") and isinstance(v, dict):
            if all(isinstance(x, str) and type(y) in (str, int) for x, y in v.items()):
                return urlencode(v)
        if name in ("urllib.parse.quote", "quote") and type(v) is str:
            return quote(v, safe=kw.get("safe", "/"))
        if not isinstance(node.func, ast.Attribute):
            return UNKNOWN
        obj = self.value(node.func.value)
        attr = node.func.attr
        if attr in ("read", "decode", "read_text") and is_kind(obj, "stream"):
            return obj
        if attr == "json" and is_kind(obj, "stream"):
            self.e.consumed.update(obj.origins)
            return obj.as_kind("page")
        if (
            attr == "format"
            and type(obj) is str
            and len(args) == 1
            and type(v) in (str, int)
            and obj.count("{}") == 1
        ):
            return obj.replace("{}", str(v))
        if attr == "join" and type(obj) is str and isinstance(v, list) and all(type(i) is str for i in v):
            return obj.join(v) if sum(map(len, v)) + len(obj) * len(v) <= 8192 else UNKNOWN
        if attr == "get":
            return self.sub(obj, v)
        if attr == "keys" and is_kind(obj, "index"):
            return obj.as_kind("ids")
        if attr == "values" and isinstance(obj, dict):
            return list(obj.values())
        return UNKNOWN

    def compared(self, test):
        if not isinstance(test, ast.Compare) or len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
            return set()
        a, b = self.value(test.left), self.value(test.comparators[0])
        if is_kind(a, "answer"):
            a, b = b, a
        return set(origins(a)) if is_kind(b, "answer") and is_kind(a, *ROW) else set()

    def statement_call(self, node):
        name = _call(node)
        if name == "print":
            for arg in node.args:
                for n in ast.walk(arg):
                    if (
                        isinstance(n, ast.Subscript)
                        and isinstance(n.slice, ast.Constant)
                        and n.slice.value == "matched_count"
                    ):
                        if isinstance(n.value, ast.Name):
                            self.e.totals.update(origins(self.env.get(n.value.id)))
                    if _call(n) == "len" and len(n.args) == 1:
                        item = n.args[0]
                        if isinstance(item, ast.Name):
                            self.e.counts.update(origins(self.env.get(item.id)))
                        elif isinstance(item, ast.Subscript) and isinstance(item.value, ast.Name):
                            self.e.counts.update(origins(self.env.get(item.value.id)))
                        elif _call(item).endswith(".get") and isinstance(item.func.value, ast.Name):
                            self.e.counts.update(origins(self.env.get(item.func.value.id)))
            vals = [self.value(a) for a in node.args]
            for v in vals:
                if is_kind(v, "row", *ROW):
                    self.e.projected.update(v.origins)
            if any(is_kind(v, "rank") for v in vals) and any(is_kind(v, "gallery_id") for v in vals):
                self.e.projected.update(union(v for v in vals if is_kind(v, "rank", "gallery_id")))
            if len(vals) == 2 and isinstance(vals[0], str) and re.search(r"(?:equal|match)", vals[0], re.I):
                label = vals[0].strip()
                markers = [s.strip() for s in self.output.splitlines() if s.strip().startswith(label)]
                if markers == [label + " True"]:
                    self.e.compared.update(self.compared(node.args[1]))
        elif name == "json.dump":
            val, dest = self.value(node.args[0]), self.value(node.args[1])
            if not is_kind(dest, "stream") or len(dest.origins) != 1:
                return
            kind, path = next(iter(dest.origins))
            if kind != "file":
                return
            if path == ANSWER:
                self.e.writes += 1
                self.e.before_write = self.e.consumed.copy()
                self.e.written = set(origins(val)) if is_kind(val, *ROW) else set()
            elif isinstance(val, dict):
                items = val.get("items")
                if is_kind(items, *ROW):
                    self.e.stored[path] = items.origins
        elif name.endswith((".append", ".extend")):
            target = node.func.value
            old = self.value(target)
            item = self.projected(self.value(node.args[0]))
            if name.endswith(".extend"):
                self.bind(target, self.join(old, item))
            elif is_kind(item, "row") and (old == [] or is_kind(old, *ROW)):
                self.bind(target, Value("projection", origins(old) | item.origins | self.guards, item.columns))
            elif isinstance(old, list) and len(old) < 128:
                old.append(item)
            else:
                self.bind(target, UNKNOWN)
        elif name.endswith((".clear", ".pop", ".remove", ".reverse", ".insert", ".update", ".discard")):
            if origins(self.value(node.func.value)):
                raise ValueError("row mutation")
        elif (
            name.endswith(".sort")
            or name.endswith(".write")
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "\n"
        ):
            return
        else:
            self.value(node)

    def test(self, expr):
        if _call(expr) == "isinstance" and len(expr.args) == 2:
            subject = expr.args[0]
            if (
                _call(subject).endswith(".get")
                and subject.args
                and self.value(subject.args[0]) == "links"
                and is_kind(self.value(subject.func.value), "page")
            ):
                return False  # The API supplies next at the top level.
        if isinstance(expr, ast.BoolOp):
            for child in expr.values:
                value = self.test(child)
                if value is UNKNOWN or value == isinstance(expr.op, ast.Or):
                    return value
            return value
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            x = self.test(expr.operand)
            return UNKNOWN if x is UNKNOWN else not x
        if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
            a, b = self.value(expr.left), self.value(expr.comparators[0])
            if type(a) in (str, int, bool, type(None)) and type(b) in (str, int, bool, type(None)):
                if isinstance(expr.ops[0], (ast.Eq, ast.Is)):
                    return a == b
                if isinstance(expr.ops[0], (ast.NotEq, ast.IsNot)):
                    return a != b
            return UNKNOWN
        x = self.value(expr)
        if is_kind(x, "rows") and len(x.origins) == 1:
            kind, url = next(iter(x.origins))
            if kind == "url" and url in self.e.paged:
                page = reconstruct(url, self.boards, extended=True)
                if page:
                    return bool(page.rows)
        return bool(x) if type(x) in (str, int, bool, type(None)) else UNKNOWN

    def validate_length(self, test):
        """Recognize executed, non-optimized rank and cardinality assertions."""
        if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
            for expr in test.values:
                self.validate_length(expr)
            return
        if not isinstance(test, ast.Compare) or not all(isinstance(op, ast.Eq) for op in test.ops):
            return
        terms = [test.left, *test.comparators]
        for left, right in zip(terms, terms[1:]):
            if (
                _call(left) == "len"
                and len(left.args) == 1
                and isinstance(right, ast.Subscript)
                and isinstance(right.slice, ast.Constant)
                and right.slice.value == "archived_count"
            ):
                rows = self.value(left.args[0])
                if is_kind(rows, "rows") and origins(rows) == origins(self.value(right.value)):
                    self.e.validated.append((rows.origins, "archive"))
            if (
                isinstance(left, ast.ListComp)
                and len(left.generators) == 1
                and _call(right) == "list"
                and len(right.args) == 1
                and _call(right.args[0]) == "range"
            ):
                gen = left.generators[0]
                if (
                    not isinstance(gen.target, ast.Name)
                    or gen.ifs
                    or field_name(left.elt, gen.target.id) != "rank"
                ):
                    continue
                rows = self.value(gen.iter)
                ranks = self.value(right.args[0])
                if is_kind(rows, "rows") and isinstance(ranks, range):
                    self.e.validated.append((rows.origins, ranks))

    def block(self, stmts):
        for stmt in stmts:
            self.tick()
            if isinstance(stmt, (ast.Try, ast.TryStar, ast.AsyncFor, ast.AsyncWith, ast.Match, ast.ClassDef)):
                return STOP
            if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.Pass)):
                continue
            if isinstance(stmt, ast.FunctionDef) and not stmt.decorator_list:
                self.functions[stmt.name] = stmt
            elif isinstance(stmt, ast.Assign):
                if isinstance(stmt.value, ast.Lambda) and isinstance(stmt.targets[0], ast.Name):
                    self.functions[stmt.targets[0].id] = stmt.value
                    continue
                v = self.value(stmt.value)
                for target in stmt.targets:
                    self.bind(target, v)
            elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.op, ast.Add):
                a, b = self.value(stmt.target), self.value(stmt.value)
                v = self.join(a, b)
                if type(a) is type(b) and type(a) in (int, str):
                    v = a + b if type(a) is int or len(a) + len(b) <= 8192 else UNKNOWN
                self.bind(stmt.target, v)
            elif isinstance(stmt, ast.With):
                for item in stmt.items:
                    self.bind(item.optional_vars, self.value(item.context_expr))
                result = self.block(stmt.body)
                if result is not None:
                    return result
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                self.statement_call(stmt.value)
            elif isinstance(stmt, ast.Assert):
                self.validate_length(stmt.test)
                if isinstance(stmt.test, ast.Constant) and not stmt.test.value:
                    return STOP
                if any(isinstance(v, ast.Call) and _call(v) in self.functions for v in ast.walk(stmt.test)):
                    raise ValueError("opaque assertion")
            elif isinstance(stmt, ast.Return):
                return self.value(stmt.value)
            elif isinstance(stmt, ast.Break):
                return BREAK
            elif isinstance(stmt, ast.If):
                result = self.test(stmt.test)
                if result is UNKNOWN and not self.reading_rows:
                    if any(isinstance(n, (ast.Break, ast.Continue, ast.Return)) for n in ast.walk(stmt)):
                        return STOP
                    # Do not statically follow speculative requests or writes.
                    for n in ast.walk(stmt):
                        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                            self.env[n.id] = UNKNOWN
                    continue
                old = self.guards
                if result is UNKNOWN:
                    if stmt.orelse and not all(
                        isinstance(s, ast.Expr) and _call(s.value) == "print" for s in stmt.orelse
                    ):
                        continue
                    self.guards |= self.dependencies(stmt.test)
                jump = self.block(stmt.body if result is not False else stmt.orelse)
                self.guards = old
                if jump is not None:
                    return jump
            elif isinstance(stmt, ast.For):
                seq = self.value(stmt.iter)
                if isinstance(seq, (list, tuple, range, str)) and len(seq) <= 128:
                    for item in seq:
                        self.bind(stmt.target, item)
                        jump = self.block(stmt.body)
                        if jump is BREAK:
                            break
                        if jump is not None:
                            return jump
                elif self.entry(seq) is not UNKNOWN:
                    prior = self.reading_rows
                    self.reading_rows = True
                    self.bind(stmt.target, self.entry(seq))
                    self.block(stmt.body)
                    self.reading_rows = prior
            elif isinstance(stmt, ast.While):
                # Only follow pagination. Never repeatedly traverse an opaque loop.
                if not any(isinstance(n, ast.Constant) and n.value == "next" for n in ast.walk(stmt)):
                    return STOP
                for _ in range(128):
                    cond = self.test(stmt.test)
                    if cond is False:
                        break
                    if cond is UNKNOWN:
                        return STOP
                    before = len(self.e.urls)
                    jump = self.block(stmt.body)
                    if jump is BREAK:
                        break
                    if jump is not None:
                        return jump
                    if len(self.e.urls) == before or self.e.urls[-1] not in self.e.paged:
                        return STOP
                else:
                    return STOP
            elif isinstance(stmt, ast.Delete):
                raise ValueError("unknown mutation")
            elif isinstance(stmt, ast.Raise):
                return STOP
        return None


def inspect_program(cmd, boards, cwd, output, files=None):
    parsed = _python(cmd)
    if not parsed or len(parsed[1]) > 32768:
        return Evidence()
    try:
        tree = ast.parse(parsed[1])
        if _generated_rows(tree):
            return Evidence()
        protected = {
            "open",
            "json",
            "urlopen",
            "urllib",
            "subprocess",
            "requests",
            "httpx",
            "Path",
            "print",
            "sorted",
            "set",
        }
        for node in ast.walk(tree):
            if (
                (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in protected)
                or isinstance(node, ast.FunctionDef)
                and node.name in protected
            ):
                return Evidence()
        walk = Lineage(boards, cwd, output)
        walk.files = files or {}
        if walk.block(tree.body) is STOP:
            return Evidence(urls=walk.e.urls)
        result = walk.e
        if re.search(r"PYTHONOPTIMIZE=(?!0\b)|\s-OO?\b", parsed[0]):
            result.validated.clear()
        if result.writes != 1:
            result.written.clear()
        return result
    except (
        SyntaxError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        RecursionError,
        AttributeError,
    ):
        return Evidence()
