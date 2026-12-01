import csv
import json
from math import nextafter

import pytest

from algebra_nn.encoding import INPUT_LENGTH, INPUT_SIZE, encode_tokens, feature_vector, serialize_input
from algebra_nn.evaluate import bootstrap_effect, join_scores
from algebra_nn.export_lr8 import export_rows
from algebra_nn.freeze import changed_position
from algebra_nn.metrics import choose_threshold, summarize


def example(label=1, excluded=0, **extra):
    return {
        "before": "x*(x-1)=0",
        "after": "x-1=0",
        "context": json.dumps({"parameters": {}, "restrictions": [f"x!={excluded}"]}),
        "example_id": f"row_{excluded}",
        "label": label,
        "pair_id": "pair",
        "pair_type": "contrast",
        **extra,
    }


def test_same_information_with_and_without_structure():
    valid, invalid = example(), example(label=0, excluded=2)
    raw = feature_vector(valid, structured=False)
    structured = feature_vector(valid, structured=True)
    assert len(raw) == len(structured) == INPUT_SIZE
    assert raw[:INPUT_LENGTH] == structured[:INPUT_LENGTH]
    assert raw[INPUT_LENGTH:] == [0] * (INPUT_SIZE - INPUT_LENGTH)
    assert structured[-2:] == [1, 1]
    assert feature_vector(invalid, structured=True)[-2:] == [1, 0]
    assert feature_vector({**valid, "label": 0, "form_id": "other", "split": "test"}, True) == structured


def test_freezing_changes_one_position_and_preserves_a_signed_parameter():
    valid = example(context='{"parameters":{"a":3},"restrictions":[]}')
    invalid = example(context='{"parameters":{"a":-3},"restrictions":[]}')
    assert "a=+3" in serialize_input(valid)
    position = changed_position(valid, invalid)
    assert position is not None
    assert sum(a != b for a, b in zip(encode_tokens(valid), encode_tokens(invalid))) == 1
    assert serialize_input(invalid)[position] == "-"


def test_export_has_expected_headers_and_numeric_values(tmp_path):
    rows = [example(), example(label=0, excluded=2)]
    export_rows(rows, tmp_path, "test")
    path = tmp_path / "mlp_structured" / "test.csv"
    with path.open(newline="") as stream:
        data = list(csv.reader(stream))
    assert data[0] == [f"x{i}" for i in range(1, INPUT_SIZE + 1)] + ["d1"]
    assert [int(row[-1]) for row in data[1:]] == [1, 0]
    assert [float(value) for value in data[1][:-1]] == pytest.approx(feature_vector(rows[0], True))
    assert (path.parent / "example_ids_test.txt").read_text().splitlines() == [row["example_id"] for row in rows]


def test_threshold_honors_strict_lower_bound():
    rows = [example(label=0, excluded=2), example()]
    assert choose_threshold(rows, [.6, .9]) == nextafter(.6, 1.)
    assert choose_threshold(rows, [.4, .45]) == .45
    assert choose_threshold(rows, [.4, .8]) == .5


def test_metrics_distinguish_pair_accuracy_and_control_stability():
    rows = [example(), example(label=0, excluded=2),
            example(pair_type="control_positive", pair_id="control"),
            example(pair_type="control_positive", pair_id="control", excluded=1)]
    metrics = summarize(rows, [1, 0, 1, 0])
    assert metrics["contrast_accuracy"] == 1
    assert metrics["control_accuracy"] == 0
    assert metrics["control_change_rate"] == 1
    assert metrics["false_acceptance"] == 0
    assert metrics["false_rejection"] == pytest.approx(1 / 3)


def test_join_checks_unique_ids_and_preserves_dataset_order(tmp_path):
    path = tmp_path / "predictions.csv"
    path.write_text("example_id,score\nrow_2,0.2\nrow_0,0.9\n")
    assert join_scores(path, [example(), example(excluded=2)]) == [.9, .2]
    with pytest.raises(ValueError):
        join_scores(path, [example(excluded=3)])
    path.write_text("example_id,score\nrow_0,0.2\nrow_0,0.9\n")
    with pytest.raises(ValueError):
        join_scores(path, [example()])
    path.write_text("example_id,score\nrow_0,1.1\n")
    with pytest.raises(ValueError):
        join_scores(path, [example()])


def test_paired_bootstrap_resamples_forms():
    forms = {"a": "quadratic", "b": "rational"}
    raw = {key: {"contrast_accuracy": .25} for key in forms}
    structured = {key: {"contrast_accuracy": .75} for key in forms}
    effect = bootstrap_effect(raw, structured, forms, repetitions=80)
    assert effect["difference"] == .5
    assert effect["ci95"] == [.5, .5]
