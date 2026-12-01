"""Математический эталон для равносильности над действительными числами."""

import ast
import json
import re
from dataclasses import dataclass
from functools import lru_cache

import sympy as sp

X = sp.Symbol("x", real=True)
RELATION = re.compile(r"(<=|>=|!=|=|<|>)")
RATIONAL = re.compile(r"[+-]?\d+(?:/[1-9]\d*)?")
RESTRICTION = re.compile(r"x(<=|>=|!=|=|<|>)([+-]?\d+(?:/[1-9]\d*)?)")


class UnresolvedTransition(ValueError):
    """Вход не удаётся однозначно проверить в предметной области."""


@dataclass(frozen=True)
class TransitionResult:
    label: int
    before_set: sp.Set
    after_set: sp.Set
    active_domain: sp.Set
    before_excluded: sp.Set
    after_excluded: sp.Set


def split_relation(text):
    parts = RELATION.split(text.replace(" ", ""))
    if len(parts) != 3 or not parts[0] or not parts[2] or parts[1] == "!=":
        raise UnresolvedTransition(f"ожидалось одно отношение: {text!r}")
    return parts[0], parts[1], parts[2]


@lru_cache(maxsize=32_768)
def expression_tree(text):
    try:
        return ast.parse(text.strip().replace("^", "**"), mode="eval").body
    except SyntaxError as exc:
        raise UnresolvedTransition(f"некорректное выражение: {text!r}") from exc


def _rational(value):
    if isinstance(value, bool) or not RATIONAL.fullmatch(str(value)):
        raise UnresolvedTransition(f"ожидалось точное рациональное число: {value!r}")
    return sp.Rational(value)


@lru_cache(maxsize=24_576)
def _zeros(expr):
    if expr.is_zero:
        return sp.S.Reals
    if not expr.has(X):
        return sp.S.EmptySet
    numerator = sp.cancel(expr).as_numer_denom()[0]
    try:
        polynomial = sp.Poly(numerator, X)
    except sp.PolynomialError as exc:
        raise UnresolvedTransition(f"не определены точные корни {expr}") from exc
    if polynomial.is_zero:
        return sp.S.Reals
    if polynomial.degree() == 0:
        return sp.S.EmptySet
    if polynomial.degree() == 1:
        a, b = polynomial.all_coeffs()
        return sp.FiniteSet(-b / a)
    if polynomial.degree() == 2:
        a, b, c = polynomial.all_coeffs()
        discriminant = b**2 - 4 * a * c
        if discriminant < 0:
            return sp.S.EmptySet
        root = sp.sqrt(discriminant)
        return sp.FiniteSet((-b - root) / (2 * a), (-b + root) / (2 * a))
    result = sp.solveset(numerator, X, domain=sp.S.Reals)
    if not isinstance(result, sp.FiniteSet) and result != sp.S.EmptySet:
        raise UnresolvedTransition(f"не определены точные корни {expr}")
    return result


def _expression(node, parameters, denominators):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return sp.Integer(node.value)
    if isinstance(node, ast.Name):
        if node.id == "x":
            return X
        if node.id in parameters:
            return parameters[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = _expression(node.operand, parameters, denominators)
        return -operand if isinstance(node.op, ast.USub) else operand
    if isinstance(node, ast.BinOp):
        left = _expression(node.left, parameters, denominators)
        right = _expression(node.right, parameters, denominators)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            # знаменатель учитывается до того, как SymPy сократит дробь
            denominators.append(right)
            return left / right
        if isinstance(node.op, ast.Pow) and right.is_Integer and right.is_nonnegative:
            return left**right
    raise UnresolvedTransition(f"неподдерживаемая часть выражения: {ast.dump(node)}")


@lru_cache(maxsize=24_576)
def _relation_values(text, parameter_items):
    left, relation, right = split_relation(text)
    parameters = dict(parameter_items)
    denominators = []
    lhs = _expression(expression_tree(left), parameters, denominators)
    rhs = _expression(expression_tree(right), parameters, denominators)
    excluded = sp.Union(*(_zeros(d) for d in denominators))
    return lhs - rhs, relation, excluded


def _relation_set(boundary, relation):
    if relation == "=":
        return sp.FiniteSet(boundary)
    if relation == "!=":
        return sp.S.Reals - sp.FiniteSet(boundary)
    if relation in ("<", "<="):
        return sp.Interval(-sp.oo, boundary, right_open=relation == "<")
    return sp.Interval(boundary, sp.oo, left_open=relation == ">")


@lru_cache(maxsize=24_576)
def _solution_sets(expr, relation):
    if relation == "=":
        return _zeros(expr)
    polynomial = sp.Poly(expr, X)
    if polynomial.degree() > 1:
        raise UnresolvedTransition(f"неравенство должно быть линейным: {expr}")
    coefficient = polynomial.nth(1)
    constant = polynomial.nth(0)
    if coefficient == 0:
        verified = {"<": constant < 0, "<=": constant <= 0,
                    ">": constant > 0, ">=": constant >= 0}[relation]
        return sp.S.Reals if verified else sp.S.EmptySet
    if coefficient < 0:
        relation = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}[relation]
    return _relation_set(-constant / coefficient, relation)


def solve_transition(before, after, context):
    """Возвращает точные множества решений и метку перехода в заданном контексте."""
    if isinstance(context, str):
        context = json.loads(context)
    parameters = tuple(sorted((name, _rational(value))
                              for name, value in context.get("parameters", {}).items()))
    if any(name == "x" or not name.isidentifier() for name, _ in parameters):
        raise UnresolvedTransition("недопустимое имя параметра")
    restrictions = []
    for text in context.get("restrictions", []):
        matched = RESTRICTION.fullmatch(text.replace(" ", ""))
        if not matched:
            raise UnresolvedTransition(f"некорректное ограничение: {text!r}")
        relation, bound = matched.groups()
        restrictions.append(_relation_set(_rational(bound), relation))
    before_expr, before_relation, before_excluded = _relation_values(before, parameters)
    after_expr, after_relation, after_excluded = _relation_values(after, parameters)
    domain = sp.Intersection(sp.S.Reals, *restrictions) - before_excluded
    if domain == sp.S.EmptySet:
        raise UnresolvedTransition("пустая активная область")
    new_domain = domain - after_excluded
    before_set = domain & _solution_sets(before_expr, before_relation)
    after_set = (new_domain & _solution_sets(after_expr, after_relation)
                 if new_domain != sp.S.EmptySet else sp.S.EmptySet)
    return TransitionResult(int(before_set == after_set), before_set, after_set,
                            domain, before_excluded, after_excluded)
