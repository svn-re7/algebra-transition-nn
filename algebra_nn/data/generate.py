"""Сборка воспроизводимого корпуса с точными метками и проверками схемы."""

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import sympy

from .catalog import REFERENCES, build_catalog, formula_values, structure_key
from .oracle import solve_transition


FIELDS = ("example_id", "pair_id", "form_id", "section", "pair_type", "before", "after", "context", "label", "split")
PAIR_COUNTS = {"contrast": 30, "control_positive": 5, "control_negative": 5}
FORM_COUNTS = {"train": 16, "val": 4, "test": 10}
DIGITS = tuple(range(-9, 10))
SEED = 61121


def _context(parameters=None, restrictions=()):
    value = {"parameters": parameters or {}, "restrictions": sorted(restrictions)}
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, sort_keys=True)


def _digits_like(value, excluded):
    return [digit for digit in DIGITS if digit not in excluded and (digit < 0) == (value < 0)]


def _equation_contexts(rng, a, b, c, d, pair_type, flavor):
    if flavor == "exclude":
        excluded = {a, b, c, d}
        choices = _digits_like(a, excluded)
        if pair_type == "contrast":
            return [(1, _context(restrictions=[f"x!={a}"])),
                    (0, _context(restrictions=[f"x!={rng.choice(choices)}"]))]
        alternatives = rng.sample(choices, 3)
        shared = a if pair_type == "control_positive" else alternatives[0]
        label = int(pair_type == "control_positive")
        return [(label, _context(restrictions=[f"x!={shared}", f"x!={other}"]))
                for other in alternatives[1:]]

    if flavor == "lower":
        sign = ">="
        positive = list(range(a + 1, b + 1))
        negative = [a - 2, a - 1, a]
    else:
        sign = "<="
        positive = list(range(b, a))
        negative = [a, a + 1, a + 2]
    if pair_type == "contrast":
        choices = [(1, rng.choice(positive)), (0, rng.choice(negative))]
    else:
        label = int(pair_type == "control_positive")
        choices = [(label, bound) for bound in rng.sample(positive if label else negative, 2)]
    return [(label, _context(restrictions=[f"x{sign}{bound}"])) for label, bound in choices]


def _equation_pair(rng, form, index, pair_type):
    flavor = "exclude"
    if pair_type == "contrast" and index >= 18:
        flavor = "lower" if index % 2 == 0 else "upper"
    elif pair_type != "contrast" and index % 5 == 4:
        flavor = "lower" if form.before_index % 2 == 0 else "upper"
    a = rng.choice(DIGITS)
    roots = [digit for digit in DIGITS if abs(a - digit) >= 3]
    if flavor == "lower":
        a = rng.choice(DIGITS[:-3])
        roots = [digit for digit in DIGITS if digit >= a + 3]
    elif flavor == "upper":
        a = rng.choice(DIGITS[3:])
        roots = [digit for digit in DIGITS if digit <= a - 3]
    b = rng.choice(roots)
    poles = [digit for digit in DIGITS if digit not in {a, b}]
    c, d = rng.sample(poles, 2)
    k = rng.randint(2, 7)
    h = rng.choice([digit for digit in DIGITS if digit != 0])
    before, after = form.render(formula_values(a, b, c, d, k, h))
    # обратный переход входит в ту же структурную группу
    if index % 2 and (form.section != "rational" or form.after_index != 3):
        before, after = after, before
    contexts = _equation_contexts(rng, a, b, c, d, pair_type, flavor)
    return before, after, contexts


