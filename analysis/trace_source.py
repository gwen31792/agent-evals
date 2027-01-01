"""Recognize a few explicit T03 write dependencies. Never execute recorded commands."""

import ast
import re
import shlex

from .trace_commands import literal_command
from .trace_conditions import field_name
from .trace_shell import ANSWER, APP, Shell, inspect_shell, interpreter_prefix, path_key


def command(arguments):
    cmd = next((arguments[k] for k in ("command", "CommandLine", "cmd", "input")
                if isinstance(arguments.get(k), str)), "")
    if "input" in arguments:
        return literal_command(cmd) or cmd
    return cmd


class FileEffects(ast.NodeVisitor):
    """Reachable filesystem effects, separate from proof of a JSON dependency."""

    def __init__(self, shell):
        self.shell = shell
        self.paths = {}
        self.functions = {}
        self.active = set()
        self.budget = 20_000

    def visit(self, node):
        self.budget -= 1
        if self.budget < 0:
            raise ValueError("too many Python statements")
        return super().visit(node)

    def literal(self, expr):
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return expr.value
        if isinstance(expr, ast.Name):
            return self.paths.get(expr.id)
        if _call(expr) in ("Path", "pathlib.Path") and len(expr.args) == 1:
            return self.literal(expr.args[0])
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
            return path_key(self.literal(expr.right), self.literal(expr.left))
        return None

    def block(self, body):
        for stmt in body:
            self.visit(stmt)
            if isinstance(stmt, (ast.Raise, ast.Return, ast.Break, ast.Continue)):
                break

    def visit_Assign(self, node):
        self.visit(node.value)
        value = self.literal(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.paths[target.id] = value
                self.functions.pop(target.id, None)

    def visit_FunctionDef(self, node):
        self.functions[node.name] = node
        for expr in (*node.decorator_list, *node.args.defaults):
            self.visit(expr)

    def visit_Lambda(self, node):
        pass

    visit_AsyncFunctionDef = visit_Lambda

    def visit_If(self, node):
        self.visit(node.test)
        if isinstance(node.test, ast.Constant):
            self.block(node.body if node.test.value else node.orelse)
            return
        # Preserve the possible write boundary but do not assume either
        # branch's variable bindings necessarily survive the join.
        paths, functions = self.paths.copy(), self.functions.copy()
        self.block(node.body)
        yes = self.paths
        self.paths, self.functions = paths, functions
        self.block(node.orelse)
        self.paths = {k: v for k, v in self.paths.items() if yes.get(k) == v}

    def visit_IfExp(self, node):
        self.visit(node.test)
        if isinstance(node.test, ast.Constant):
            self.visit(node.body if node.test.value else node.orelse)
        else:
            self.visit(node.body)
            self.visit(node.orelse)

    def visit_BoolOp(self, node):
        for operand in node.values:
            self.visit(operand)
            if isinstance(operand, ast.Constant) and bool(operand.value) == isinstance(node.op, ast.Or):
                break

    def visit_While(self, node):
        if isinstance(node.test, ast.Constant) and not node.test.value:
            self.block(node.orelse)
        else:
            self.generic_visit(node)

    def visit_Call(self, node):
        self.generic_visit(node)
        name = _call(node)
        kw = {k.arg: k.value for k in node.keywords}
        if name in self.functions and name not in self.active:
            fn = self.functions[name]
            scope = {arg.arg: self.literal(val) for arg, val in zip(fn.args.args, node.args)}
            scope.update({k: self.literal(val) for k, val in kw.items() if k})
            outer = self.paths, self.functions
            self.paths, self.functions = self.paths | scope, self.functions.copy()
            self.active.add(name)
            self.block(fn.body)
            self.active.remove(name)
            self.paths, self.functions = outer
        elif name == "open":
            mode = self.literal(kw.get("mode", node.args[1] if len(node.args) > 1 else None))
            if mode and any(flag in mode for flag in "wax+"):
                self.shell.change(self.literal(kw.get("file", node.args[0] if node.args else None)))
        elif name in ("os.replace", "os.rename") and len(node.args) == 2:
            self.shell.move(self.literal(node.args[0]), self.literal(node.args[1]))
        elif isinstance(node.func, ast.Attribute):
            path = self.literal(node.func.value)
            if node.func.attr in ("replace", "rename") and len(node.args) == 1 and path:
                self.shell.move(path, self.literal(node.args[0]))
            elif node.func.attr in ("write_text", "write_bytes", "unlink", "touch"):
                self.shell.change(path)
            elif node.func.attr == "open":
                mode = self.literal(kw.get("mode", node.args[0] if node.args else None))
                if mode and any(flag in mode for flag in "wax+"):
                    self.shell.change(path)


def file_effects(cmd, output="", cwd=APP, *, known_files=None):
    """Find write destinations even for scripts whose data dependencies are unknown."""
    parsed = _python(cmd)
    shell = inspect_shell(parsed[0] if parsed else cmd, output, cwd, known_files=known_files)
    if not parsed or len(parsed[1]) > 32768:
        for dest in re.findall(r"""writeFile(?:Sync)?\(\s*['"]([^'"]+)['"]""", cmd):
            shell.change(dest)
        return shell
    if not shell.run_python:
        return shell
    try:
        FileEffects(shell).block(ast.parse(parsed[1]).body)
    except (ValueError, RecursionError, SyntaxError):
        shell.run_python = False
    return shell


def _python(cmd):
    """Return (shell prefix, Python source). Limit parsing to a single script."""
    matches = list(re.finditer(r"\bpython(?:3(?:\.\d+)?)?\s+(?:-I\s+)?(?:-\s*)?(?:<<\s*|-c\s+)", cmd))
    if len(matches) != 1:
        return None
    m, = matches
    if not interpreter_prefix(cmd[:m.start()]):
        return None
    tail = cmd[m.end():]
    if "<<" in m.group():
        word, sep, body = tail.partition("\n")
        word = word.strip().strip("'\"")
        if not sep or not word.isidentifier() or "\n" + word not in body:
            return None
        source, _, rest = body.partition("\n" + word)
        if rest.strip():
            return None
    else:
        try:
            source, = shlex.split(tail)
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
    return all(k in fields and field_name(fields[k], variable) == k for k in ("rank", "gallery_id"))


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


def failed_before_write(cmd, output, cwd):
    """Only a top-level, earlier failing statement can rule out a later write."""
    parsed = _python(cmd)
    match = re.search(r'File "<(?:stdin|string)>", line (\d+), in <module>', output)
    if not parsed or not match or ANSWER in parsed[0] or len(parsed[1]) > 32768:
        return False
    try:
        tree = ast.parse(parsed[1])
        line = int(match[1])
        for i, node in enumerate(tree.body):
            if (
                node.lineno <= line <= node.end_lineno
                and isinstance(node, (ast.Assert, ast.Assign, ast.For))
                and all(prev.end_lineno < line for prev in tree.body[:i])
            ):
                effects = FileEffects(Shell(cwd))
                effects.block(tree.body[: i + 1])
                return ANSWER not in effects.shell.changed
    except (SyntaxError, ValueError, RecursionError):
        pass
    return False


def completed_prefix(cmd, output):
    """Retain completed top-level statements preceding a later Python exception."""
    parsed = _python(cmd)
    m = re.search(r'File "<(?:stdin|string)>", line (\d+), in <module>', output)
    if not parsed or not m or len(parsed[1]) > 32768:
        return None
    try:
        tree = ast.parse(parsed[1])
        boundary = int(m[1])
        if not any(n.lineno <= boundary <= n.end_lineno for n in tree.body):
            return None
        done = [n for n in tree.body if n.end_lineno < boundary]
        if done and all(not isinstance(n, (ast.Return, ast.Raise)) for n in done):
            return "\n".join(parsed[1].splitlines()[: done[-1].end_lineno])
    except (SyntaxError, ValueError, RecursionError):
        pass
    return None
