"""Общая оценка моделей на фиксированном тесте."""

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from math import isfinite
from pathlib import Path
from statistics import mean, quantiles

from .encoding import INPUT_LENGTH, serialize_input
from .io import read_csv, write_csv, write_json
from .metrics import choose_threshold, summarize

METHOD_NAMES = {
    "python/gru": "GRU · Python",
    "python/mlp_raw": "Персептрон · Python",
    "python/mlp_structured": "Персептрон + признаки · Python",
    "lr8/mlp_raw": "Персептрон · LR8",
    "lr8/mlp_structured": "Персептрон + признаки · LR8",
}
SECTIONS = {"quadratic": "Квадратные", "rational": "Дробно-рациональные", "inequality": "Неравенства"}
PRIMARY_MODELS = {"lr8/mlp_raw", "lr8/mlp_structured", "python/gru"}


def join_scores(path, rows):
    scores = {}
    for output in read_csv(path):
        key = output["example_id"]
        value = float(output["score"])
        if key in scores or not isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"Повторная или некорректная оценка {key} в {path}")
        scores[key] = value
    absent = [row["example_id"] for row in rows if row["example_id"] not in scores]
    if absent:
        raise ValueError(f"В {path} отсутствуют оценки для {len(absent)} примеров, включая {absent[0]}")
    return [scores[row["example_id"]] for row in rows]


def _group_positions(rows, field):
    groups = defaultdict(list)
    for position, row in enumerate(rows):
        groups[row[field]].append(position)
    return groups


def _group_metrics(rows, decisions, field):
    metrics = {}
    for key, positions in _group_positions(rows, field).items():
        metrics[key] = summarize([rows[i] for i in positions], [decisions[i] for i in positions])
    return metrics


def _record_errors(rows, scores, decisions, threshold):
    samples = {}
    for row, score, decision in zip(rows, scores, decisions):
        label = int(row["label"])
        if label == decision:
            continue
        key = (row["section"], "false_acceptance" if decision else "false_rejection")
        candidate = {**row, "score": score, "threshold": threshold, "prediction": decision}
        if key not in samples or abs(score - threshold) > abs(samples[key]["score"] - threshold):
            samples[key] = candidate
    return [{**row, "error": key[1]} for key, row in sorted(samples.items())]


def data_profile(rows):
    tables = Counter((row["split"], row["section"], row["label"]) for row in rows)
    lengths = [len(serialize_input(row)) for row in rows]
    context_train = defaultdict(Counter)
    for row in rows:
        if row["split"] == "train":
            context_train[row["section"], row["context"]][int(row["label"])] += 1
    test = [row for row in rows if row["split"] == "test"]
    context_labels = []
    for row in test:
        counts = context_train.get((row["section"], row["context"]), {})
        context_labels.append(int(counts.get(1, 0) >= counts.get(0, 0)))
    return {
        "rows": len(rows),
        "forms": len({row["form_id"] for row in rows}),
        "pairs": len({row["pair_id"] for row in rows}),
        "empty_required_cells": sum(not (value or "").strip() for row in rows for value in row.values()),
        "input_length": {"min": min(lengths), "max": max(lengths), "padded": INPUT_LENGTH},
        "split_section_label_counts": [{"split": split, "section": section, "label": int(label), "rows": count}
                                       for (split, section, label), count in sorted(tables.items())],
        "context_only_lookup": {"test": summarize(test, context_labels),
                                "by_section": _group_metrics(test, context_labels, "section")},
    }


def bootstrap_effect(raw, structured, form_sections, repetitions=10000, seed=281):
    changes = defaultdict(list)
    for form, section in form_sections.items():
        changes[section].append(structured[form]["contrast_accuracy"] - raw[form]["contrast_accuracy"])
    values = list(changes.values())
    generator = random.Random(seed)
    # берём целые формы с возвращением внутри каждого раздела, сохраняя пары моделей
    bootstrap = [mean(change for group in values for change in generator.choices(group, k=len(group)))
                 for _ in range(repetitions)]
    boundaries = quantiles(bootstrap, n=40, method="inclusive")
    return {
        "difference": mean(change for group in values for change in group),
        "ci95": [boundaries[0], boundaries[-1]],
        "test_forms": len(form_sections),
        "resamples": repetitions,
        "seed": seed,
    }


def _draw_error_chart(overview, output):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    positions = list(range(len(overview)))
    labels = [METHOD_NAMES.get(name, name) for name in overview]
    figure, axes = plt.subplots(figsize=(max(8, len(labels) * 2.2), 5), layout="constrained")
    axes.bar([index - .19 for index in positions], [100 * value["false_acceptance"] for value in overview.values()],
             width=.38, label="Принят неравносильный шаг", color="#325e8c")
    axes.bar([index + .19 for index in positions], [100 * value["false_rejection"] for value in overview.values()],
             width=.38, label="Отклонён равносильный шаг", color="#bd6243")
    axes.set_xticks(positions, labels, rotation=12, ha="right")
    axes.set_ylabel("Доля случаев, %")
    axes.set_title("Ошибки на тестовых формах")
    axes.set_ylim(0, 100)
    axes.legend()
    figure.savefig(output, dpi=145)
    plt.close(figure)


