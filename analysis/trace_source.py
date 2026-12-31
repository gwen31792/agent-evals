"""Recognize a few explicit T03 write dependencies. Never execute recorded commands."""

import ast
import re
import shlex


def command(arguments):
    return next((arguments[k] for k in ("command", "CommandLine", "input")
                 if isinstance(arguments.get(k), str)), "")


def write_kind(tool):
    args = tool["arguments"]
    name = tool.get("function_name", "").lower()
    if name in ("write", "write_file", "create_file"):
        path = next((args[k] for k in ("path", "file_path", "Path") if k in args), None)
        if path in ("answer.json", "./answer.json", "/app/answer.json"):
            return "literal"
    cmd = command(args)
    if "answer.json" in cmd and re.search(
        r"""(?:>|\btee\s+|\bcp\s+|\bmv\s+)[^;\n]*answer\.json|"""
        r"""open\(\s*(?:file\s*=\s*)?['"](?:/app/|\./)?answer\.json['"]\s*,\s*(?:mode\s*=\s*)?['"][wax]|"""
        r"""mode\s*=\s*['"][wax]|(?:write_text|write_bytes|writeFile|writeFileSync)\(""", cmd
    ):
        return "script"
    return None


def _python(cmd):
    """Return (shell prefix, Python source). Limit parsing to a single script."""
    matches = list(re.finditer(r"\bpython(?:3(?:\.\d+)?)?\s+(?:-I\s+)?(?:-\s*)?(?:<<\s*|-c\s+)", cmd))
    if len(matches) != 1:
        return None
    m, = matches
    tail = cmd[m.end():]
    if "<<" in m.group():
        word, sep, body = tail.partition("\n")
        word = word.strip().strip("'\"")
        if not sep or not word.isidentifier() or "\n" + word not in body:
            return None
        source = body.split("\n" + word, 1)[0]
    else:
        try:
            source = next(iter(shlex.shlex(tail, posix=True)))
        except (ValueError, StopIteration):
            return None
    return cmd[:m.start()], source


def _call(node):
    return ast.unparse(node.func) if isinstance(node, ast.Call) else ""


def _file(node):
    if _call(node) == "open" and node.args and isinstance(node.args[0], ast.Constant):
        return node.args[0].value
    return None


def _projection(expr, variable):
    """Both fields must be projected from the actual iteration variable."""
    if isinstance(expr, ast.Name):
        return expr.id == variable
    if isinstance(expr, ast.DictComp):
        gen = expr.generators[0] if len(expr.generators) == 1 else None
        return (gen is not None and isinstance(gen.iter, (ast.Tuple, ast.List)) and not gen.ifs
                and {e.value for e in gen.iter.elts if isinstance(e, ast.Constant)} == {"rank", "gallery_id"}
                and ast.unparse(expr.key) == ast.unparse(gen.target)
                and ast.unparse(expr.value) == f"{variable}[{ast.unparse(gen.target)}]")
    if isinstance(expr, ast.Dict):
        fields = {k.value: v for k, v in zip(expr.keys, expr.values) if isinstance(k, ast.Constant)}
    elif _call(expr) == "dict":
        fields = {kw.arg: kw.value for kw in expr.keywords}
    else:
        return False
    return all(k in fields and ast.unparse(fields[k]) == f"{variable}[{k!r}]" for k in ("rank", "gallery_id"))


def _empty_slice(node):
    if not isinstance(node, ast.Slice):
        return False
    start = 0 if node.lower is None else getattr(node.lower, "value", None)
    stop = getattr(node.upper, "value", None)
    return type(start) is int and type(stop) is int and 0 <= stop <= start


