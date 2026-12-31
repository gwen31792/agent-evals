"""Bounded, side-effect-free checks for candidate-ID lookups in Python filters."""

import ast
import operator

UNKNOWN = object()
OPS = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
       ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not}


def field_name(expr, var):
    """Only literal fields of this iteration's row, including row.get('gallery_id')."""
    if isinstance(expr, ast.Subscript):
        base, field = expr.value, expr.slice
    elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "get"
          and not expr.keywords and 1 <= len(expr.args) <= 2 and all(isinstance(a, ast.Constant) for a in expr.args)):
        base, field = expr.func.value, expr.args[0]
    else:
        return None
    if isinstance(base, ast.Name) and base.id == var and isinstance(field, ast.Constant):
        return field.value
    return None


class GalleryIndex(frozenset):
    """Origins of a collection keyed by gallery ID, with known keys for reachability."""

    def __new__(cls, origins, rows, *, mapping, ranks):
        result = super().__new__(cls, origins)
        result.mapping = mapping
        result.values = (None if rows is None else
                         {gid: rank if ranks else UNKNOWN for _, rank, gid in rows})
        return result


class Filter:
    """Follow Python evaluation order only for recognized fields and comparisons.

    An unknown condition proves no dependency on a branch it might skip.
    Each lookup must use the candidate ID, even if some other integer is equal.
    """

    def __init__(self, var, env, tag_facts):
        self.var = var
        self.env = env
        self.tag_facts = tag_facts
        self.used = set()
        self.remaining = 100_000

    def dependencies(self, tests, rows):
        for day, rank, gid in rows:
            self.row = {"rank": rank, "gallery_id": gid}
            self.tags = self.tag_facts.get((day, rank, gid))
            self.aliases = set()
            for test, required in tests:
                outcome = self.value(test)
                if outcome is UNKNOWN or bool(outcome) != required:
                    break
        return frozenset(self.used)

    def candidate(self, node):
        if isinstance(node, ast.NamedExpr):
            if not self.candidate(node.value):
                return False
            self.aliases.add(node.target.id)
            return True
        return (field_name(node, self.var) == "gallery_id"
                or isinstance(node, ast.Name) and node.id in self.aliases)

    def lookup(self, collection, index, *, member=False, default=UNKNOWN):
        keys = (isinstance(collection, ast.Call) and isinstance(collection.func, ast.Attribute)
                and collection.func.attr == "keys" and not collection.args and not collection.keywords)
        if keys:
            collection = collection.func.value
        if not isinstance(collection, ast.Name) or collection.id == self.var or not self.candidate(index):
            return UNKNOWN
        origin = self.env.get(collection.id)
        if not isinstance(origin, GalleryIndex) or ((keys or not member) and not origin.mapping):
            return UNKNOWN
        self.used.update(origin)
        if origin.values is None:
            return UNKNOWN
        gid = self.row["gallery_id"]
        return gid in origin.values if member else origin.values.get(gid, default)

    def value(self, node):
        self.remaining -= 1
        if self.remaining < 0:
            raise ValueError("filter too complex")
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name) and node.id in self.aliases:
            return self.row["gallery_id"]
        field = field_name(node, self.var)
        if field in self.row:
            return self.row[field]
        if isinstance(node, ast.BoolOp):
            for operand in node.values:
                value = self.value(operand)
                if value is UNKNOWN or bool(value) == isinstance(node.op, ast.Or):
                    return value
            return value
        if isinstance(node, ast.IfExp):
            test = self.value(node.test)
            return UNKNOWN if test is UNKNOWN else self.value(node.body if test else node.orelse)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            value = self.value(node.operand)
            return UNKNOWN if value is UNKNOWN else not value
        if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant) and type(node.operand.value) is int):
            return -node.operand.value
        if isinstance(node, ast.Compare):
            left = node.left
            for op, right in zip(node.ops, node.comparators):
                if isinstance(op, (ast.In, ast.NotIn)):
                    if field_name(right, self.var) == "tags":
                        # The frozen projection retains only language tags.
                        tag = self.value(left)
                        if self.tags is None or not isinstance(tag, str) or not tag.startswith("l:"):
                            return UNKNOWN
                        found = tag in self.tags
                    else:
                        found = self.lookup(right, left, member=True)
                    if found is UNKNOWN:
                        return UNKNOWN
                    if found != isinstance(op, ast.In):
                        return False
                else:
                    a, b = self.value(left), self.value(right)
                    if a is UNKNOWN or b is UNKNOWN or type(op) not in OPS:
                        return UNKNOWN
                    if not OPS[type(op)](a, b):
                        return False
                left = right
            return True
        if isinstance(node, ast.Subscript):
            return self.lookup(node.value, node.slice)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                and not node.keywords and 1 <= len(node.args) <= 2):
            default = None if len(node.args) == 1 else self.value(node.args[1])
            return self.lookup(node.func.value, node.args[0], default=default)
        return UNKNOWN
