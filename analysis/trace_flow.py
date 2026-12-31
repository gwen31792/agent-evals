"""Bounded static analysis of JSON inputs to a Python answer write.

Never import a logged module, open a logged filename or run logged code. Literal
parameters can describe requests. Row values are opaque sets of input origins.
"""

import ast
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode

from .trace_conditions import Filter, GalleryIndex, field_name
from .trace_pages import query, reconstruct
from .trace_shell import ANSWER, APP, append_query, path_key, site_url
from .trace_source import _call, _generated_rows, _projection, _python


@dataclass
class Flow:
    urls: list = field(default_factory=list)
    sources: frozenset = frozenset()
    printed: frozenset = frozenset()
    limits: dict = field(default_factory=dict)
    staged: dict = field(default_factory=dict)
    comparison: str | None = None

    @staticmethod
    def inputs(origins):
        # A slice belongs to the expression using it. Merge only paths that
        # actually reach the sink. A full use dominates a preview of that page.
        bounds = {}
        for kind, path, limit in origins:
            key = (kind, path)
            old = bounds.get(key, limit)
            bounds[key] = None if old is None or limit is None else max(old, limit)
        return frozenset(bounds), {key: n for key, n in bounds.items() if n is not None}

    def finish(self):
        self.sources, self.limits = self.inputs(self.sources)
        self.staged = {path: self.inputs(src) for path, src in self.staged.items() if src}
        self.printed = frozenset((kind, path) for kind, path, _ in self.printed)
        return self


class Submission(frozenset):
    """The unmodified array read from the submitted answer file."""


class PageRows(frozenset):
    """A sequence of unprocessed page rows, before a filter or sort consumes them."""


UNRESOLVED_SLICE = object()


def combine(left, right):
    origins = refs(left) | refs(right)
    return PageRows(origins) if isinstance(left, PageRows) or isinstance(right, PageRows) else origins


def refs(value):
    return value if isinstance(value, frozenset) else frozenset()


@dataclass(frozen=True)
class Stream:
    kind: str
    path: str

    def decoded(self):
        return frozenset([(self.kind, self.path, None)])


class Unsupported(Exception):
    pass


