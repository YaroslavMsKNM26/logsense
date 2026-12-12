"""Метрики оцінювання: точність групування шаблонів та якість виявлення аномалій."""
from __future__ import annotations

from collections import defaultdict

import numpy as np


def grouping_accuracy(predicted: list[str], truth: list[str]) -> float:
    """Grouping Accuracy (Zhu et al., ICSE-SEIP 2019).

    Повідомлення розібране правильно, якщо множина повідомлень його
    передбаченої групи точно збігається з множиною його еталонної групи.
    """
    assert len(predicted) == len(truth)
    pred_groups: dict[str, set[int]] = defaultdict(set)
    true_groups: dict[str, set[int]] = defaultdict(set)
    for i, (p, t) in enumerate(zip(predicted, truth)):
        pred_groups[p].add(i)
        true_groups[t].add(i)
    correct = 0
    for p, members in pred_groups.items():
        t = truth[next(iter(members))]
        if members == true_groups[t]:
            correct += len(members)
    return correct / len(truth) if truth else 0.0


def prf(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    y_true, y_pred = np.asarray(y_true).astype(int), np.asarray(y_pred).astype(int)
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": p, "recall": r, "f1": f1, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "fpr": fp / (fp + tn) if fp + tn else 0.0}
