import argparse
import hashlib
import json
import random
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import torch
from torch import nn

from algebra_nn.encoding import encode_tokens, feature_vector
from algebra_nn.io import read_csv, write_csv, write_json
from algebra_nn.metrics import choose_threshold, pair_accuracy
from algebra_nn.models.networks import build_network


MODEL_VARIANTS = ("gru", "mlp_raw", "mlp_structured")
SPLITS = ("train", "val", "test")
Row = dict[str, str]


def read_data(path: Path) -> dict[str, list[Row]]:
    splits = {name: [] for name in SPLITS}
    present_ids = set()
    form_splits: dict[str, str] = {}
    pair_splits: dict[str, str] = {}
    for row in read_csv(path):
        example_id = row["example_id"]
        split = row["split"]
        if example_id in present_ids or split not in splits or row["label"] not in {"0", "1"}:
            raise ValueError(f"Invalid ID, split or label for {example_id}")
        if form_splits.setdefault(row["form_id"], split) != split:
            raise ValueError(f"Form crosses the split: {row['form_id']}")
        if pair_splits.setdefault(row["pair_id"], split) != split:
            raise ValueError(f"Pair crosses the split: {row['pair_id']}")
        present_ids.add(example_id)
        splits[split].append(row)
    if not all(splits.values()):
        raise ValueError("Train, validation and test must all contain examples")
    return splits


def encode_rows(rows: Sequence[Row], variant: str) -> torch.Tensor:
    if not rows:
        raise ValueError("Cannot encode an empty sequence")
    if variant == "gru":
        return torch.as_tensor([encode_tokens(row) for row in rows], dtype=torch.long)
    if variant in {"mlp_raw", "mlp_structured"}:
        return torch.as_tensor(
            [feature_vector(row, structured=variant == "mlp_structured") for row in rows],
            dtype=torch.float32,
        )
    raise ValueError(f"Unknown model: {variant}")


def labels(rows: Sequence[Row]) -> torch.Tensor:
    return torch.as_tensor([int(row["label"]) for row in rows], dtype=torch.float32)


def run_inference(model: nn.Module, inputs: torch.Tensor, batch_size: int) -> torch.Tensor:
    model.eval()
    with torch.inference_mode():
        return torch.cat([model(batch) for batch in inputs.split(batch_size)])


def predict_rows(
    model_dir: str | Path, rows: Sequence[Row], batch_size: int = 128
) -> tuple[np.ndarray, float]:
    """Вернуть оценки и зафиксированный на валидации порог из сохранённой модели."""
    model_dir = Path(model_dir)
    config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
    variant = config["variant"]
    model = build_network(
        variant, config["input_size"], config["hidden_size"], config["embedding_size"]
    )
    state = torch.load(model_dir / "weights.pt", map_location="cpu", weights_only=True)
    model.load_state_dict(state)
    logits = run_inference(model, encode_rows(rows, variant), batch_size)
    return logits.sigmoid().numpy(), float(config["threshold"])


def write_predictions(
    path: Path,
    splits: dict[str, list[Row]],
    score_by_split: dict[str, np.ndarray],
    threshold: float,
) -> None:
    def prediction_rows():
        for split, scores in score_by_split.items():
            for row, score in zip(splits[split], scores, strict=True):
                score = float(score)
                yield {
                    "example_id": row["example_id"],
                    "split": split,
                    "score": score,
                    "prediction": int(score >= threshold),
                    "threshold": threshold,
                }

    write_csv(path, prediction_rows(), ("example_id", "split", "score", "prediction", "threshold"))


