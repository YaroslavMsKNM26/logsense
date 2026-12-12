"""Модульні тести основних компонентів LogSense (pytest)."""
from __future__ import annotations

import numpy as np
import pytest

from app.detection.detectors import DETECTORS, make_detector
from app.evaluation import grouping_accuracy, prf
from app.features.windowing import build_matrix, group_records
from app.ingestion.generator import EVENTS, LogGenerator
from app.ingestion.loader import detect_format, load_text, parse_lines
from app.parsing import make_parser
from app.parsing.drain import DrainParser
from app.pipeline import process, search
from app.search.bm25 import BM25Index
from app.storage.db import Storage


# ---- завантаження ------------------------------------------------------------
def test_loader_parses_header():
    recs = load_text("2026-11-20 09:00:00.123 ERROR [db-service] [session=S1] Database connection timeout after 500 ms")
    r = recs[0]
    assert r.level == "ERROR" and r.component == "db-service" and r.session == "S1"
    assert r.message == "Database connection timeout after 500 ms"
    assert r.ts_epoch is not None


def test_loader_detects_hdfs_and_block_id():
    line = "081109 203615 148 INFO dfs.DataNode$PacketResponder: PacketResponder 1 for block blk_38865049064139660 terminating"
    assert detect_format([line]).name == "hdfs"
    r = parse_lines([line])[0]
    assert r.session == "blk_38865049064139660" and r.level == "INFO"


def test_loader_joins_stacktrace_lines():
    text = "2026-11-20 09:00:00 ERROR [app] Boom\n    at Foo.bar(Foo.java:10)\n2026-11-20 09:00:01 INFO [app] ok"
    recs = load_text(text)
    assert len(recs) == 2 and "Foo.bar" in recs[0].message


# ---- парсинг -----------------------------------------------------------------
def test_drain_merges_variable_tokens():
    p = DrainParser(depth=3, sim_threshold=0.5)
    a = p.add("Connection to db-primary.internal established")
    b = p.add("Connection to cache-node-2 established")
    assert a == b
    assert p.templates[a] == "Connection to <*> established"


def test_drain_separates_different_events():
    p = DrainParser()
    assert p.add("User alice authenticated successfully") != p.add("Query executed in 5 ms on table users")


def test_drain_match_does_not_modify_model():
    p = DrainParser(depth=3)
    tid = p.add("Cache hit for key user:alice:profile")
    n = len(p.templates)
    assert p.match("Cache miss for key cart:bob:items") == tid
    assert len(p.templates) == n


def test_regex_parser_masks_numbers():
    p = make_parser("regex")
    assert p.add("Response 200 sent in 15 ms") == p.add("Response 404 sent in 3 ms")


def test_drain_beats_regex_on_synthetic():
    g = LogGenerator(3).generate(300, 0.05)
    msgs = [r.message for r in parse_lines(g.lines)]
    ga_drain = grouping_accuracy(make_parser("drain", depth=3).parse_all(msgs), g.line_events)
    ga_regex = grouping_accuracy(make_parser("regex").parse_all(msgs), g.line_events)
    assert ga_drain > 0.95 and ga_drain > ga_regex


def test_grouping_accuracy():
    assert grouping_accuracy(["a", "a", "b"], ["x", "x", "y"]) == 1.0
    assert grouping_accuracy(["a", "a", "a"], ["x", "x", "y"]) == 0.0
    assert grouping_accuracy(["a", "b", "c"], ["x", "x", "y"]) == pytest.approx(1 / 3)


# ---- виявлення аномалій --------------------------------------------------------
@pytest.fixture(scope="module")
def dataset():
    gen = LogGenerator(5)
    base, g = gen.generate(500, 0.0), gen.generate(800, 0.08)
    p = make_parser("drain", depth=3)
    recs, brecs = parse_lines(g.lines), parse_lines(base.lines)
    for r in brecs + recs:
        r.template_id = p.add(r.message)
    vocab = sorted(p.templates)
    target, train = build_matrix(group_records(recs), vocab), build_matrix(group_records(brecs), vocab)
    y = np.array([g.labels[s][0] for s in target.group_ids])
    return train, target, y


@pytest.mark.parametrize("name", DETECTORS)
def test_detectors_run(dataset, name):
    train, target, y = dataset
    det = make_detector(name).fit(train)
    s = det.score(target)
    assert s.shape == (len(target),) and np.isfinite(s).all()


def test_markov_and_pca_quality_with_baseline(dataset):
    train, target, y = dataset
    for name, min_f1 in (("markov", 0.8), ("pca", 0.7)):
        m = prf(y, make_detector(name).fit(train).predict(target))
        assert m["f1"] >= min_f1, (name, m)


def test_prf():
    m = prf(np.array([1, 0, 1, 0]), np.array([1, 1, 0, 0]))
    assert m["precision"] == 0.5 and m["recall"] == 0.5 and m["f1"] == 0.5


def test_time_windows_without_sessions():
    lines = [f"2026-11-20 09:0{i // 60}:{i % 60:02d} INFO [x] tick {i}" for i in range(180)]
    groups = group_records(parse_lines(lines), window_seconds=60)
    assert len(groups) == 3


# ---- пошук і конвеєр -----------------------------------------------------------
def test_bm25_ranks_rare_terms_higher():
    idx = BM25Index().build([(1, "connection established"), (2, "database connection timeout"), (3, "connection ok")])
    assert idx.search("database timeout", 3)[0][0] == 2


def test_pipeline_end_to_end():
    gen = LogGenerator(9)
    base, g = gen.generate(200, 0.0), gen.generate(300, 0.1)
    st = Storage(":memory:")
    res = process("\n".join(g.lines), "\n".join(base.lines), "drain", storage=st, name="t.log")
    assert res.run_id and res.mode == "baseline"
    assert set(res.scores) == set(DETECTORS)
    assert st.one("SELECT COUNT(*) n FROM records WHERE run_id=?", (res.run_id,))["n"] == len(g.lines)
    hits = search(st, res.run_id, "timeout", 5)
    assert all("timeout" in h["message"].lower() for h in hits)


def test_generator_labels_consistent():
    g = LogGenerator(1).generate(100, 0.2, loss=0)
    assert len(g.lines) == len(g.line_events)
    assert set(g.line_events) <= set(EVENTS)
    assert any(v[0] == 1 for v in g.labels.values())
