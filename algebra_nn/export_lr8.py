"""Подготовка числовых таблиц для обмена с LR8."""

import argparse
import csv
from pathlib import Path

from .encoding import INPUT_SIZE, feature_vector
from .io import read_csv

VARIANTS = {"mlp_raw": False, "mlp_structured": True}


def export_rows(rows, output, split):
    output = Path(output)
    for name, structured in VARIANTS.items():
        folder = output / name
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{split}.csv").open("w", encoding="ascii", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([f"x{index}" for index in range(1, INPUT_SIZE + 1)] + ["d1"])
            for row in rows:
                features = feature_vector(row, structured)
                writer.writerow([format(value, ".12g") for value in features] + [int(row["label"])])
        identifiers = "\n".join(row["example_id"] for row in rows)
        (folder / f"example_ids_{split}.txt").write_text(identifiers + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/dataset.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/lr8"))
    args = parser.parse_args()
    rows = read_csv(args.data)
    for split in ("train", "val", "test"):
        part = [row for row in rows if row["split"] == split]
        if not part:
            raise ValueError(f"Нет примеров для части {split}")
        export_rows(part, args.output, split)
        print(f"{split}: {len(part)} строк, {INPUT_SIZE} входов для каждого персептрона")


if __name__ == "__main__":
    main()
