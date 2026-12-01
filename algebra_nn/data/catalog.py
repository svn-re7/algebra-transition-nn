"""Каталог структурных групп и их символьные формулы."""

import ast
from dataclasses import dataclass

from .oracle import expression_tree, split_relation


QUADRATIC_BEFORE = (
    "(x-{a})*(x-{b})=0",
    "x^2+{negative_sum}*x+{product}=0",
    "x^2+{negative_sum}*x={negative_product}",
    "(2*x-{sum})^2={squared_gap}",
    "(x-{a})*({k}*x-{scaled_b})=0",
    "x*(x-{sum})={negative_product}",
)
QUADRATIC_AFTER = (
    "x={b}",
    "{k}*x={scaled_b}",
    "x-{b}=0",
    "{k}*x+{h}={affine_b}",
    "(x-{b})^2=0",
)
RATIONAL_BEFORE = (
    "((x-{a})*(x-{b}))/(x-{c})=0",
    "(x-{a})/(x-{c})=(x-{a})/{gap_bc}",
    "((x-{a})*(x-{b}))/((x-{c})*(x-{d}))=0",
    "(x-{a})/(x-{c})=((x-{a})*(x-{b}+{k}))/({k}*(x-{c}))",
    "((x-{a})*(x-{b})+{k}*(x-{c}))/(x-{c})={k}",
    "((x-{a})*(x-{b}))/(x-{c})+{k}={k}",
)
RATIONAL_AFTER = (
    "x={b}",
    "(x-{b})/(x-{c})=0",
    "1/(x-{c})=1/{gap_bc}",
    "((x-{b})*(x-{a}))/(x-{a})=0",
    "(x-{b})/(x-{c})=(x-{b})/(x-{d})",
)
INEQUALITY_BEFORE = (
    "t*(x-{b}){rel}0",
    "t*x{rel}t*{b}",
    "(x-{b})/t{rel}0",
    "x/t+{h}{rel}{b}/t+{h}",
    "{k}*x+{h}{rel}({k}-t)*x+(t*{b}+{h})",
    "({k}*x-{scaled_b})/t+{h}{rel}{h}",
)
INEQUALITY_AFTER = (
    "x{rel}{b}",
    "x-{b}{rel}0",
    "{k}*x{rel}{scaled_b}",
    "{k}*x+{h}{rel}{affine_b}",
    "(x-{b})/{k}+{h}{rel}{h}",
)

SECTION_PATTERNS = {
    "quadratic": (QUADRATIC_BEFORE, QUADRATIC_AFTER),
    "rational": (RATIONAL_BEFORE, RATIONAL_AFTER),
    "inequality": (INEQUALITY_BEFORE, INEQUALITY_AFTER),
}
REFERENCES = {
    "quadratic": "https://openstax.org/books/elementary-algebra-2e/pages/10-1-solve-quadratic-equations-using-the-square-root-property",
    "rational": "https://openstax.org/books/elementary-algebra-2e/pages/8-6-solve-rational-equations",
    "inequality": "https://openstax.org/books/elementary-algebra-2e/pages/2-7-solve-linear-inequalities",
}


def _literal(number):
    return str(number) if number >= 0 else f"({number})"


def formula_values(a, b, c, d, k, h):
    values = {"a": a, "b": b, "c": c, "d": d, "k": k, "h": h,
              "sum": a + b, "negative_sum": -a - b, "product": a * b,
              "negative_product": -a * b, "squared_gap": (b - a)**2,
              "scaled_b": k * b, "affine_b": k * b + h, "gap_bc": b - c}
    return {name: _literal(value) for name, value in values.items()}


def _expression_key(node):
    if isinstance(node, ast.Constant):
        return ("number",)
    if isinstance(node, ast.Name):
        return ("unknown",) if node.id == "x" else ("parameter",)
    if isinstance(node, ast.UnaryOp):
        value = _expression_key(node.operand)
        if value == ("number",) or isinstance(node.op, ast.UAdd):
            return value
        return ("negative", value)
    left = _expression_key(node.left)
    right = _expression_key(node.right)
    if isinstance(node.op, ast.Sub):
        right = right if right == ("number",) else ("negative", right)
        return ("add", *sorted((left, right)))
    if isinstance(node.op, (ast.Add, ast.Mult)):
        name = "add" if isinstance(node.op, ast.Add) else "multiply"
        terms = []
        for value in (left, right):
            terms.extend(value[1:] if value[0] == name else (value,))
        return (name, *sorted(terms))
    return (type(node.op).__name__.lower(), left, right)


def _line_key(text):
    left, relation, right = split_relation(text)
    copies = tuple(sorted(_expression_key(expression_tree(value)) for value in (left, right)))
    relation_type = {"=": "equal", "<": "strict", ">": "strict", "<=": "weak", ">=": "weak"}
    return (relation_type[relation], *copies)


def structure_key(before, after):
    """Объединяет перестановки сторон и обратный порядок двух отношений."""
    return tuple(sorted((_line_key(before), _line_key(after))))


@dataclass(frozen=True)
class Form:
    form_id: str
    section: str
    before_index: int
    after_index: int
    before_pattern: str
    after_pattern: str
    weak: bool
    key: tuple

    def render(self, values, before_greater=False, after_greater=False):
        extra = "=" if self.weak else ""
        left_op = (">" if before_greater else "<") + extra
        right_op = (">" if after_greater else "<") + extra
        return self.before_pattern.format(rel=left_op, **values), self.after_pattern.format(rel=right_op, **values)


def build_catalog():
    forms = []
    known_keys = set()
    sample = formula_values(2, 5, -4, 7, 3, 8)
    for section, (before_forms, after_forms) in SECTION_PATTERNS.items():
        for i, before in enumerate(before_forms):
            for j, after in enumerate(after_forms):
                weak = section == "inequality" and (i + j) % 2 == 1
                relation = "<=" if weak else "<"
                key = structure_key(before.format(rel=relation, **sample), after.format(rel=relation, **sample))
                if key in known_keys:
                    raise ValueError(f"повтор структуры: {section}, {i + 1}, {j + 1}")
                known_keys.add(key)
                forms.append(Form(f"{section}_{i + 1}{j + 1}", section, i, j, before, after, weak, key))
    return forms
