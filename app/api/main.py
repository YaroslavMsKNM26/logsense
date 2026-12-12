"""REST API та веб-інтерфейс системи обробки журналів LogSense (FastAPI)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import settings
from app.detection.detectors import DETECTORS, make_detector
from app.evaluation import prf
from app.ingestion.generator import LogGenerator
from app.parsing import PARSERS
from app.pipeline import LEVEL_ORDER, _index_cache, process, search
from app.storage.db import Storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("logsense")

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="LogSense — система обробки логів ПЗ", version="1.0.0",
              description="Парсинг журналів (Drain/Regex), пошук BM25 і виявлення аномалій (Rules/PCA/IForest/Markov)")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
store = Storage(settings.db_path)
DETECTOR_TITLES = {d: make_detector(d).title for d in DETECTORS}


def _run_or_404(run_id: int) -> dict:
    run = store.one("SELECT * FROM runs WHERE id=?", (run_id,))
    if not run:
        raise HTTPException(404, f"Запуск {run_id} не знайдено")
    return run


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "parsers": PARSERS, "detectors": DETECTOR_TITLES}


@app.get("/api/runs")
def list_runs() -> list[dict]:
    return store.query("SELECT id, name, created, parser, mode, n_lines, n_templates, n_groups FROM runs ORDER BY id DESC")


@app.post("/api/runs/upload")
async def upload(file: UploadFile = File(...), baseline: Optional[UploadFile] = File(None),
                 parser: str = Form("drain")) -> dict:
    if parser not in PARSERS:
        raise HTTPException(400, f"parser має бути одним із {PARSERS}")
    raw = await file.read()
    if len(raw) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Файл більший за {settings.max_upload_mb} МБ")
    if not raw.strip():
        raise HTTPException(400, "Порожній файл")
    base_text = None
    if baseline is not None and baseline.filename:
        base_text = _decode(await baseline.read()) or None
    res = process(_decode(raw), base_text, parser, storage=store, name=file.filename or "upload.log")
    log.info("run %s: %s lines, %s templates", res.run_id, len(res.records), len(res.counts))
    return summary(res.run_id)


class DemoRequest(BaseModel):
    sessions: int = Field(2000, ge=50, le=50000)
    anomaly_rate: float = Field(0.06, ge=0.0, le=0.5)
    with_baseline: bool = True
    parser: str = "drain"
    seed: int = 42


@app.post("/api/runs/demo")
def demo(req: DemoRequest) -> dict:
    """Генерує синтетичний журнал з еталонною розміткою і обробляє його."""
    if req.parser not in PARSERS:
        raise HTTPException(400, f"parser має бути одним із {PARSERS}")
    gen = LogGenerator(req.seed)
    base_text = None
    if req.with_baseline:
        base_text = "\n".join(gen.generate(max(200, req.sessions // 2), anomaly_rate=0.0).lines)
    g = gen.generate(req.sessions, req.anomaly_rate)
    res = process("\n".join(g.lines), base_text, req.parser, storage=store,
                  name=f"demo_{req.sessions}s_{int(req.anomaly_rate * 100)}pct.log")
    store.insert_many("labels", [(res.run_id, sid, lab, kind) for sid, (lab, kind) in g.labels.items()])
    return summary(res.run_id)


@app.get("/api/runs/{run_id}")
def summary(run_id: int) -> dict:
    run = _run_or_404(run_id)
    levels = {r["level"]: r["n"] for r in store.query(
        "SELECT level, COUNT(*) n FROM records WHERE run_id=? GROUP BY level", (run_id,))}
    components = store.query("SELECT component, COUNT(*) n FROM records WHERE run_id=? GROUP BY component "
                             "ORDER BY n DESC LIMIT 10", (run_id,))
    timeline = store.query(
        "SELECT substr(ts,1,16) minute, SUM(level IN ('ERROR','FATAL')) errors, SUM(level='WARN') warns, COUNT(*) total "
        "FROM records WHERE run_id=? AND ts IS NOT NULL GROUP BY minute ORDER BY minute", (run_id,))
    anomalies = {r["method"]: r["n"] for r in store.query(
        "SELECT method, SUM(is_anomaly) n FROM detections WHERE run_id=? GROUP BY method", (run_id,))}
    top = store.query("SELECT template_id, template, count, level FROM templates WHERE run_id=? "
                      "ORDER BY count DESC LIMIT 10", (run_id,))
    has_labels = store.one("SELECT COUNT(*) n FROM labels WHERE run_id=?", (run_id,))["n"] > 0
    run["timings"] = json.loads(run["timings"] or "{}")
    run["params"] = json.loads(run["params"] or "{}")
    return {"run": run, "levels": {k: levels[k] for k in LEVEL_ORDER if k in levels}, "components": components,
            "timeline": timeline, "anomalies": anomalies, "detectors": DETECTOR_TITLES, "top_templates": top,
            "has_labels": has_labels}


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: int) -> dict:
    _run_or_404(run_id)
    store.delete_run(run_id)
    _index_cache.pop(run_id, None)
    return {"deleted": run_id}


@app.get("/api/runs/{run_id}/templates")
def templates(run_id: int, q: str = "") -> list[dict]:
    _run_or_404(run_id)
    return store.query("SELECT template_id, template, count, level FROM templates WHERE run_id=? AND template LIKE ? "
                       "ORDER BY count DESC", (run_id, f"%{q}%"))


@app.get("/api/runs/{run_id}/anomalies")
def anomalies(run_id: int, method: str = Query("iforest"), only: bool = True, limit: int = Query(200, le=5000)) -> list[dict]:
    _run_or_404(run_id)
    if method not in DETECTORS:
        raise HTTPException(400, f"method має бути одним із {DETECTORS}")
    cond = "AND d.is_anomaly=1" if only else ""
    return store.query(
        f"SELECT d.group_id, d.score, d.is_anomaly, d.n_events, d.reason, l.label, l.kind FROM detections d "
        f"LEFT JOIN labels l ON l.run_id=d.run_id AND l.group_id=d.group_id "
        f"WHERE d.run_id=? AND d.method=? {cond} ORDER BY d.score DESC LIMIT ?", (run_id, method, limit))


@app.get("/api/runs/{run_id}/groups/{group_id}")
def group(run_id: int, group_id: str) -> list[dict]:
    _run_or_404(run_id)
    return store.query("SELECT line_no, ts, level, component, template_id, message FROM records "
                       "WHERE run_id=? AND group_id=? ORDER BY line_no", (run_id, group_id))


@app.get("/api/runs/{run_id}/records")
def records(run_id: int, level: str = "", component: str = "", template_id: str = "",
            offset: int = 0, limit: int = Query(100, le=1000)) -> dict:
    _run_or_404(run_id)
    where, params = ["run_id=?"], [run_id]
    for col, val in (("level", level), ("component", component), ("template_id", template_id)):
        if val:
            where.append(f"{col}=?")
            params.append(val)
    w = " AND ".join(where)
    total = store.one(f"SELECT COUNT(*) n FROM records WHERE {w}", tuple(params))["n"]
    rows = store.query(f"SELECT line_no, ts, level, component, group_id, template_id, message FROM records "
                       f"WHERE {w} ORDER BY line_no LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"total": total, "rows": rows}


@app.get("/api/runs/{run_id}/search")
def search_logs(run_id: int, q: str = Query(..., min_length=1), k: int = Query(20, le=200)) -> list[dict]:
    _run_or_404(run_id)
    return search(store, run_id, q, k)


@app.get("/api/runs/{run_id}/evaluation")
def evaluation(run_id: int) -> dict:
    """Метрики якості для запусків з еталонною розміткою (демо-журнали)."""
    _run_or_404(run_id)
    out = {}
    for method in DETECTORS:
        rows = store.query("SELECT d.is_anomaly p, l.label y FROM detections d JOIN labels l "
                           "ON l.run_id=d.run_id AND l.group_id=d.group_id WHERE d.run_id=? AND d.method=?",
                           (run_id, method))
        if rows:
            m = prf([r["y"] for r in rows], [r["p"] for r in rows])
            out[method] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}
    return out
