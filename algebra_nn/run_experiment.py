"""Полный запуск эксперимента из корня проекта."""

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STEPS = (
    ("algebra_nn.data.generate",),
    ("algebra_nn.export_lr8",),
    ("algebra_nn.freeze", "prepare"),
    ("algebra_nn.models.train",),
    ("simulator.run_lr8",),
    ("algebra_nn.evaluate", "--require-lr8"),
    ("algebra_nn.freeze", "evaluate", "--require-lr8"),
    ("pytest", "-q"),
)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    for module, *arguments in STEPS:
        print(f"\npython -m {module} {' '.join(arguments)}".rstrip(), flush=True)
        subprocess.run([sys.executable, "-m", module, *arguments], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