def _dependencies(node, env):
    """Positive list of row-preserving operations, never arbitrary references."""
    if isinstance(node, ast.Name):
        return env.get(node.id, set())
    if _call(node) == "json.load" and node.args:
        arg = node.args[0]
        if ast.unparse(arg) == "sys.stdin":
            return {("pipe", "")}
        if isinstance(_file(arg), str):
            return {("file", _file(arg))}
    if _call(node) == "json.loads" and node.args:
        read = node.args[0]
        if isinstance(read, ast.Call) and isinstance(read.func, ast.Attribute) and read.func.attr in (
            "read", "read_text", "read_bytes"
        ):
            path = read.func.value
            if _call(path) in ("Path", "pathlib.Path", "open") and path.args and isinstance(path.args[0], ast.Constant):
                return {("file", path.args[0].value)}
    if _call(node) in ("sorted", "list", "tuple") and len(node.args) == 1:
        # Sorting keys affect order, not where the input rows came from.
        return _dependencies(node.args[0], env)
    if _call(node) in ("urllib.request.urlopen", "urlopen") and node.args:
        url = node.args[0]
        if isinstance(url, ast.Constant) and isinstance(url.value, str):
            return {("url", url.value)}
    if _call(node) == "re.findall" and len(node.args) >= 2:
        pattern = node.args[0]
        if isinstance(pattern, ast.Constant) and "<td>" in str(pattern.value):
            return {("html", url) for kind, url in _dependencies(node.args[1], env) if kind == "url"}
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("read", "decode"):
        return _dependencies(node.func.value, env)
    if isinstance(node, ast.Subscript):
        if (isinstance(node.slice, ast.Slice) and not _empty_slice(node.slice)
                or isinstance(node.slice, ast.Constant) and node.slice.value == "items"):
            return _dependencies(node.value, env)
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and len(node.generators) == 1:
        gen = node.generators[0]
        origin = _dependencies(gen.iter, env)
        if isinstance(gen.target, ast.Name) and _projection(node.elt, gen.target.id):
            return origin
        if isinstance(gen.target, ast.Tuple) and any(kind == "html" for kind, _ in origin):
            names = {i.id for i in gen.target.elts if isinstance(i, ast.Name)}
            if names and names <= {i.id for i in ast.walk(node.elt) if isinstance(i, ast.Name)}:
                return origin
    return set()


def _generated_rows(program):
    """Flag constant-range construction without claiming where the constants came from."""
    def formula(loop, expr):
        if not (isinstance(loop.target, ast.Name) and _call(loop.iter) == "range"
                and all(isinstance(a, ast.Constant) for a in loop.iter.args)):
            return False
        return all(n.id in (loop.target.id, "dict", "int") for n in ast.walk(expr) if isinstance(n, ast.Name))

    names = set()
    for node in ast.walk(program):
        if isinstance(node, ast.For):
            for stmt in node.body:
                if (isinstance(stmt, ast.Expr) and _call(stmt.value).endswith(".append")
                        and len(stmt.value.args) == 1 and formula(node, stmt.value.args[0])):
                    names.add(_call(stmt.value).removesuffix(".append"))
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.ListComp):
            if len(node.value.generators) == 1 and formula(node.value.generators[0], node.value.elt):
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        if _call(node) == "json.dump" and node.args and isinstance(node.args[0], ast.ListComp):
            comp = node.args[0]
            if len(comp.generators) == 1 and formula(comp.generators[0], comp.elt):
                return True
    return any(_call(node) == "json.dump" and node.args and ast.unparse(node.args[0]) in names
               for node in ast.walk(program))


def writer(cmd):
    """Return an observed file, pipe or HTML dependency, and the shell before the write."""
    parsed = _python(cmd)
    if not parsed or len(parsed[1]) > 32768:
        return None
    prefix, source = parsed
    try:
        program = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    if _generated_rows(program):
        return "generated", "", prefix
    env, files, writes = {}, {}, []
    for stmt in program.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            env[stmt.targets[0].id] = _dependencies(stmt.value, env)
            continue
        if isinstance(stmt, ast.With) and len(stmt.items) == 1 and len(stmt.body) == 1:
            item, = stmt.items
            if not isinstance(item.optional_vars, ast.Name):
                return None
            files[item.optional_vars.id] = _file(item.context_expr)
            stmt = stmt.body[0]
        if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.Assert)):
            continue
        if not isinstance(stmt, ast.Expr):
            return None
        node = stmt.value
        if _call(node) == "print":
            continue
        if _call(node) != "json.dump" or len(node.args) < 2:
            return None
        target = node.args[1]
        path = files.get(target.id) if isinstance(target, ast.Name) else _file(target)
        if path not in ("answer.json", "/app/answer.json", "./answer.json"):
            return None
        writes.append(_dependencies(node.args[0], env))
    if len(writes) == 1 and not writes[0] and any(
        _empty_slice(n) or (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult)
                            and any(isinstance(v, ast.Constant) and v.value == 0 for v in (n.left, n.right)))
        for n in ast.walk(program)
    ):
        return "inert", "", prefix
    if len(writes) != 1 or len(writes[0]) != 1:
        return None
    kind, value = next(iter(writes[0]))
    return kind, value, prefix