def _inequality_pair(rng, form, index, pair_type):
    b = rng.choice(DIGITS)
    k = rng.randint(2, 7)
    h = rng.choice([digit for digit in DIGITS if digit != 0])
    before_greater = (index // 2 + form.before_index) % 2 == 1
    aligned = (index + form.before_index + form.after_index) % 2 == 0
    before, after = form.render(formula_values(0, b, -4, 7, k, h),
                                before_greater, before_greater if aligned else not before_greater)
    same = 1 if aligned else -1
    if pair_type == "contrast":
        magnitude = rng.randint(1, 9)
        choices = [(1, same * magnitude), (0, -same * magnitude)]
    else:
        label = int(pair_type == "control_positive")
        sign = same if label else -same
        choices = [(label, sign * magnitude) for magnitude in rng.sample(range(1, 10), 2)]
    if index % 3 == 2:
        before, after = after, before
    return before, after, [(label, _context(parameters={"t": value})) for label, value in choices]


def _split_catalog(forms, rng):
    divisions = {}
    for section in REFERENCES:
        pool = [form for form in forms if form.section == section]
        rng.shuffle(pool)
        start = 0
        for split, amount in FORM_COUNTS.items():
            for form in pool[start:start + amount]:
                divisions[form.form_id] = split
            start += amount
    return divisions


def _verify_dataset(records, forms, divisions):
    if len(records) != 7_200 or len(forms) != 90:
        raise ValueError("неверный размер итогового набора")
    members = defaultdict(list)
    for row in records:
        members[row["pair_id"]].append(row)
    actual = Counter()
    for pair in members.values():
        first = pair[0]
        common = ("before", "after", "form_id", "section", "split", "pair_type")
        if len(pair) != 2 or any(first[name] != pair[1][name] for name in common):
            raise ValueError(f"несогласованная пара {first['pair_id']}")
        if first["context"] == pair[1]["context"]:
            raise ValueError(f"совпавшие контексты {first['pair_id']}")
        expected = {"contrast": 1, "control_positive": 2, "control_negative": 0}
        if sum(row["label"] for row in pair) != expected[first["pair_type"]]:
            raise ValueError(f"несогласованные метки {first['pair_id']}")
        actual[first["form_id"], first["pair_type"]] += 1
    for form in forms:
        for pair_type, expected in PAIR_COUNTS.items():
            if actual[form.form_id, pair_type] != expected:
                raise ValueError(f"неверный баланс пар {form.form_id}")
    split_counts = Counter((form.section, divisions[form.form_id]) for form in forms)
    if any(split_counts[section, split] != amount for section in REFERENCES
           for split, amount in FORM_COUNTS.items()):
        raise ValueError("неверное разбиение форм")


def _audit_rows(records, forms, divisions, discarded, seed, digest):
    audit = {"seed": seed, "sympy_version": sympy.__version__, "dataset_sha256": digest,
             "rows": len(records), "pairs": len(records) // 2, "forms": len(forms),
             "discarded_candidates": dict(discarded), "splits": {}}
    for split in FORM_COUNTS:
        audit["splits"][split] = {}
        for section in REFERENCES:
            subset = [r for r in records if r["split"] == split and r["section"] == section]
            lengths = [len(r["before"]) + len(r["after"]) + len(r["context"]) for r in subset]
            contexts = Counter()
            for row in subset:
                context = json.loads(row["context"])
                if section == "inequality":
                    signature = "positive" if context["parameters"]["t"] > 0 else "negative"
                else:
                    signature = ",".join(text[1:3] for text in context["restrictions"])
                contexts[signature, row["label"]] += 1
            audit["splits"][split][section] = {
                "forms": sum(f.section == section and divisions[f.form_id] == split for f in forms),
                "rows": len(subset), "labels": dict(Counter(r["label"] for r in subset)),
                "pair_types": {kind: sum(r["pair_type"] == kind for r in subset) // 2 for kind in PAIR_COUNTS},
                "summed_source_length": {"min": min(lengths), "max": max(lengths)},
                "context_type_by_label": {key: {str(label): contexts[key, label] for label in (0, 1)}
                                          for key in sorted({key for key, _ in contexts})},
            }
    return audit


def _write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def generate(output, seed=SEED):
    rng = random.Random(seed)
    forms = build_catalog()
    divisions = _split_catalog(forms, rng)
    records = []
    prototypes = []
    comparisons = []
    discarded = Counter()
    keys = set()
    for form in forms:
        split = divisions[form.form_id]
        prototypes.append({"form_id": form.form_id, "section": form.section, "split": split,
                           "before_pattern": form.before_pattern, "after_pattern": form.after_pattern,
                           "relation_kind": "weak" if form.weak else "strict" if form.section == "inequality" else "equality",
                           "structure_key": form.key, "method": "author_generated",
                           "reference": REFERENCES[form.section]})
        pair_types = [kind for kind, count in PAIR_COUNTS.items() for _ in range(count)]
        for index, pair_type in enumerate(pair_types):
            builder = _inequality_pair if form.section == "inequality" else _equation_pair
            for _ in range(250):
                before, after, variants = builder(rng, form, index, pair_type)
                row_keys = [(before, after, context) for _, context in variants]
                if any(key in keys for key in row_keys):
                    discarded["duplicate_transition_context"] += 1
                    continue
                if structure_key(before, after) != form.key:
                    raise ValueError(f"изменился ключ формы {form.form_id}: {before}, {after}")
                break
            else:
                raise ValueError(f"исчерпаны варианты {form.form_id}, пара {index + 1}")

            keys.update(row_keys)
            rng.shuffle(variants)
            pair_id = f"{form.form_id}_p{index + 1:02}"
            for member, (expected, context) in enumerate(variants, start=1):
                result = solve_transition(before, after, context)
                if result.label != expected:
                    raise ValueError(f"несовпадение математической проверки {pair_id}: {before}, {after}, {context}, {result}")
                example_id = f"{pair_id}_{member}"
                records.append(dict(example_id=example_id, pair_id=pair_id, form_id=form.form_id,
                                    section=form.section, pair_type=pair_type, before=before,
                                    after=after, context=context, label=result.label, split=split))
                comparisons.append(dict(example_id=example_id, active_domain=str(result.active_domain),
                                        before_excluded=str(result.before_excluded), after_excluded=str(result.after_excluded),
                                        before_set=str(result.before_set), after_set=str(result.after_set)))
    _verify_dataset(records, forms, divisions)

    output.mkdir(parents=True, exist_ok=True)
    rng.shuffle(records)
    csv_path = output / "dataset.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    _write_json(output / "forms.json", prototypes)
    with (output / "oracle.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for result in comparisons:
            handle.write(json.dumps(result, ensure_ascii=True, separators=(",", ":")) + "\n")
    audit = _audit_rows(records, forms, divisions, discarded, seed, digest)
    _write_json(output / "audit.json", audit)
    return audit


def main(argv=None):
    parser = argparse.ArgumentParser(description="Сгенерировать и точно проверить 7 200 алгебраических примеров.")
    parser.add_argument("--output", type=Path, default=Path("data"))
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    audit = generate(args.output, args.seed)
    print(f"Форм: {audit['forms']}. Пар: {audit['pairs']}. Примеров: {audit['rows']}.")


if __name__ == "__main__":
    main()