def _draw_learning_curves(results, output):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    histories = sorted(results.glob("python/*/training.csv"))
    if not histories:
        return
    figure, grid = plt.subplots(1, len(histories), figsize=(4.5 * len(histories), 4.1),
                                squeeze=False, layout="constrained")
    for path, axis in zip(histories, grid[0]):
        rows = read_csv(path)
        config = json.loads(path.with_name("config.json").read_text(encoding="utf-8"))
        name = path.parent.relative_to(results).as_posix()
        epochs = [int(row["epoch"]) for row in rows]
        axis.plot(epochs, [float(row["train_loss"]) for row in rows], label="Обучение", color="#325e8c")
        axis.plot(epochs, [float(row["val_loss"]) for row in rows], label="Валидация", color="#bd6243")
        axis.axvline(config["selected_epoch"], linestyle=":", color="0.35", label="Выбранная эпоха")
        axis.set_title(METHOD_NAMES.get(name, name), fontsize=10)
        axis.set_xlabel("Эпоха")
        axis.set_ylabel("Ошибка BCE")
        axis.legend(fontsize=8)
    figure.savefig(output, dpi=145)
    plt.close(figure)


def evaluate(data_path, results, output, require_lr8=False):
    rows = read_csv(data_path)
    digest = hashlib.sha256(data_path.read_bytes()).hexdigest()
    validation = [row for row in rows if row["split"] == "val"]
    test = [row for row in rows if row["split"] == "test"]
    forms = {row["form_id"]: row["section"] for row in test}
    datasets = sorted(results.glob("*/*/predictions.csv"))
    if not datasets:
        raise ValueError(f"Прогнозы не найдены в {results}")
    found = {path.parent.relative_to(results).as_posix() for path in datasets}
    if require_lr8 and (absent := PRIMARY_MODELS - found):
        raise ValueError(f"Нет результатов основных моделей: {', '.join(sorted(absent))}")
    overall, by_section, by_form = {}, {}, {}
    predictions, errors = [], []
    for path in datasets:
        name = path.parent.relative_to(results).as_posix()
        config_path = path.with_name("config.json")
        model_digest = None
        if config_path.is_file():
            model_digest = json.loads(config_path.read_text(encoding="utf-8-sig")).get("dataset_sha256")
        if require_lr8 and name in PRIMARY_MODELS and model_digest is None:
            raise ValueError(f"Для модели {name} отсутствует SHA-256 обучающих данных")
        if model_digest is not None and model_digest.lower() != digest:
            raise ValueError(f"Модель {name} обучена на другой версии данных")
        threshold = choose_threshold(validation, join_scores(path, validation))
        scores = join_scores(path, test)
        decisions = [int(score >= threshold) for score in scores]
        overall[name] = {"threshold": threshold, **summarize(test, decisions)}
        by_section[name] = _group_metrics(test, decisions, "section")
        by_form[name] = _group_metrics(test, decisions, "form_id")
        predictions.extend({"model": name, "example_id": row["example_id"], "label": row["label"],
                            "score": score, "threshold": threshold, "prediction": decision}
                           for row, score, decision in zip(test, scores, decisions))
        errors.extend({"model": name, **row} for row in _record_errors(test, scores, decisions, threshold))

    effects = {}
    for backend in ("lr8", "python"):
        raw, structured = (f"{backend}/{name}" for name in ("mlp_raw", "mlp_structured"))
        if raw in by_form and structured in by_form:
            effects[backend] = bootstrap_effect(by_form[raw], by_form[structured], forms)

    sample_fields = list(next(iter(overall.values())))
    write_csv(output / "overall.csv", [{"model": name, **values} for name, values in overall.items()],
              ["model", *sample_fields])
    metric_fields = [field for field in sample_fields if field != "threshold"]
    write_csv(output / "by_section.csv",
              [{"model": name, "section": key, **values} for name, groups in by_section.items() for key, values in groups.items()],
              ["model", "section", *metric_fields])
    write_csv(output / "by_form.csv",
              [{"model": name, "form_id": key, "section": forms[key], **values}
               for name, groups in by_form.items() for key, values in groups.items()],
              ["model", "form_id", "section", *metric_fields])
    write_csv(output / "test_predictions.csv", predictions, list(predictions[0]))
    oracle_path = data_path.with_name("oracle.jsonl")
    solution_fields = ("before_set", "after_set")
    if oracle_path.is_file():
        proofs = {entry["example_id"]: entry for entry in
                  map(json.loads, oracle_path.read_text(encoding="utf-8").splitlines())}
        for error in errors:
            proof = proofs[error["example_id"]]
            error.update({field: proof[field] for field in solution_fields})
    write_csv(output / "error_examples.csv", errors,
              ["model", *rows[0], "score", "threshold", "prediction", "error", *solution_fields])
    write_json(output / "summary.json", {"dataset_sha256": digest, "test_forms": len(forms),
                                        "models": overall, "mlp_effect": effects})
    write_json(output / "data_profile.json", data_profile(rows))
    _draw_error_chart(overall, output / "test_errors.png")
    _draw_learning_curves(results, output / "learning_curves.png")
    for name, metrics in overall.items():
        print(f"{name}: {metrics['contrast_accuracy']:.1%} контрастных пар, {metrics['accuracy']:.1%} отдельных примеров")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/dataset.csv"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--output", type=Path, default=Path("results/evaluation"))
    parser.add_argument("--require-lr8", action="store_true", help="проверить наличие всех основных моделей")
    args = parser.parse_args()
    evaluate(args.data, args.results, args.output, args.require_lr8)


if __name__ == "__main__":
    main()