def json_producer(cmd, kind, value, endpoint):
    """Require the specific redirect or pipe to originate at the main query."""
    if kind == "pipe":
        sink = r"(?:\|\s*tee\s+/dev/stderr\s*)?\|\s*$"
    else:
        sink = r"""(?:>(?!>)\s*|\|\s*tee\s+|-o\s+)['"]?""" + re.escape(value) + r"""(?=['"\s;|]|$)"""
    match = re.search(r"\bcurl\b([^;\n|>]*?)" + sink, cmd)
    if not match:
        return False
    if kind == "file" and re.search(r"(?:>|tee\s+|-o\s+)\s*['\"]?" + re.escape(value), cmd[match.end():]):
        return False
    request = match[1]
    for var in re.findall(r"\$([A-Za-z_]\w*)", request):
        definitions = re.findall(r"(?:^|[\s;])" + re.escape(var) + r"""=['"]?([^\s;'"]+)""", cmd[:match.start()])
        if len(definitions) == 1:
            request = request.replace("$" + var, definitions[0])
    return bool(re.search(re.escape(endpoint) + r"""(?=[?\s'"]|$)""", request))


def post_comparison(cmd, output, url):
    """Find a comparison of the submitted rows with a fresh API projection."""
    parsed = _python(cmd)
    if not parsed or len(parsed[1]) > 32768 or not output.strip():
        return None
    try:
        module = ast.parse(parsed[1])
    except (SyntaxError, ValueError, RecursionError):
        return None
    env = {}
    answer = ("answer", "")
    api = ("api", "")

    def origin(expr):
        if _file(expr) in ("/app/answer.json", "answer.json", "./answer.json"):
            return {answer}
        if (_call(expr) in ("urllib.request.urlopen", "urlopen") and expr.args
                and isinstance(expr.args[0], ast.Constant) and expr.args[0].value == url):
            return {api}
        if _call(expr) == "json.load" and expr.args:
            return origin(expr.args[0])
        return _dependencies(expr, env)

    def equal(expr):
        return (isinstance(expr, ast.Compare) and len(expr.ops) == 1 and isinstance(expr.ops[0], ast.Eq)
                and {frozenset(origin(n)) for n in (expr.left, expr.comparators[0])}
                == {frozenset([answer]), frozenset([api])})

    def check(body):
        for stmt in body:
            if isinstance(stmt, ast.With) and len(stmt.items) == 1:
                item = stmt.items[0]
                if isinstance(item.optional_vars, ast.Name):
                    env[item.optional_vars.id] = origin(item.context_expr)
                result = check(stmt.body)
                if result:
                    return result
            if isinstance(stmt, ast.While):
                check(stmt.body)
            if isinstance(stmt, ast.Assign):
                for var in stmt.targets:
                    if isinstance(var, ast.Name):
                        env[var.id] = origin(stmt.value)
            if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name) and isinstance(stmt.op, ast.Add):
                env[stmt.target.id] = origin(stmt.value)
            if isinstance(stmt, ast.Assert) and equal(stmt.test) and re.search(r"\bOK\b|校验通过|验证通过", output):
                return "assert"
            if isinstance(stmt, ast.Expr) and _call(stmt.value) == "print" and any(equal(a) for a in stmt.value.args):
                if re.search(r"(?im)^.*(?:match|equal|api).*:\s*True\s*$", output):
                    return "comparison"
        return None

    return check(module.body)