def train_model(variant: str, splits: dict[str, list[Row]], args: argparse.Namespace) -> None:
    torch.manual_seed(args.seed)
    order_rng = torch.Generator().manual_seed(args.seed)
    training = encode_rows(splits["train"], variant)
    validation = encode_rows(splits["val"], variant)
    train_labels = labels(splits["train"])
    val_labels = labels(splits["val"])

    hidden = args.gru_hidden if variant == "gru" else args.mlp_hidden
    learning_rate = args.gru_lr if variant == "gru" else args.mlp_lr
    model = build_network(variant, training.shape[1], hidden, args.embedding_size)
    optimizer = torch.optim.Adam(model.parameters(), lr=learning_rate)
    loss_function = nn.BCEWithLogitsLoss()
    history = []
    best_key = (-1.0, float("-inf"))
    best_state: dict[str, torch.Tensor] = {}
    best_epoch = 0
    best_threshold = 0.5

    for epoch in range(1, args.epochs + 1):
        model.train()
        epoch_loss = 0.0
        indices = torch.randperm(len(training), generator=order_rng)
        for batch in indices.split(args.batch_size):
            optimizer.zero_grad(set_to_none=True)
            loss = loss_function(model(training[batch]), train_labels[batch])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
            epoch_loss += loss.item() * len(batch)

        logits = run_inference(model, validation, args.batch_size)
        val_loss = loss_function(logits, val_labels).item()
        val_scores = logits.sigmoid().tolist()
        if not np.isfinite(val_loss) or not np.isfinite(val_scores).all():
            raise RuntimeError(f"Nonfinite validation result for {variant} at epoch {epoch}")
        threshold = choose_threshold(splits["val"], val_scores)
        validation_pair_accuracy = pair_accuracy(splits["val"], [s >= threshold for s in val_scores])
        history.append(
            {
                "epoch": epoch,
                "train_loss": epoch_loss / len(training),
                "val_loss": val_loss,
                "val_contrast_pair_accuracy": validation_pair_accuracy,
                "val_threshold": threshold,
            }
        )
        candidate = (validation_pair_accuracy, -val_loss)
        if candidate > best_key:
            best_state = {key: value.detach().clone() for key, value in model.state_dict().items()}
            best_key = candidate
            best_epoch = epoch
            best_threshold = threshold
        if epoch == 1 or epoch % 10 == 0:
            print(f"{variant}: epoch {epoch}, val pairs {validation_pair_accuracy:.2%}", flush=True)
        if epoch - best_epoch >= args.patience:
            break

    model.load_state_dict(best_state)
    model_dir = args.output / variant
    model_dir.mkdir(parents=True, exist_ok=True)
    configuration = {
        "variant": variant,
        "implementation": "PyTorch CPU" if variant == "gru" else "Python reference / PyTorch CPU",
        "architecture": "character GRU" if variant == "gru" else "one-hidden-layer MLP (tanh)",
        "parameter_count": sum(param.numel() for param in model.parameters()),
        "dataset_sha256": args.data_digest,
        "pytorch": str(torch.__version__),
        "seed": args.seed,
        "threads": args.threads,
        "input_size": training.shape[1],
        "hidden_size": hidden,
        "embedding_size": args.embedding_size,
        "learning_rate": learning_rate,
        "optimizer": "Adam",
        "loss": "binary cross entropy with logits",
        "batch_size": args.batch_size,
        "epoch_limit": args.epochs,
        "patience": args.patience,
        "epochs_run": len(history),
        "selected_epoch": best_epoch,
        "threshold": best_threshold,
        "validation_contrast_pair_accuracy": best_key[0],
        "validation_loss": -best_key[1],
    }
    write_json(model_dir / "config.json", configuration)
    write_csv(model_dir / "training.csv", history, tuple(history[0]))
    torch.save(best_state, model_dir / "weights.pt")

    # тест вычисляется один раз после выбора эпохи и порога по валидации.
    test = encode_rows(splits["test"], variant)
    validation_scores = run_inference(model, validation, args.batch_size).sigmoid().numpy()
    test_scores = run_inference(model, test, args.batch_size).sigmoid().numpy()
    write_predictions(
        model_dir / "predictions.csv",
        splits,
        {"val": validation_scores, "test": test_scores},
        best_threshold,
    )
    print(f"{variant}: selected epoch {best_epoch}, val pairs {best_key[0]:.2%}", flush=True)
    test_pair_accuracy = pair_accuracy(
        splits["test"], [float(score) >= best_threshold for score in test_scores]
    )
    print(f"{variant}: test pairs {test_pair_accuracy:.2%}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Обучение GRU и персептронов в Python")
    parser.add_argument("--dataset", type=Path, default=Path("data/dataset.csv"))
    parser.add_argument("--output", type=Path, default=Path("results/python"))
    parser.add_argument("--model", choices=MODEL_VARIANTS, action="append")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--patience", type=int, default=25)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--seed", type=int, default=2401)
    parser.add_argument("--mlp-hidden", type=int, default=64)
    parser.add_argument("--gru-hidden", type=int, default=64)
    parser.add_argument("--embedding-size", type=int, default=32)
    parser.add_argument("--mlp-lr", type=float, default=0.003)
    parser.add_argument("--gru-lr", type=float, default=0.002)
    args = parser.parse_args()
    if min(
        args.epochs, args.patience, args.batch_size, args.threads,
        args.mlp_hidden, args.gru_hidden, args.embedding_size,
    ) < 1 or min(args.mlp_lr, args.gru_lr) <= 0:
        parser.error("Sizes, epoch limits, thread counts and learning rates must be positive")
    torch.set_num_threads(args.threads)
    torch.use_deterministic_algorithms(True)
    random.seed(args.seed)
    np.random.seed(args.seed)
    args.data_digest = hashlib.sha256(args.dataset.read_bytes()).hexdigest()

    splits = read_data(args.dataset)
    for variant in dict.fromkeys(args.model or MODEL_VARIANTS):
        train_model(variant, splits, args)


if __name__ == "__main__":
    main()
