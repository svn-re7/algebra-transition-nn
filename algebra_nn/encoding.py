"""Общее представление входа для Python и нейросимулятора."""

import ast
import json
import re
from fractions import Fraction
from functools import lru_cache

INPUT_LENGTH = 120
RELATIONS = ("!=", "<=", ">=", "=", "<", ">")
ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_()+-*/^=<>!&:|"
TOKEN_IDS = {character: index for index, character in enumerate(ALPHABET, 1)}
VOCAB_SIZE = len(TOKEN_IDS) + 1
STRUCTURED_SIZE = len(RELATIONS) + 5
INPUT_SIZE = INPUT_LENGTH + STRUCTURED_SIZE

_TRANSLATION = str.maketrans({"−": "-", "≤": "<=", "≥": ">=", "≠": "!=", "·": "*"})
_RELATION = re.compile(r"!=|<=|>=|=|<|>")


def _compact(value):
    return "".join(value.translate(_TRANSLATION).split()).replace("**", "^")


def context_fields(row):
    context = json.loads(row["context"])
    parameters = {name: Fraction(str(value)) for name, value in context["parameters"].items()}
    restrictions = []
    for restriction in context["restrictions"]:
        normalized = _compact(restriction)
        comparison = _RELATION.search(normalized)
        if comparison is None or normalized[:comparison.start()] != "x":
            raise ValueError(f"Неизвестный формат ограничения {restriction!r}")
        value = Fraction(normalized[comparison.end():])
        restrictions.append((comparison.group(), value))
    return parameters, restrictions


def _signed(value):
    return f"+{value}" if value >= 0 else str(value)


def serialize_input(row):
    parameters, restrictions = context_fields(row)
    assignments = "&".join(f"{name}={_signed(value)}" for name, value in sorted(parameters.items()))
    bounds = "&".join(f"x{relation}{value}" for relation, value in sorted(restrictions))
    return f"{_compact(row['before'])}|{_compact(row['after'])}|{assignments}:{bounds}"


def encode_tokens(row):
    sequence = serialize_input(row)
    if len(sequence) > INPUT_LENGTH:
        raise ValueError(f"Запись длиннее {INPUT_LENGTH} символов: {sequence}")
    try:
        tokens = [TOKEN_IDS[character] for character in sequence]
    except KeyError as error:
        raise ValueError(f"Символ {error.args[0]!r} вне входного алфавита") from error
    return tokens + [0] * (INPUT_LENGTH - len(tokens))


def _factor_nodes(node, explicit=False):
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
        return _factor_nodes(node.left, explicit=True) | _factor_nodes(node.right, explicit=True)
    if isinstance(node, ast.UnaryOp):
        return _factor_nodes(node.operand, explicit)
    if explicit and any(isinstance(item, ast.Name) and item.id == "x" for item in ast.walk(node)):
        return {ast.dump(node): node}
    return {}


@lru_cache(maxsize=16384)
def _common_factors(relation):
    sides = _RELATION.split(relation)
    if len(sides) != 2:
        raise ValueError(f"Ожидалось одно отношение: {relation}")
    nonzero_sides = [side for side in sides if side != "0"]
    factors = [_factor_nodes(ast.parse(side.replace("^", "**"), mode="eval").body) for side in nonzero_sides]
    if not factors:
        return {}
    common = set.intersection(*(set(side) for side in factors))
    return {key: factors[0][key] for key in common}


def _substitute(node, values):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return Fraction(node.value)
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.UnaryOp):
        operand = _substitute(node.operand, values)
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return -operand
    if isinstance(node, ast.BinOp):
        left, right = _substitute(node.left, values), _substitute(node.right, values)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow) and right.denominator == 1:
            return left ** right.numerator
    raise ValueError("Неподдерживаемое выражение множителя")


def structured_features(row):
    parameters, restrictions = context_fields(row)
    before = _common_factors(_compact(row["before"]))
    after = _common_factors(_compact(row["after"]))
    changed = (before | after)
    candidates = [changed[key] for key in before.keys() ^ after.keys()]
    excluded_hits_factor = False
    # проверяем только явно записанные множители подстановкой значения из входного условия
    for relation, value in restrictions:
        if relation != "!=":
            continue
        for factor in candidates:
            try:
                excluded_hits_factor |= _substitute(factor, parameters | {"x": value}) == 0
            except ZeroDivisionError:
                continue

    counts = [sum(kind == relation for kind, _ in restrictions) for relation in RELATIONS]
    counts.extend(sum((value > 0) - (value < 0) == sign for value in parameters.values()) for sign in (-1, 0, 1))
    return [count / (1 + count) for count in counts] + [float(bool(candidates)), float(excluded_hits_factor)]


def feature_vector(row, structured):
    digits = [token / (VOCAB_SIZE - 1) for token in encode_tokens(row)]
    extra = structured_features(row) if structured else [0.] * STRUCTURED_SIZE
    return digits + extra
