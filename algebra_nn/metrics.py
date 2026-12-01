"""Метрики строк и пар с единым правилом выбора порога."""

from collections import defaultdict
from math import nextafter

CONTRAST = "contrast"
CONTROL = "control"
CONTROL_TYPES = {"control_positive", "control_negative"}


def pair_indices(rows, pair_type):
    groups = defaultdict(list)
    accepted_types = CONTROL_TYPES if pair_type == CONTROL else {pair_type}
    for index, row in enumerate(rows):
        if row["pair_type"] in accepted_types:
            groups[row["pair_id"]].append(index)
    for key, group in groups.items():
        if len(group) != 2:
            raise ValueError(f"Пара {key!r} должна содержать два примера")
    return list(groups.values())


def choose_threshold(rows, scores):
    if len(rows) != len(scores):
        raise ValueError("Количество оценок должно совпадать с количеством примеров")
    pairs = pair_indices(rows, CONTRAST)
    if not pairs:
        raise ValueError("Для выбора порога нужны контрастные пары")
    intervals = []
    for first, second in pairs:
        negative, positive = sorted((first, second), key=lambda index: int(rows[index]["label"]))
        if (int(rows[negative]["label"]), int(rows[positive]["label"])) != (0, 1):
            raise ValueError("В контрастной паре ожидались метки 0 и 1")
        intervals.append((float(scores[negative]), float(scores[positive])))

    # пара верна, если порог строго выше оценки отрицательного примера и не выше положительной
    candidates = {0.0, 0.5, 1.0}
    for score in scores:
        value = float(score)
        if 0 <= value <= 1:
            candidates.update((value, nextafter(value, 1.0)))

    def rank(threshold):
        count = sum(lower < threshold <= upper for lower, upper in intervals)
        return count, -abs(threshold - 0.5), -threshold

    return max(candidates, key=rank)


def pair_accuracy(rows, predictions, pair_type=CONTRAST):
    if len(rows) != len(predictions):
        raise ValueError("Количество прогнозов должно совпадать с количеством примеров")
    pairs = pair_indices(rows, pair_type)
    if not pairs:
        return None
    correct = [int(row["label"]) == int(prediction) for row, prediction in zip(rows, predictions)]
    return sum(correct[first] and correct[second] for first, second in pairs) / len(pairs)


def summarize(rows, predictions):
    expected = [int(row["label"]) for row in rows]
    observed = [int(prediction) for prediction in predictions]
    if len(expected) != len(observed):
        raise ValueError("Количество прогнозов должно совпадать с количеством примеров")
    if not rows or any(value not in (0, 1) for value in expected + observed):
        raise ValueError("Для оценки нужны непустые двоичные метки и прогнозы")
    counts = {(i, j): 0 for i in (0, 1) for j in (0, 1)}
    for label, prediction in zip(expected, observed):
        counts[label, prediction] += 1
    tn, fp, fn, tp = (counts[i, j] for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)))
    controls = pair_indices(rows, CONTROL)
    same = sum(observed[first] == observed[second] for first, second in controls)
    return {
        "examples": len(expected),
        "contrast_pairs": len(pair_indices(rows, CONTRAST)),
        "control_pairs": len(controls),
        "contrast_accuracy": pair_accuracy(rows, observed),
        "control_accuracy": pair_accuracy(rows, observed, CONTROL),
        "control_change_rate": 1 - same / len(controls) if controls else None,
        "accuracy": (tp + tn) / len(expected),
        "false_acceptance": fp / (fp + tn) if fp + tn else None,
        "false_rejection": fn / (fn + tp) if fn + tp else None,
        "tn": tn, "fp": fp, "fn": fn, "tp": tp,
    }
