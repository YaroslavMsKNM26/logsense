"""Експериментальне дослідження системи LogSense.

Запуск:  python -m experiments.run_experiments          (повний, ~2–4 хв)
         python -m experiments.run_experiments --quick  (скорочений, ~30 с)

Результати (CSV, PNG і зведення results.md) зберігаються в experiments/results/.

E1. Точність парсингу шаблонів (Grouping Accuracy): Regex vs Drain — синтетичні дані + Loghub.
E2. Чутливість Drain до параметрів depth і st.
E3. Виявлення аномалій: Rules / PCA / Isolation Forest / Markov у двох режимах навчання.
E4. Повнота виявлення за типами аномалій.
E5. Вплив якості парсингу на виявлення аномалій.
E6. Вплив частки аномалій у журналі.
E7. Продуктивність і масштабованість.
E8. Якість повнотекстового пошуку: grep vs TF vs BM25.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics as stats
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.detection.detectors import DETECTORS, make_detector  # noqa: E402
from app.evaluation import grouping_accuracy, prf  # noqa: E402
from app.features.windowing import build_matrix, group_records  # noqa: E402
from app.ingestion.generator import ANOMALY_TYPES, EVENTS, LogGenerator  # noqa: E402
from app.ingestion.loader import parse_lines  # noqa: E402
from app.parsing import make_parser  # noqa: E402
from app.search.bm25 import BM25Index, analyze  # noqa: E402

OUT = ROOT / "experiments" / "results"
LOGHUB = ROOT / "data" / "external" / "loghub"
TITLES = {"rules": "Rules", "pca": "PCA", "iforest": "IForest", "markov": "Markov"}
COLORS = {"rules": "#8a93a6", "pca": "#d98a00", "iforest": "#2f5fd0", "markov": "#2f7d4f",
          "regex": "#8a93a6", "drain": "#2f5fd0"}
plt.rcParams.update({"figure.dpi": 130, "font.size": 10, "axes.spines.top": False, "axes.spines.right": False})

REPORT: list[str] = []


def md_table(header: list[str], rows: list[list]) -> str:
    def f(v):
        return f"{v:.3f}" if isinstance(v, float) else str(v)
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(f(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)


def write_csv(name: str, header: list[str], rows: list[list]) -> None:
    with (OUT / name).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def section(title: str, header: list[str], rows: list[list], csv_name: str, note: str = "") -> None:
    write_csv(csv_name, header, rows)
    REPORT.append(f"\n## {title}\n")
    if note:
        REPORT.append(note + "\n")
    REPORT.append(md_table(header, rows))
    print(f"\n=== {title} ===")
    print(md_table(header, rows))


def ms(a: float, b: float) -> str:
    return f"{a:.3f} ± {b:.3f}"


# ---------------------------------------------------------------------------------
def prepare(seed: int, sessions: int, rate: float, parser: str = "drain", baseline: bool = True, **pkw):
    """Генерує досліджуваний (та еталонний) журнал, парсить, будує ознаки."""
    gen = LogGenerator(seed)
    base = gen.generate(max(200, sessions // 2), anomaly_rate=0.0) if baseline else None
    g = gen.generate(sessions, rate)
    recs = parse_lines(g.lines)
    brecs = parse_lines(base.lines) if base else []
    if parser == "gt":
        for r, e in zip(brecs, base.line_events if base else []):
            r.template_id = e
        for r, e in zip(recs, g.line_events):
            r.template_id = e
        vocab = sorted(EVENTS)
    else:
        p = make_parser(parser, **pkw)
        for r in brecs + recs:
            r.template_id = p.add(r.message)
        vocab = sorted(p.templates)
    target = build_matrix(group_records(recs), vocab)
    train = build_matrix(group_records(brecs), vocab) if baseline else target
    y = np.array([g.labels[s][0] for s in target.group_ids])
    kinds = np.array([g.labels[s][1] for s in target.group_ids])
    return target, train, y, kinds


def run_detector(name: str, train, target, y):
    t0 = time.perf_counter()
    det = make_detector(name).fit(train)
    sc = det.score(target)
    elapsed = (time.perf_counter() - t0) * 1000
    pred = (sc > det.threshold_).astype(int)
    m = prf(y, pred)
    m["auc"] = roc_auc_score(y, sc) if 0 < y.sum() < len(y) else float("nan")
    m["time_ms"] = elapsed
    return m, pred


# ---------------------------------------------------------------------------------
def e1_parsing(seeds: list[int]) -> None:
    rows = []
    configs = [("Regex", "regex", {}), ("Drain d=4", "drain", {"depth": 4}), ("Drain d=3", "drain", {"depth": 3})]
    data = []
    for seed in seeds:
        g = LogGenerator(seed).generate(1500, 0.06)
        data.append((f"Synthetic(seed={seed})", [r.message for r in parse_lines(g.lines)], g.line_events))
    synth_ga = defaultdict(list)
    synth_nt = defaultdict(list)
    for _, msgs, gt in data:
        for title, pn, kw in configs:
            p = make_parser(pn, **kw)
            ids = p.parse_all(msgs)
            synth_ga[title].append(grouping_accuracy(ids, gt))
            synth_nt[title].append(len(p.templates))
    rows.append(["Synthetic (5 seeds)", len(set(EVENTS))] +
                [f"{stats.mean(synth_ga[t]):.3f} ({stats.mean(synth_nt[t]):.0f})" for t, _, _ in configs])
    ga_all = {t: [stats.mean(synth_ga[t])] for t, _, _ in configs}
    for f in sorted(LOGHUB.glob("*_2k.log_structured.csv")):
        recs = list(csv.DictReader(f.open(encoding="utf-8")))
        msgs, gt = [r["Content"] for r in recs], [r["EventId"] for r in recs]
        row = [f.name.split("_")[0], len(set(gt))]
        for title, pn, kw in configs:
            p = make_parser(pn, **kw)
            ga = grouping_accuracy(p.parse_all(msgs), gt)
            ga_all[title].append(ga)
            row.append(f"{ga:.3f} ({len(p.templates)})")
        rows.append(row)
    rows.append(["Середнє", "—"] + [f"{stats.mean(ga_all[t]):.3f}" for t, _, _ in configs])
    section("E1. Точність парсингу шаблонів (Grouping Accuracy, у дужках — кількість шаблонів)",
            ["Набір даних", "Еталонних шаблонів"] + [t for t, _, _ in configs], rows, "e1_parsing_accuracy.csv",
            "Loghub-2k: по 2000 рядків, поле Content; Drain з універсальними масками (IP, числа, hex).")
    # графік
    names = [r[0].split(" ")[0] for r in rows[:-1]]
    x = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(9, 3.6))
    for k, (title, _, _) in enumerate(configs):
        ax.bar(x + (k - 1) * 0.27, ga_all[title], 0.27, label=title,
               color=["#8a93a6", "#7aa2ff", "#2f5fd0"][k])
    ax.set_xticks(x, names, rotation=20)
    ax.set_ylabel("Grouping Accuracy")
    ax.set_ylim(0, 1.05)
    ax.legend(ncol=3, loc="lower left", fontsize=8)
    ax.set_title("Точність парсингу шаблонів: Regex vs Drain")
    fig.tight_layout()
    fig.savefig(OUT / "e1_parsing_accuracy.png")
    plt.close(fig)


def e2_drain_params() -> None:
    sts = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    depths = [3, 4, 5, 6]
    g = LogGenerator(1).generate(1500, 0.06)
    sets = {"Synthetic": ([r.message for r in parse_lines(g.lines)], g.line_events)}
    for ds in ("HDFS", "OpenSSH", "BGL"):
        f = LOGHUB / f"{ds}_2k.log_structured.csv"
        if f.exists():
            recs = list(csv.DictReader(f.open(encoding="utf-8")))
            sets[ds] = ([r["Content"] for r in recs], [r["EventId"] for r in recs])
    rows = []
    fig, axes = plt.subplots(1, len(sets), figsize=(3.2 * len(sets), 3.2), squeeze=False)
    for ax, (name, (msgs, gt)) in zip(axes[0], sets.items()):
        M = np.zeros((len(depths), len(sts)))
        for i, d in enumerate(depths):
            for j, st in enumerate(sts):
                M[i, j] = grouping_accuracy(make_parser("drain", depth=d, sim_threshold=st).parse_all(msgs), gt)
                rows.append([name, d, st, round(M[i, j], 4)])
        im = ax.imshow(M, vmin=0, vmax=1, cmap="Blues", aspect="auto")
        for i in range(len(depths)):
            for j in range(len(sts)):
                ax.text(j, i, f"{M[i, j]:.2f}", ha="center", va="center", fontsize=7,
                        color="white" if M[i, j] > 0.6 else "black")
        ax.set_xticks(range(len(sts)), sts)
        ax.set_yticks(range(len(depths)), depths)
        ax.set_xlabel("st")
        ax.set_ylabel("depth")
        ax.set_title(name)
    fig.suptitle("Чутливість Drain до параметрів (Grouping Accuracy)")
    fig.tight_layout()
    fig.savefig(OUT / "e2_drain_params.png")
    plt.close(fig)
    best = defaultdict(float)
    for name, d, st, ga in rows:
        best[(d, st)] += ga / len(sets)
    top = sorted(best.items(), key=lambda kv: -kv[1])[:6]
    section("E2. Чутливість Drain до параметрів (середня GA по наборах, топ-6)", ["depth", "st", "Середня GA"],
            [[d, st, round(v, 4)] for (d, st), v in top], "e2_drain_params.csv")
    write_csv("e2_drain_params_full.csv", ["dataset", "depth", "st", "ga"], rows)


def e3_e4_detection(seeds: list[int], sessions: int) -> None:
    agg = defaultdict(lambda: defaultdict(list))
    per_type = defaultdict(lambda: defaultdict(list))
    for mode in ("unsupervised", "baseline"):
        for seed in seeds:
            target, train, y, kinds = prepare(seed, sessions, 0.06, baseline=(mode == "baseline"))
            for d in DETECTORS:
                m, pred = run_detector(d, train, target, y)
                for k in ("precision", "recall", "f1", "auc", "fpr", "time_ms"):
                    agg[(mode, d)][k].append(m[k])
                for kind in ANOMALY_TYPES + ["normal"]:
                    mask = kinds == kind
                    if mask.any():
                        per_type[(mode, d)][kind].append(pred[mask].mean())
    rows = []
    for (mode, d), v in agg.items():
        rows.append([mode, TITLES[d]] + [ms(stats.mean(v[k]), stats.pstdev(v[k]))
                                          for k in ("precision", "recall", "f1", "auc")] +
                    [f"{stats.mean(v['fpr']):.4f}", f"{stats.mean(v['time_ms']):.1f}"])
    section(f"E3. Виявлення аномалій ({len(seeds)} запусків × {sessions} сесій, 6 % аномалій; середнє ± σ)",
            ["Режим", "Метод", "Precision", "Recall", "F1", "ROC AUC", "FPR", "Час, мс"], rows, "e3_detection.csv",
            "unsupervised — навчання на досліджуваному журналі; baseline — навчання на еталонному журналі нормальної роботи.")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4), sharey=True)
    for ax, mode in zip(axes, ("unsupervised", "baseline")):
        x = np.arange(3)
        for k, d in enumerate(DETECTORS):
            v = agg[(mode, d)]
            means = [stats.mean(v[m]) for m in ("precision", "recall", "f1")]
            errs = [stats.pstdev(v[m]) for m in ("precision", "recall", "f1")]
            ax.bar(x + (k - 1.5) * 0.2, means, 0.2, yerr=errs, capsize=2, label=TITLES[d], color=COLORS[d])
        ax.set_xticks(x, ["Precision", "Recall", "F1"])
        ax.set_ylim(0, 1.05)
        ax.set_title("Без еталону (unsupervised)" if mode == "unsupervised" else "З еталонним журналом (baseline)")
    axes[0].legend(fontsize=8, ncol=2, loc="upper left")
    fig.tight_layout()
    fig.savefig(OUT / "e3_detection.png")
    plt.close(fig)

    rows = []
    for mode in ("unsupervised", "baseline"):
        for kind in ANOMALY_TYPES + ["normal"]:
            rows.append([mode, kind] + [f"{stats.mean(per_type[(mode, d)][kind]):.2f}" for d in DETECTORS])
    section("E4. Частка сесій, позначених аномальними, за типами (для normal — частка хибних тривог)",
            ["Режим", "Тип сесії"] + [TITLES[d] for d in DETECTORS], rows, "e4_detection_by_type.csv")


def e5_parser_effect(seeds: list[int], sessions: int) -> None:
    rows = []
    configs = [("Еталонні шаблони", "gt", {}), ("Drain d=3", "drain", {"depth": 3}),
               ("Drain d=4", "drain", {"depth": 4}), ("Regex", "regex", {})]
    for title, pn, kw in configs:
        f1 = defaultdict(list)
        ntpl = []
        for seed in seeds:
            target, train, y, _ = prepare(seed, sessions, 0.06, parser=pn, baseline=True, **kw)
            ntpl.append(len(target.template_ids))
            for d in DETECTORS:
                f1[d].append(run_detector(d, train, target, y)[0]["f1"])
        rows.append([title, round(stats.mean(ntpl))] + [f"{stats.mean(f1[d]):.3f}" for d in DETECTORS])
    section("E5. Вплив парсера на виявлення аномалій (F1, режим baseline)",
            ["Шаблони", "К-сть шаблонів"] + [TITLES[d] for d in DETECTORS], rows, "e5_parser_effect.csv")


def e6_anomaly_rate(seeds: list[int], sessions: int) -> None:
    rates = [0.02, 0.05, 0.10, 0.15, 0.20]
    res = defaultdict(list)
    rows = []
    for mode in ("unsupervised", "baseline"):
        for rate in rates:
            f1 = defaultdict(list)
            for seed in seeds:
                target, train, y, _ = prepare(seed, sessions, rate, baseline=(mode == "baseline"))
                for d in DETECTORS:
                    f1[d].append(run_detector(d, train, target, y)[0]["f1"])
            rows.append([mode, f"{rate:.0%}"] + [f"{stats.mean(f1[d]):.3f}" for d in DETECTORS])
            for d in DETECTORS:
                res[(mode, d)].append(stats.mean(f1[d]))
    section("E6. Вплив частки аномалій на F1", ["Режим", "Частка аномалій"] + [TITLES[d] for d in DETECTORS],
            rows, "e6_anomaly_rate.csv")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), sharey=True)
    for ax, mode in zip(axes, ("unsupervised", "baseline")):
        for d in DETECTORS:
            ax.plot([r * 100 for r in rates], res[(mode, d)], marker="o", label=TITLES[d], color=COLORS[d])
        ax.set_xlabel("Частка аномальних сесій, %")
        ax.set_title("Без еталону" if mode == "unsupervised" else "З еталонним журналом")
        ax.set_ylim(0, 1.05)
    axes[0].set_ylabel("F1")
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "e6_anomaly_rate.png")
    plt.close(fig)


def e7_performance(sizes: list[int]) -> None:
    rows = []
    speed = defaultdict(list)
    for n_sessions in sizes:
        g = LogGenerator(7).generate(n_sessions, 0.06, duration_minutes=max(60, n_sessions // 50))
        t0 = time.perf_counter()
        recs = parse_lines(g.lines)
        t_load = time.perf_counter() - t0
        msgs = [r.message for r in recs]
        row = [len(g.lines)]
        for pn in ("regex", "drain"):
            p = make_parser(pn)
            t0 = time.perf_counter()
            ids = p.parse_all(msgs)
            dt = time.perf_counter() - t0
            speed[pn].append(len(msgs) / dt)
            row += [f"{dt * 1000:.0f}", f"{len(msgs) / dt:,.0f}".replace(",", " ")]
        for r, i in zip(recs, ids):
            r.template_id = i
        t0 = time.perf_counter()
        em = build_matrix(group_records(recs))
        t_feat = time.perf_counter() - t0
        times = []
        for d in DETECTORS:
            t0 = time.perf_counter()
            make_detector(d).fit(em).score(em)
            times.append(f"{(time.perf_counter() - t0) * 1000:.0f}")
        t0 = time.perf_counter()
        BM25Index().build(list(enumerate(msgs)))
        t_idx = time.perf_counter() - t0
        rows.append(row + [f"{t_load * 1000:.0f}", f"{t_feat * 1000:.0f}"] + times + [f"{t_idx * 1000:.0f}"])
    section("E7. Продуктивність (час у мс; швидкість — рядків/с)",
            ["Рядків", "Regex, мс", "Regex, рядк/с", "Drain, мс", "Drain, рядк/с", "Завантаження, мс", "Ознаки, мс"] +
            [f"{TITLES[d]}, мс" for d in DETECTORS] + ["Індекс BM25, мс"], rows, "e7_performance.csv",
            "Вимірювання на одному ядрі CPU; абсолютні значення залежать від апаратного забезпечення.")
    fig, ax = plt.subplots(figsize=(5.5, 3.2))
    ns = [r[0] for r in rows]
    for pn in ("regex", "drain"):
        ax.plot(ns, [s / 1000 for s in speed[pn]], marker="o", label=pn.capitalize(), color=COLORS[pn])
    ax.set_xlabel("Кількість рядків журналу")
    ax.set_ylabel("Тис. рядків/с")
    ax.set_ylim(bottom=0)
    ax.set_title("Швидкість парсингу")
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT / "e7_performance.png")
    plt.close(fig)


SEARCH_QUERIES = [
    ("account locked", {"E12"}), ("database connection timeout", {"E13"}),
    ("null pointer exception", {"E15"}), ("rate limit exceeded", {"E18"}),
    ("payment authorized", {"E17"}), ("slow query", {"E6"}), ("retrying connection", {"E7"}),
    ("internal server error", {"E14"}), ("authentication failed invalid password", {"E11"}),
    ("metrics connection refused", {"E9"}), ("stack trace", {"E16"}), ("token refreshed", {"E19"}),
]


def e8_search(seeds: list[int], k: int = 10) -> None:
    res = defaultdict(lambda: defaultdict(list))
    for seed in seeds:
        g = LogGenerator(seed).generate(1500, 0.06)
        recs = parse_lines(g.lines)
        docs = [(i, f"{r.level} {r.component} {r.message}") for i, r in enumerate(recs)]
        idx = BM25Index().build(docs)
        toks = {i: Counter(analyze(t)) for i, t in docs}
        for q, rel_events in SEARCH_QUERIES:
            rel = {i for i, e in enumerate(g.line_events) if e in rel_events}
            qt = set(analyze(q))
            t0 = time.perf_counter()
            bm = [d for d, _ in idx.search(q, k)]
            t_bm = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            ql = q.lower()
            grep = [i for i, r in enumerate(recs) if ql in r.raw.lower()][:k]
            t_grep = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            tf_scores = sorted(((sum(toks[i][t] for t in qt), i) for i in toks), key=lambda x: (-x[0], x[1]))
            tf = [i for s, i in tf_scores[:k] if s > 0]
            t_tf = (time.perf_counter() - t0) * 1000
            for name, ranked, tt in (("grep (підрядок)", grep, t_grep), ("TF (лінійний перегляд)", tf, t_tf),
                                     ("BM25 (інвертований індекс)", bm, t_bm)):
                hits = [1 if d in rel else 0 for d in ranked]
                res[name]["P@10"].append(sum(hits) / k)
                rr = next((1 / (j + 1) for j, h in enumerate(hits) if h), 0.0)
                res[name]["MRR"].append(rr)
                dcg = sum(h / np.log2(j + 2) for j, h in enumerate(hits))
                idcg = sum(1 / np.log2(j + 2) for j in range(min(k, len(rel))))
                res[name]["NDCG@10"].append(dcg / idcg if idcg else 0.0)
                res[name]["latency_ms"].append(tt)
    rows = [[n] + [f"{stats.mean(v[m]):.3f}" for m in ("P@10", "MRR", "NDCG@10")] + [f"{stats.mean(v['latency_ms']):.2f}"]
            for n, v in res.items()]
    section(f"E8. Повнотекстовий пошук ({len(SEARCH_QUERIES)} запитів × {len(seeds)} журналів)",
            ["Метод", "P@10", "MRR", "NDCG@10", "Затримка, мс"], rows, "e8_search.csv")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="скорочений прогін")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    seeds = [1, 2] if a.quick else [1, 2, 3, 4, 5]
    sessions = 1000 if a.quick else 2000
    sizes = [1000, 3000] if a.quick else [1000, 5000, 10000, 20000]
    if not LOGHUB.exists() or not any(LOGHUB.glob("*.csv")):
        try:
            from experiments.download_loghub import download
            download()
        except Exception as exc:  # noqa: BLE001
            print("Loghub недоступний:", exc)
    t0 = time.time()
    REPORT.append("# Результати експериментів LogSense\n")
    REPORT.append(f"Параметри: seeds={seeds}, sessions={sessions}. Згенеровано {time.strftime('%Y-%m-%d %H:%M')}.\n")
    e1_parsing(seeds)
    e2_drain_params()
    e3_e4_detection(seeds, sessions)
    e5_parser_effect(seeds, sessions)
    e6_anomaly_rate(seeds[:3], sessions)
    e7_performance(sizes)
    e8_search(seeds)
    (OUT / "results.md").write_text("\n".join(REPORT) + "\n", encoding="utf-8")
    print(f"\nГотово за {time.time() - t0:.0f} с. Результати: {OUT}")
    json.dumps({})


if __name__ == "__main__":
    main()
