"""Конвеєр обробки журналу: завантаження → парсинг → групування → виявлення аномалій → збереження.

Режими навчання детекторів:
  * unsupervised  — моделі навчаються на тому самому журналі, який аналізується;
  * baseline      — моделі навчаються на еталонному журналі періоду нормальної роботи,
                    а застосовуються до досліджуваного журналу (semi-supervised).
"""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Optional

from app.config import settings
from app.detection.detectors import DETECTORS, make_detector
from app.features.windowing import EventMatrix, build_matrix, group_records
from app.ingestion.loader import detect_format, parse_lines
from app.models import LogRecord
from app.parsing import make_parser
from app.search.bm25 import BM25Index
from app.storage.db import Storage

LEVEL_ORDER = ["FATAL", "ERROR", "WARN", "INFO", "DEBUG", "TRACE", "UNKNOWN"]


@dataclass
class ProcessResult:
    run_id: Optional[int]
    records: list[LogRecord]
    templates: dict[str, str]
    counts: dict[str, int]
    matrix: EventMatrix
    scores: dict[str, list[float]] = field(default_factory=dict)
    predictions: dict[str, list[int]] = field(default_factory=dict)
    reasons: dict[str, list[str]] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)
    mode: str = "unsupervised"
    log_format: str = "unknown"


def process(text: str, baseline_text: Optional[str] = None, parser_name: str = "drain",
            detectors: tuple[str, ...] = DETECTORS, storage: Optional[Storage] = None,
            name: str = "log", parser_kwargs: Optional[dict] = None) -> ProcessResult:
    t = {}
    t0 = time.perf_counter()
    lines = text.splitlines()
    fmt = detect_format(lines)
    records = parse_lines(lines, fmt)
    base_records = parse_lines(baseline_text.splitlines()) if baseline_text else []
    t["load_ms"] = (time.perf_counter() - t0) * 1000

    # 1. Парсинг шаблонів (еталонний журнал першим — так формується «нормальний» словник)
    t0 = time.perf_counter()
    parser = make_parser(parser_name, **(parser_kwargs or {}))
    for r in base_records:
        r.template_id = parser.add(r.message)
    for r in records:
        r.template_id = parser.add(r.message)
    for r in base_records + records:
        r.template = parser.templates[r.template_id]
    t["parse_ms"] = (time.perf_counter() - t0) * 1000

    # 2. Групування й ознаки
    t0 = time.perf_counter()
    vocab = sorted(parser.templates)
    target = build_matrix(group_records(records, settings.window_seconds), vocab)
    train = build_matrix(group_records(base_records, settings.window_seconds), vocab) if base_records else target
    t["features_ms"] = (time.perf_counter() - t0) * 1000

    res = ProcessResult(None, records, dict(parser.templates), Counter(r.template_id for r in records),
                        target, mode="baseline" if base_records else "unsupervised",
                        log_format=fmt.name if fmt else "unknown")

    # 3. Виявлення аномалій
    if len(target) >= 2 and len(train) >= 2:
        for dname in detectors:
            t0 = time.perf_counter()
            det = make_detector(dname).fit(train)
            sc = det.score(target)
            pred = (sc > det.threshold_).astype(int)
            res.scores[dname] = sc.tolist()
            res.predictions[dname] = pred.tolist()
            res.reasons[dname] = [det.explain(target, i) if pred[i] else "" for i in range(len(target))]
            t[f"detect_{dname}_ms"] = (time.perf_counter() - t0) * 1000
    res.timings = t

    if storage is not None:
        t0 = time.perf_counter()
        res.run_id = save(res, storage, name, parser_name)
        res.timings["save_ms"] = (time.perf_counter() - t0) * 1000
    return res


def save(res: ProcessResult, st: Storage, name: str, parser_name: str) -> int:
    run_id = st.create_run(name=name, parser=parser_name, mode=res.mode, log_format=res.log_format,
                           n_lines=len(res.records), n_templates=len(res.counts), n_groups=len(res.matrix),
                           timings={k: round(v, 2) for k, v in res.timings.items()}, params={
                               "drain_depth": settings.drain_depth, "drain_st": settings.drain_sim_threshold,
                               "window_seconds": settings.window_seconds})
    line_group = {ln: g for g, lines in res.matrix.group_lines.items() for ln in lines}
    st.insert_many("records", [(run_id, r.line_no, r.timestamp, r.ts_epoch, r.level, r.component, r.session,
                                line_group.get(r.line_no), r.template_id, r.message) for r in res.records])
    lvl: dict[str, Counter] = defaultdict(Counter)
    for r in res.records:
        lvl[r.template_id][r.level] += 1
    st.insert_many("templates", [(run_id, tid, res.templates[tid], cnt, lvl[tid].most_common(1)[0][0])
                                 for tid, cnt in res.counts.items()])
    rows = []
    for method, scores in res.scores.items():
        for i, g in enumerate(res.matrix.group_ids):
            rows.append((run_id, method, g, float(scores[i]), int(res.predictions[method][i]),
                         len(res.matrix.sequences[i]), res.reasons[method][i]))
    st.insert_many("detections", rows)
    return run_id


_index_cache: dict[int, BM25Index] = {}


def search(st: Storage, run_id: int, query: str, k: int = 20) -> list[dict]:
    idx = _index_cache.get(run_id)
    if idx is None:
        docs = st.query("SELECT line_no, level, component, message FROM records WHERE run_id=?", (run_id,))
        idx = BM25Index().build([(d["line_no"], f"{d['level']} {d['component']} {d['message']}") for d in docs])
        _index_cache[run_id] = idx
    hits = idx.search(query, k)
    if not hits:
        return []
    by_line = {h[0]: h[1] for h in hits}
    q = ",".join("?" for _ in by_line)
    rows = st.query(f"SELECT * FROM records WHERE run_id=? AND line_no IN ({q})", (run_id, *by_line))
    for r in rows:
        r["score"] = round(by_line[r["line_no"]], 3)
    return sorted(rows, key=lambda r: -r["score"])
