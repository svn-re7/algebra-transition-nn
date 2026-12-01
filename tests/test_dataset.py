import csv
import hashlib
import json
import unittest
from collections import Counter, defaultdict
from pathlib import Path

import sympy as sp

from algebra_nn.data.catalog import build_catalog, structure_key
from algebra_nn.data.generate import FORM_COUNTS, PAIR_COUNTS
from algebra_nn.data.oracle import UnresolvedTransition, solve_transition
from algebra_nn.encoding import feature_vector
from algebra_nn.freeze import select_cases


class TestExactTransitions(unittest.TestCase):
    def test_domain_survives_cancellation(self):
        comparison = solve_transition("(x-1)/(x-1)=x", "x=1", {"restrictions": []})
        self.assertEqual(comparison.before_excluded, sp.FiniteSet(1))
        self.assertEqual(comparison.before_set, sp.S.EmptySet)
        self.assertEqual(comparison.after_set, sp.S.EmptySet)
        self.assertEqual(comparison.label, 1)

    def test_new_denominator_removes_solution(self):
        comparison = solve_transition("(x-1)*(x-2)=0", "(x-2)*(x-1)/(x-1)=0", {})
        self.assertEqual(comparison.after_excluded, sp.FiniteSet(1))
        self.assertEqual(comparison.before_set, sp.FiniteSet(1, 2))
        self.assertEqual(comparison.after_set, sp.FiniteSet(2))
        self.assertEqual(comparison.label, 0)
        guarded = solve_transition("(x-1)*(x-2)=0", "(x-2)*(x-1)/(x-1)=0", {"restrictions": ["x!=1"]})
        self.assertEqual(guarded.label, 1)

    def test_literal_rational_condition_and_sign(self):
        context = {"parameters": {"t": "-1/2"}, "restrictions": ["x!=1/2"]}
        comparison = solve_transition("t*x<0", "x>0", context)
        self.assertEqual(comparison.label, 1)
        self.assertFalse(comparison.before_set.contains(sp.Rational(1, 2)))
        self.assertTrue(comparison.before_set.contains(sp.Rational(1, 3)))
        self.assertEqual(solve_transition("t*x<0", "x<0", context).label, 0)

    def test_reject_empty_active_domain(self):
        with self.assertRaises(UnresolvedTransition):
            solve_transition("x=1", "x=2", {"restrictions": ["x<1", "x>=1"]})

    def test_groups_include_reversed_transitions(self):
        self.assertEqual(structure_key("(x-3)*(x-5)=0", "x=5"),
                         structure_key("5=x", "0=(x-6)*(x-4)"))
        self.assertEqual(structure_key("t*(x-3)<0", "x>3"),
                         structure_key("3<x", "0>t*(x-7)"))
        self.assertNotEqual(structure_key("t*(x-3)<0", "x>3"),
                            structure_key("t*(x-3)<=0", "x>=3"))


class TestDatasetArtifact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).resolve().parents[1] / "data"
        cls.csv_path = folder / "dataset.csv"
        with cls.csv_path.open(encoding="utf-8", newline="") as handle:
            cls.rows = list(csv.DictReader(handle))
        cls.audit = json.loads((folder / "audit.json").read_text(encoding="utf-8"))
        cls.forms = {form.form_id: form for form in build_catalog()}

    def test_complete_pairs_and_grouped_splits(self):
        self.assertEqual(len(self.rows), 7200)
        self.assertEqual(len(self.forms), 90)
        self.assertEqual(len({form.key for form in self.forms.values()}), 90)
        self.assertEqual(len({(r["before"], r["after"], r["context"]) for r in self.rows}), 7200)
        pairs = defaultdict(list)
        forms_per_split = defaultdict(set)
        splits_per_form = defaultdict(set)
        for row in self.rows:
            pairs[row["pair_id"]].append(row)
            forms_per_split[row["section"], row["split"]].add(row["form_id"])
            splits_per_form[row["form_id"]].add(row["split"])
            self.assertEqual(structure_key(row["before"], row["after"]), self.forms[row["form_id"]].key)
        self.assertTrue(all(len(splits) == 1 for splits in splits_per_form.values()))
        self.assertEqual(len(pairs), 3600)
        per_form = defaultdict(Counter)
        for pair in pairs.values():
            self.assertEqual(len(pair), 2)
            first, second = pair
            self.assertEqual((first["before"], first["after"]), (second["before"], second["after"]))
            self.assertNotEqual(first["context"], second["context"])
            self.assertEqual(sorted([first["label"], second["label"]]),
                             {"contrast": ["0", "1"], "control_negative": ["0", "0"],
                              "control_positive": ["1", "1"]}[first["pair_type"]])
            per_form[first["form_id"]][first["pair_type"]] += 1
        self.assertTrue(all(dict(counter) == PAIR_COUNTS for counter in per_form.values()))
        self.assertEqual(len(forms_per_split), 9)
        for (_, split), forms in forms_per_split.items():
            self.assertEqual(len(forms), FORM_COUNTS[split])
        self.assertEqual(self.audit["dataset_sha256"], hashlib.sha256(self.csv_path.read_bytes()).hexdigest())

    def test_exact_labels_and_sign_balance(self):
        signs = defaultdict(Counter)
        sampled = set()
        for row in self.rows:
            if row["form_id"] not in sampled:
                result = solve_transition(row["before"], row["after"], row["context"])
                self.assertEqual(result.label, int(row["label"]))
                sampled.add(row["form_id"])
            if row["section"] == "inequality" and row["pair_type"] == "contrast":
                coefficient = json.loads(row["context"])["parameters"]["t"]
                signs[row["form_id"]][row["label"], coefficient > 0] += 1
        self.assertEqual(len(sampled), 90)
        self.assertEqual(len(signs), 30)
        self.assertTrue(all(len(counter) == 4 and set(counter.values()) == {15} for counter in signs.values()))

    def test_freezing_uses_one_input_and_preserves_the_split(self):
        groups = defaultdict(list)
        for row in select_cases(self.rows):
            self.assertEqual(row["split"], "test")
            groups[row["sweep_id"]].append(row)
        self.assertEqual(len(groups), 9)
        for rows in groups.values():
            first, second = rows
            features = [feature_vector(row, structured=False) for row in rows]
            changes = [index for index, (left, right) in enumerate(zip(*features), 1) if left != right]
            self.assertEqual(changes, [first["input_position"]])
            self.assertEqual(changes, [second["input_position"]])
            if first["section"] == "inequality" and first["pair_type"] == "contrast":
                self.assertEqual({row["symbol"] for row in rows}, {"+", "-"})
