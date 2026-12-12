"""Формування ознак: групування подій у сесії/вікна, матриця «група × шаблон» і послідовності.

Кожна група (сесія або часове вікно) подається:
  * вектором кількостей подій кожного шаблону (event count vector) — для PCA та
    Isolation Forest (Xu et al., 2009; He et al., 2016);
  * послідовністю ідентифікаторів шаблонів у порядку часу — для марковської моделі.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

from app.models import LogRecord


@dataclass
class EventMatrix:
    group_ids: list[str]
    template_ids: list[str]
    X: np.ndarray                         # (n_groups, n_templates)
    sequences: list[list[str]]            # послідовності шаблонів кожної групи
    levels: list[dict[str, int]]          # кількість подій кожного рівня в групі
    group_lines: dict[str, list[int]] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.group_ids)

    def subset(self, idx: Sequence[int]) -> "EventMatrix":
        idx = list(idx)
        gids = [self.group_ids[i] for i in idx]
        return EventMatrix(gids, self.template_ids, self.X[idx], [self.sequences[i] for i in idx],
                           [self.levels[i] for i in idx], {g: self.group_lines.get(g, []) for g in gids})


def group_records(records: list[LogRecord], window_seconds: int = 60, use_sessions: bool = True) -> dict[str, list[LogRecord]]:
    """Сесії, якщо їхні ідентифікатори є хоча б у 30 % рядків; інакше — фіксовані часові вікна."""
    groups: dict[str, list[LogRecord]] = defaultdict(list)
    with_session = sum(1 for r in records if r.session)
    if use_sessions and records and with_session / len(records) >= 0.3:
        for r in records:
            if r.session:
                groups[r.session].append(r)
        return dict(groups)
    t0 = next((r.ts_epoch for r in records if r.ts_epoch is not None), None)
    for idx, r in enumerate(records):
        if t0 is not None and r.ts_epoch is not None:
            w = int((r.ts_epoch - t0) // window_seconds)
        else:
            w = idx // 100                         # без часу — блоки по 100 рядків
        groups[f"W{w:05d}"].append(r)
    return dict(groups)


def build_matrix(groups: dict[str, list[LogRecord]], template_ids: Optional[list[str]] = None) -> EventMatrix:
    if template_ids is None:
        template_ids = sorted({r.template_id for recs in groups.values() for r in recs if r.template_id})
    col = {t: j for j, t in enumerate(template_ids)}
    gids = sorted(groups)
    X = np.zeros((len(gids), len(template_ids)), dtype=float)
    seqs, levels, lines = [], [], {}
    for i, g in enumerate(gids):
        lv: dict[str, int] = defaultdict(int)
        seq = []
        for r in groups[g]:
            j = col.get(r.template_id)
            if j is not None:
                X[i, j] += 1
            seq.append(r.template_id or "?")
            lv[r.level] += 1
        seqs.append(seq)
        levels.append(dict(lv))
        lines[g] = [r.line_no for r in groups[g]]
    return EventMatrix(gids, template_ids, X, seqs, levels, lines)