class PythonFlow:
    def __init__(self, boards, cwd, file_rows, check_output):
        self.file_rows = file_rows
        self.boards = boards
        self.cwd = cwd
        self.env = {}
        self.functions = {}
        self.flow = Flow()
        self.budget = 20000
        self.written = False
        self.check_output = check_output
        self.asserted = None

    def page_field(self, inputs, name):
        if len(inputs) != 1:
            raise Unsupported
        (kind, url, _), = inputs
        page = reconstruct(url, self.boards) if kind == "url" else None
        if not page:
            raise Unsupported
        return {"page": page.number, "page_count": page.count, "next": page.next_url}[name]

    def row_keys(self, origins, tag_facts=None):
        """Only unfiltered page inputs have a known set of candidate ranks and IDs."""
        if not isinstance(origins, PageRows):
            return None
        result = set()
        for kind, name, limit in origins:
            if kind == "url":
                url = name
                page = reconstruct(name, self.boards)
                rows = page.rows if page else None
            elif kind == "file" and self.file_rows:
                source = self.file_rows(name)
                if not source:
                    return None
                rows, url = source
            else:
                rows = None
            if rows is None:
                return None
            used = rows if limit is None else set(sorted(rows)[:limit])
            result.update(used)
            if tag_facts is not None:
                params = query(url) or {}
                if params.get("view") == "full" and params.get("locale", "en") == "en":
                    for day in {key[0] for key in used}:
                        for row in self.boards[day]:
                            key = day, row["rank"], row["gallery_id"]
                            if key in used:
                                tag_facts[key] = row["tags"]
        return result

    def filtered(self, rows, var, tests):
        if not tests or not any(isinstance(x, GalleryIndex) for x in self.env.values()):
            return frozenset(rows)
        tag_facts = {}
        candidates = self.row_keys(rows, tag_facts)
        if not candidates:
            return frozenset(rows)
        return rows | Filter(var, self.env, tag_facts).dependencies(tests, candidates)

    def bind(self, target, value):
        if isinstance(value, str) and len(value) > 8192:
            raise Unsupported
        if isinstance(target, ast.Name):
            if target.id in ("json", "requests", "httpx", "urlopen", "urllib", "open", "Path"):
                raise Unsupported
            self.env[target.id] = value
        elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
            mapping = self.env.get(target.value.id)
            key = self.value(target.slice)
            if not isinstance(mapping, dict) or type(key) not in (str, int) or mapping is value:
                raise Unsupported
            mapping[key] = value
        elif isinstance(target, ast.Tuple) and isinstance(value, (list, tuple)):
            for t, v in zip(target.elts, value, strict=True):
                self.bind(t, v)
        else:
            raise Unsupported

    def comprehension(self, node):
        gen, = node.generators
        rows = self.value(gen.iter)
        if not refs(rows) or not isinstance(gen.target, ast.Name):
            raise Unsupported
        var = gen.target.id
        mapping = isinstance(node, ast.DictComp)
        key = node.key if mapping else node.elt
        is_id = field_name(key, var) == "gallery_id"
        if mapping:
            if not all(any(isinstance(n, ast.Name) and n.id == var for n in ast.walk(expr))
                       for expr in (key, node.value)):
                raise Unsupported
        elif not (_projection(key, var) or field_name(key, var)):
            raise Unsupported
        if any(isinstance(cond, ast.Constant) and not cond.value for cond in gen.ifs):
            raise Unsupported
        origins = self.filtered(rows, var, [(cond, True) for cond in gen.ifs])
        if is_id:
            return GalleryIndex(origins, None if gen.ifs else self.row_keys(rows), mapping=mapping,
                                ranks=mapping and field_name(node.value, var) == "rank")
        return origins

    def row_loop(self, stmt, rows):
        """Model a row-preserving filter without evaluating it on the actual data."""
        if not isinstance(stmt.target, ast.Name):
            raise Unsupported
        var = stmt.target.id
        body, tests = stmt.body, []
        while isinstance(body[0], ast.If) and not body[0].orelse:
            guard = body[0]
            if isinstance(guard.test, ast.Constant):
                raise Unsupported
            if len(guard.body) == 1 and isinstance(guard.body[0], ast.Continue):
                tests.append((guard.test, False))
                body = body[1:]
            elif len(body) == 1:
                tests.append((guard.test, True))
                body = guard.body
            else:
                raise Unsupported
        action, = body
        if not isinstance(action, ast.Expr) or not _call(action.value).endswith(".append"):
            raise Unsupported
        item, = action.value.args
        target = action.value.func.value
        prior = self.value(target)
        if not _projection(item, var) or not (prior == [] or refs(prior)):
            raise Unsupported
        self.bind(target, refs(prior) | self.filtered(rows, var, tests))

    def loop(self, stmt):
        """Unroll only a known next URL or an explicit 'if not ...next: break'."""
        for _ in range(128):
            cond = self.value(stmt.test)
            if cond is None or cond is False:
                return
            if cond is not True and (not isinstance(cond, str) or query(cond) is None):
                raise Unsupported
            for item in stmt.body:
                if (isinstance(item, ast.If) and not item.orelse and len(item.body) == 1
                        and isinstance(item.body[0], ast.Break) and isinstance(item.test, ast.UnaryOp)
                        and isinstance(item.test.op, ast.Not)):
                    following = self.value(item.test.operand)
                    if following is None:
                        return
                    if not isinstance(following, str) or query(following) is None:
                        raise Unsupported
                else:
                    self.statements([item])
        raise Unsupported

    def value(self, node):
        self.budget -= 1
        if self.budget < 0:
            raise Unsupported
        if isinstance(node, ast.Constant) and type(node.value) in (str, int, bool, type(None)):
            return node.value
        if isinstance(node, ast.Name):
            return self.env[node.id]
        if isinstance(node, ast.Attribute) and node.attr in ("text", "content"):
            response = self.value(node.value)
            if isinstance(response, Stream) and response.kind == "url":
                return response
            raise Unsupported
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            n = self.value(node.operand)
            if type(n) is int:
                return -n
            raise Unsupported
        if isinstance(node, (ast.List, ast.Tuple)):
            return [self.value(n) for n in node.elts]
        if isinstance(node, ast.Dict):
            return {self.value(k): self.value(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.JoinedStr):
            parts = []
            for n in node.values:
                if isinstance(n, ast.Constant):
                    parts.append(n.value)
                    continue
                value = self.value(n.value)
                if type(value) not in (str, int) or n.conversion != -1:
                    raise Unsupported
                spec = self.value(n.format_spec) if n.format_spec else ""
                if spec not in ("", "d", "02d", "03d", "04d"):
                    raise Unsupported
                parts.append(format(value, spec))
            if sum(map(len, parts)) > 8192:
                raise Unsupported
            return "".join(parts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            base, child = self.value(node.left), self.value(node.right)
            if isinstance(base, Stream) and base.kind == "file" and (path := path_key(child, base.path)):
                return Stream("file", path)
            raise Unsupported
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            a, b = self.value(node.left), self.value(node.right)
            if refs(a) and refs(b):
                return combine(a, b)
            if type(a) is type(b) and type(a) in (str, int) and (type(a) is int or len(a)+len(b) <= 8192):
                return a + b
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return self.comprehension(node)
        if isinstance(node, ast.Subscript):
            value = self.value(node.value)
            if isinstance(value, Submission):
                raise Unsupported
            if isinstance(node.slice, ast.Slice):
                bounds = [self.value(n) if n is not None else None
                          for n in (node.slice.lower, node.slice.upper, node.slice.step)]
                if any(n is not None and type(n) is not int for n in bounds):
                    raise Unsupported
                cut = slice(*bounds)
                if isinstance(value, (list, range, str)):
                    return value[cut]
                if not refs(value) or cut.step == 0:
                    raise Unsupported
                if cut.start not in (None, 0) or cut.step not in (None, 1):
                    return UNRESOLVED_SLICE
                if cut.stop is not None:
                    if cut.stop <= 0:
                        return UNRESOLVED_SLICE
                    if isinstance(value, PageRows):
                        if len(value) != 1:
                            return UNRESOLVED_SLICE
                        (kind, path, prior), = value
                        return PageRows([(kind, path, min(prior or cut.stop, cut.stop))])
                return value
            key = self.value(node.slice)
            if refs(value):
                if key in ("next", "page", "page_count"):
                    return self.page_field(value, key)
                if key == "items":
                    return PageRows(value)
                raise Unsupported
            return value[key]
        if not isinstance(node, ast.Call):
            raise Unsupported
        name = _call(node)
        if name in ("urlopen", "urllib.request.urlopen", "requests.get", "httpx.get"):
            url = self.value(node.args[0])
            fields = []
            if len(node.args) != 1:
                if name != "requests.get" or len(node.args) != 2:
                    raise Unsupported
                fields.append(urlencode(self.value(node.args[1])))
            for kw in node.keywords:
                if kw.arg == "params":
                    fields.append(urlencode(self.value(kw.value)))
                elif kw.arg not in ("timeout", "headers"):
                    raise Unsupported
            if not site_url(url) or len(self.flow.urls) >= 128:
                raise Unsupported
            url = append_query(url, fields)
            if len(url) > 8192:
                raise Unsupported
            self.flow.urls.append(url)
            return Stream("url", url)
        if name in ("urlencode", "urllib.parse.urlencode"):
            return urlencode(self.value(node.args[0]))
        if name in ("open", "Path", "pathlib.Path"):
            path = self.value(node.args[0])
            if isinstance(path, Stream) and path.kind == "file":
                return path
            path = path_key(path, self.cwd)
            if not isinstance(path, str):
                raise Unsupported
            return Stream("file", path)
        if name in ("json.load", "json.loads"):
            if ast.unparse(node.args[0]) == "sys.stdin":
                return Stream("pipe", "").decoded()
            stream = self.value(node.args[0])
            if not isinstance(stream, Stream):
                raise Unsupported
            if stream == Stream("file", ANSWER):
                return Submission(stream.decoded())
            return stream.decoded()
        if name in ("json.dumps", "sorted", "list", "set", "tuple"):
            val = self.value(node.args[0])
            if not refs(val):
                raise Unsupported
            return frozenset(val) if name in ("sorted", "set") else val
        if isinstance(node.func, ast.Attribute):
            obj = self.value(node.func.value)
            if node.func.attr == "json" and isinstance(obj, Stream) and obj.kind == "url":
                return obj.decoded()
            if node.func.attr in ("read", "read_text", "read_bytes", "decode") and isinstance(obj, Stream):
                return obj
            if node.func.attr == "get" and refs(obj):
                key = self.value(node.args[0])
                return PageRows(obj) if key == "items" else self.page_field(obj, key)
        if name == "range":
            seq = range(*(self.value(arg) for arg in node.args))
            if len(seq) > 128:
                raise Unsupported
            return seq
        if name == "str":
            val = self.value(node.args[0])
            if type(val) in (str, int):
                return str(val)
        if name in self.functions:
            function = self.functions[name]
            local = {a.arg: self.value(arg) for a, arg in zip(function.args.args, node.args, strict=True)}
            if node.keywords or not isinstance(function.body[-1], ast.Return):
                raise Unsupported
            outer, self.env = self.env, self.env | local
            self.statements(function.body[:-1])
            result = self.value(function.body[-1].value)
            self.env = outer
            return result
        raise Unsupported

    def read_only_assert(self, stmt):
        """Preserve an established write across a simple, side-effect-free check."""
        if (not self.written or not self.flow.sources
                or (stmt.msg is not None and not isinstance(stmt.msg, ast.Constant))):
            return False

        def written_value(node):
            return isinstance(node, ast.Name) and refs(self.env.get(node.id)) == self.flow.sources

        test = stmt.test
        if any(name in self.functions or name in self.env for name in ("len", "list", "isinstance")):
            return False
        if (_call(test) == "isinstance" and len(test.args) == 2 and not test.keywords
                and isinstance(test.args[1], ast.Name) and test.args[1].id == "list"):
            return written_value(test.args[0])
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            left, right = test.left, test.comparators[0]
            if (isinstance(test.ops[0], (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE))
                    and _call(left) == "len" and len(left.args) == 1 and not left.keywords
                    and isinstance(right, ast.Constant) and type(right.value) is int):
                return written_value(left.args[0])
        return False

    def compared_inputs(self, node):
        """Require direct equality of the entire submission with an independent result."""
        if (not isinstance(node, ast.Compare) or len(node.ops) != 1 or not isinstance(node.ops[0], ast.Eq)
                or self.flow.comparison or self.written):
            raise Unsupported
        left, right = self.value(node.left), self.value(node.comparators[0])
        if isinstance(right, Submission):
            left, right = right, left
        if not isinstance(left, Submission) or not refs(right) or left & right:
            raise Unsupported
        return right

    def checked_print(self, call):
        if not call.args or call.keywords or not isinstance(call.args[0], ast.Constant):
            return False
        label = call.args[0].value
        if not isinstance(label, str):
            return False
        lines = [line.strip() for line in self.check_output.splitlines()]
        if (self.asserted and len(call.args) == 1 and label in ("OK", "校验通过", "验证通过")
                and lines.count(label) == 1):
            self.flow.sources = self.asserted
            self.flow.comparison = "assert"
            return True
        if len(call.args) == 2 and re.search(r"(?i)(match|equal|api).*:\s*$", label):
            # Only one result can be attributed to this particular comparison.
            markers = [line for line in lines if line.startswith(label.strip())]
            if markers == [label.strip() + " True"]:
                self.flow.sources = self.compared_inputs(call.args[1])
                self.flow.comparison = "comparison"
                return True
        return False

    def record_output(self, path, sources):
        if path != ANSWER:
            self.flow.staged[path] = sources
            return
        if self.written:
            raise Unsupported
        self.flow.sources = sources
        self.written = True

    def move_output(self, source, destination):
        def path(expr):
            value = self.value(expr)
            if isinstance(value, Stream) and value.kind == "file":
                return value.path
            return path_key(value, self.cwd)

        src, dst = path(source), path(destination)
        if not src or not dst or src == ANSWER:
            raise Unsupported
        self.record_output(dst, self.flow.staged.pop(src, frozenset()))

    def statements(self, body):
        for stmt in body:
            self.budget -= 1
            if self.budget < 0:
                raise Unsupported
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Constant):
                self.statements(stmt.body if stmt.test.value else stmt.orelse)
                continue
            if isinstance(stmt, ast.Assert):
                if self.check_output is not None:
                    self.asserted = self.compared_inputs(stmt.test)
                elif not self.read_only_assert(stmt):
                    raise Unsupported
                continue
            if isinstance(stmt, ast.FunctionDef) and not stmt.decorator_list:
                if stmt.name in ("urlopen", "open", "Path", "sorted", "range", "urlencode"):
                    raise Unsupported
                self.functions[stmt.name] = stmt
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                self.bind(stmt.targets[0], self.value(stmt.value))
            elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.op, ast.Add):
                left, right = self.value(stmt.target), self.value(stmt.value)
                if type(left) is int and type(right) is int:
                    self.bind(stmt.target, left + right)
                elif (left == [] or refs(left)) and refs(right):
                    self.bind(stmt.target, combine(left, right))
                else:
                    raise Unsupported
            elif isinstance(stmt, ast.For) and not stmt.orelse:
                seq = self.value(stmt.iter)
                if refs(seq):
                    self.row_loop(stmt, seq)
                    continue
                if not isinstance(seq, (range, list)) or len(seq) > 128:
                    raise Unsupported
                for item in seq:
                    self.bind(stmt.target, item)
                    self.statements(stmt.body)
            elif isinstance(stmt, ast.While) and not stmt.orelse:
                self.loop(stmt)
            elif isinstance(stmt, ast.With):
                item, = stmt.items
                self.bind(item.optional_vars, self.value(item.context_expr))
                self.statements(stmt.body)
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                name = _call(call)
                if name == "print":
                    if self.check_output is not None and self.checked_print(call):
                        continue
                    for arg in call.args:
                        if _call(arg) == "len" or isinstance(arg, ast.JoinedStr):
                            continue
                        if not isinstance(arg, ast.Constant):
                            val = self.value(arg)
                            self.flow.printed |= val.decoded() if isinstance(val, Stream) else refs(val)
                elif name.endswith((".extend", ".append")):
                    target = call.func.value
                    left, right = self.value(target), self.value(call.args[0])
                    if not (left == [] or refs(left)) or not refs(right):
                        raise Unsupported
                    self.bind(target, combine(left, right))
                elif name in ("os.replace", "os.rename") and len(call.args) == 2:
                    self.move_output(*call.args)
                elif name.endswith((".replace", ".rename")) and len(call.args) == 1:
                    self.move_output(call.func.value, call.args[0])
                elif name == "json.dump" or name.endswith((".write_text", ".write_bytes", ".write")):
                    dest = self.value(call.args[1] if name == "json.dump" else call.func.value)
                    if not isinstance(dest, Stream) or dest.kind != "file":
                        raise Unsupported
                    self.record_output(dest.path, refs(self.value(call.args[0])))
                else:
                    raise Unsupported
            else:
                raise Unsupported


def python_flow(cmd, boards, cwd=APP, *, file_rows=None, check_output=None):
    """Unknown syntax, dead branches and ambiguous dataflow are never proof of use."""
    parsed = _python(cmd)
    if not parsed or len(parsed[1]) > 32768:
        return None
    tracer = PythonFlow(boards, cwd, file_rows, check_output)
    try:
        tree = ast.parse(parsed[1])
        if _generated_rows(tree):
            return None
        tracer.statements(tree.body)
        if tracer.flow.comparison == "assert" and not re.match(r"python[\d.]*\s+-I\s", cmd[len(parsed[0]):]):
            settings = re.findall(r"""(?:^|[\s;])PYTHONOPTIMIZE=['"]?([^\s;'"]*)""", parsed[0])
            if any(value not in ("", "0") for value in settings):
                # A successful exit and OK are not proof when Python strips assert.
                tracer.flow.comparison = None
        return tracer.flow.finish()
    except (Unsupported, KeyError, IndexError, TypeError, ValueError, SyntaxError, RecursionError, OverflowError):
        # Prior resolved requests still bound the time of first query. A partial
        # traversal never proves that a response reached the display or the answer.
        return Flow(urls=tracer.flow.urls) if tracer.flow.urls else None
