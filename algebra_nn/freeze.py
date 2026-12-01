"""Подбор переходов и графики для метода замораживания."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .encoding import serialize_input
from .evaluate import METHOD_NAMES, SECTIONS, join_scores
from .export_lr8 import export_rows
from .io import read_csv, write_csv
from .metrics import CONTROL_TYPES


def changed_position(first, second):
    one, two = serialize_input(first), serialize_input(second)
    if len(one) != len(two) or one.split("|")[:2] != two.split("|")[:2]:
        return None
    positions = [index for index, (left, right) in enumerate(zip(one, two)) if left != right]
    if len(positions) != 1:
        return None
    index = positions[0]
    symbols = {one[index], two[index]}
    if symbols <= set("0123456789") or symbols == {"+", "-"}:
        return index
    return None


def _position_for_section(pair):
    if len(pair) != 2 or (position := changed_position(*pair)) is None:
        return None
    first, second = pair
    sequence = serialize_input(first)
    if first["section"] == "inequality":
        if first["pair_type"] == "contrast" and {sequence[position], serialize_input(second)[position]} != {"+", "-"}:
            return None
    else:
        restriction = sequence[:position].rsplit(":", 1)[-1].rsplit("&", 1)[-1]
        if not restriction.startswith("x!="):
            return None
    return position


def select_cases(rows):
    from .data.oracle import solve_transition

    pairs = defaultdict(list)
    for row in rows:
        if row["split"] == "test":
            pairs[row["pair_id"]].append(row)

    cases = []
    for section in SECTIONS:
        groups = []
        seen_forms = set()
        for pair in pairs.values():
            first = pair[0]
            if first["section"] != section or first["pair_type"] != "contrast" or first["form_id"] in seen_forms:
                continue
            if (position := _position_for_section(pair)) is not None:
                groups.append((pair, position))
                seen_forms.add(first["form_id"])
                if len(groups) == 2:
                    break
        for pair in pairs.values():
            first = pair[0]
            if first["section"] == section and first["pair_type"] in CONTROL_TYPES:
                if (position := _position_for_section(pair)) is not None:
                    groups.append((pair, position))
                    break
        if len(groups) != 3:
            raise ValueError(f"Не хватает пар с одним изменяемым входом в разделе {section}")

        for number, (pair, position) in enumerate(groups, 1):
            for record in sorted(pair, key=lambda row: serialize_input(row)[position]):
                oracle = solve_transition(record["before"], record["after"], record["context"])
                if int(oracle.label) != int(record["label"]):
                    raise ValueError(f"Метка расходится с эталоном в {record['example_id']}")
                cases.append({**record, "sweep_id": f"{section}_{number}",
                              "input_position": position + 1, "symbol": serialize_input(record)[position]})
    return cases


def prepare(data_path, cases_path, export_directory):
    cases = select_cases(read_csv(data_path))
    write_csv(cases_path, cases, list(cases[0]))
    export_rows(cases, export_directory, "freeze")
    print(f"Замораживание: {len(cases) // 2} переходов, {len(cases)} примеров")


def _context_label(row):
    sequence = serialize_input(row).rsplit("|", 1)[1]
    return sequence.replace(":", " ").strip()


def _render(sections, scored, out):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.lines import Line2D

    for section, cases in sections.items():
        sweeps = defaultdict(list)
        for row in cases:
            sweeps[row["sweep_id"]].append(row)
        figure, axes = plt.subplots(1, len(sweeps), figsize=(12, 4.7), sharey=True, layout="constrained")
        for pair, axis in zip(sweeps.values(), axes):
            axis.plot([0, 1], [int(row["label"]) for row in pair], "k--o", label="SymPy")
            for name, info in scored.items():
                line, = axis.plot([0, 1], [info["scores"][row["example_id"]] for row in pair], "o-",
                                  label=METHOD_NAMES.get(name, name))
                axis.axhline(info["threshold"], linestyle=":", linewidth=.8, color=line.get_color())
            axis.set_xticks([0, 1], [_context_label(row) for row in pair], fontsize=8)
            kind = "Контроль" if pair[0]["pair_type"] in CONTROL_TYPES else "Контраст"
            axis.set_title(f"{kind} · {pair[0]['form_id']}\n{pair[0]['before']} → {pair[0]['after']}", fontsize=9, wrap=True)
            axis.set_xlabel("Состояние условия")
            axis.grid(axis="y", alpha=.2)
        axes[0].set_ylabel("Оценка равносильности")
        handles, labels = axes[-1].get_legend_handles_labels()
        axes[-1].legend([*handles, Line2D([], [], linestyle=":", color="0.35")],
                        [*labels, "Порог (цвет сети)"], fontsize=8, loc="best")
        figure.suptitle(f"Метод замораживания · {SECTIONS[section]}")
        figure.savefig(out / f"{section}.png", dpi=145)
        plt.close(figure)


def evaluate(cases_path, results, metrics_path, require_lr8=False):
    cases = read_csv(cases_path)
    overview = json.loads(Path(metrics_path).read_text(encoding="utf-8"))["models"]
    scored = {}
    for path in sorted(results.glob("*/*/freeze_scores.csv")):
        name = path.parent.relative_to(results).as_posix()
        scores = join_scores(path, cases)
        scored[name] = {"threshold": overview[name]["threshold"],
                        "scores": {row["example_id"]: score for row, score in zip(cases, scores)}}
    if not scored:
        raise ValueError("Оценки для замораживания не найдены")
    if require_lr8 and (absent := {"lr8/mlp_raw", "lr8/mlp_structured"} - scored.keys()):
        raise ValueError(f"Нет результатов замораживания: {', '.join(sorted(absent))}")

    sections = {section: [row for row in cases if row["section"] == section] for section in SECTIONS}
    evidence = []
    for name, info in scored.items():
        for row in cases:
            score = info["scores"][row["example_id"]]
            evidence.append({**row, "model": name, "score": score, "threshold": info["threshold"],
                             "prediction": int(score >= info["threshold"])})
    write_csv(Path(cases_path).parent / "measurements.csv", evidence, list(evidence[0]))
    _render(sections, scored, Path(cases_path).parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "evaluate"))
    parser.add_argument("--data", type=Path, default=Path("data/dataset.csv"))
    parser.add_argument("--cases", type=Path, default=Path("results/freeze/cases.csv"))
    parser.add_argument("--export", type=Path, default=Path("data/lr8"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--metrics", type=Path, default=Path("results/evaluation/summary.json"))
    parser.add_argument("--require-lr8", action="store_true", help="проверить наличие обеих версий LR8")
    args = parser.parse_args()
    if args.stage == "prepare":
        prepare(args.data, args.cases, args.export)
    else:
        evaluate(args.cases, args.results, args.metrics, args.require_lr8)


if __name__ == "__main__":
    main()
