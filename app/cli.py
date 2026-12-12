"""Консольний інтерфейс: аналіз лог-файлу без запуску веб-сервера.

Приклад:
  python -m app.cli data/raw/app.log --baseline data/raw/baseline_normal.log --method markov
  python -m app.cli data/raw/app.log --labels data/raw/app_labels.csv
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter

import numpy as np

from app.detection.detectors import DETECTORS
from app.evaluation import prf
from app.parsing import PARSERS
from app.pipeline import process


def main() -> None:
    ap = argparse.ArgumentParser(description="LogSense — аналіз журналу в консолі")
    ap.add_argument("log", help="шлях до лог-файлу")
    ap.add_argument("--baseline", help="еталонний журнал нормальної роботи")
    ap.add_argument("--parser", choices=PARSERS, default="drain")
    ap.add_argument("--method", choices=DETECTORS, default=None, help="детектор для виведення аномалій")
    ap.add_argument("--labels", help="CSV з еталонними мітками сесій (session,label) для оцінювання")
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()

    text = open(a.log, encoding="utf-8", errors="replace").read()
    base = open(a.baseline, encoding="utf-8", errors="replace").read() if a.baseline else None
    res = process(text, base, a.parser)
    method = a.method or ("markov" if base else "iforest")

    levels = Counter(r.level for r in res.records)
    print(f"Файл: {a.log}  формат: {res.log_format}  режим: {res.mode}")
    print(f"Рядків: {len(res.records)}  шаблонів: {len(res.counts)}  груп: {len(res.matrix)}")
    print("Рівні: " + ", ".join(f"{k}={v}" for k, v in levels.most_common()))
    print("Час етапів, мс: " + ", ".join(f"{k}={v:.1f}" for k, v in res.timings.items()))

    print(f"\nТоп-{a.top} шаблонів:")
    for tid, cnt in res.counts.most_common(a.top):
        print(f"  {tid:>6} {cnt:>7}  {res.templates[tid]}")

    print("\nКількість аномальних груп за методами:")
    for d in DETECTORS:
        print(f"  {d:<8} {sum(res.predictions.get(d, []))}")

    sc = np.array(res.scores[method])
    order = np.argsort(-sc)[: a.top]
    print(f"\nНайаномальніші групи ({method}):")
    for i in order:
        if res.predictions[method][i]:
            print(f"  {res.matrix.group_ids[i]:<12} score={sc[i]:.3f}  {res.reasons[method][i]}")

    if a.labels:
        lab = {r["session"]: int(r["label"]) for r in csv.DictReader(open(a.labels, encoding="utf-8"))}
        y = np.array([lab.get(g, 0) for g in res.matrix.group_ids])
        print("\nОцінювання (Precision / Recall / F1):")
        for d in DETECTORS:
            m = prf(y, np.array(res.predictions[d]))
            print(f"  {d:<8} P={m['precision']:.3f} R={m['recall']:.3f} F1={m['f1']:.3f}")


if __name__ == "__main__":
    main()
