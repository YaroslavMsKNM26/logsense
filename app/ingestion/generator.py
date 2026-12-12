"""Генератор синтетичних журналів вебсервісу з еталонною розміткою.

Для кожного рядка відомий еталонний шаблон (event id), для кожної сесії —
мітка «норма/аномалія» та тип аномалії. Це дає змогу кількісно оцінювати
і парсери шаблонів (Grouping Accuracy), і детектори аномалій (Precision/Recall/F1).
"""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

# Еталонні шаблони подій: id -> (рівень, компонент, шаблон)
EVENTS: dict[str, tuple[str, str, str]] = {
    "E1": ("INFO", "api-gateway", "Received request {method} {path} from {ip}"),
    "E2": ("INFO", "auth-service", "User {user} authenticated successfully"),
    "E3": ("INFO", "db-service", "Query executed in {ms} ms on table {table}"),
    "E4": ("INFO", "cache", "Cache {hitmiss} for key {key}"),
    "E5": ("INFO", "api-gateway", "Response {status} sent in {ms} ms"),
    "E6": ("WARN", "db-service", "Slow query detected: {ms} ms on table {table}"),
    "E7": ("WARN", "net", "Retrying connection to {host} attempt {n}"),
    "E8": ("INFO", "net", "Connection to {host} established"),
    "E9": ("ERROR", "metrics", "Failed to send metrics to {host}: connection refused"),
    "E10": ("DEBUG", "scheduler", "Heartbeat from worker {worker} load {load}"),
    "E11": ("WARN", "auth-service", "Authentication failed for user {user}: invalid password"),
    "E12": ("ERROR", "auth-service", "Account {user} locked after {n} failed attempts"),
    "E13": ("ERROR", "db-service", "Database connection timeout after {ms} ms"),
    "E14": ("ERROR", "api-gateway", "Internal server error while processing {path}"),
    "E15": ("ERROR", "app", "Unexpected NullPointerException in module {module}"),
    "E16": ("INFO", "app", "Stack trace written to {file}"),
    "E17": ("INFO", "payment", "Payment {txid} authorized for amount {amount} {currency}"),
    "E18": ("WARN", "api-gateway", "Request from {ip} exceeded rate limit"),
    "E19": ("INFO", "auth-service", "Token refreshed for user {user}"),
}

ANOMALY_TYPES = ["brute_force", "db_timeout", "crash", "incomplete", "retry_storm", "rate_limit", "payment_dup"]

USERS = ["alice", "bob", "carol", "dmytro", "olena", "ivan", "maria", "taras", "sofia",
         "andrii", "kateryna", "petro", "john.smith", "nadia", "oksana", "yurii"]
PATHS = ["/api/v1/orders", "/api/v1/orders/{id}", "/api/v1/users/{id}/profile",
         "/api/v2/catalog", "/api/v2/catalog/search", "/api/v1/payments", "/api/v1/cart"]
TABLES = ["orders", "users", "products", "payments", "sessions"]
HOSTS = ["db-primary.internal", "db-replica.internal", "metrics.internal:9100", "10.0.2.15", "cache-node-2"]
MODULES = ["OrderService", "PaymentProcessor", "CatalogIndexer", "UserRepository"]
METHODS = ["GET", "GET", "GET", "POST", "PUT", "DELETE"]


@dataclass
class GeneratedLog:
    lines: list[str]
    line_events: list[str]            # еталонний event id кожного рядка
    labels: dict[str, tuple[int, str]]  # session -> (label, anomaly_type)


class LogGenerator:
    def __init__(self, seed: int = 42):
        self.rnd = random.Random(seed)

    # ---- значення параметрів -------------------------------------------------
    def _value(self, name: str, ctx: dict) -> str:
        r = self.rnd
        if name in ctx:
            return str(ctx[name])
        if name == "method":
            return r.choice(METHODS)
        if name == "path":
            return r.choice(PATHS).replace("{id}", str(r.randint(1, 99999)))
        if name == "ip":
            return f"{r.choice([10, 172, 192])}.{r.randint(0, 255)}.{r.randint(0, 255)}.{r.randint(1, 254)}"
        if name == "user":
            return r.choice(USERS)
        if name == "ms":
            return str(r.randint(2, 180))
        if name == "table":
            return r.choice(TABLES)
        if name == "hitmiss":
            return r.choice(["hit", "hit", "miss"])
        if name == "key":
            return f"{r.choice(['user', 'catalog', 'cart'])}:{r.choice(USERS)}:{r.choice(['profile', 'page', 'items'])}"
        if name == "status":
            return r.choice(["200", "200", "200", "201", "204", "304"])
        if name == "host":
            return r.choice(HOSTS)
        if name == "n":
            return str(r.randint(1, 3))
        if name == "worker":
            return f"worker-{r.randint(1, 8)}"
        if name == "load":
            return f"{r.random():.2f}"
        if name == "module":
            return r.choice(MODULES)
        if name == "file":
            return f"/var/log/app/trace-{r.randint(1000, 9999)}.log"
        if name == "txid":
            return f"tx{r.getrandbits(40):010x}"
        if name == "amount":
            return f"{r.uniform(5, 5000):.2f}"
        if name == "currency":
            return r.choice(["UAH", "USD", "EUR"])
        raise KeyError(name)

    def _render(self, eid: str, ctx: Optional[dict] = None) -> str:
        ctx = ctx or {}
        tpl = EVENTS[eid][2]
        out, i = [], 0
        while i < len(tpl):
            if tpl[i] == "{":
                j = tpl.index("}", i)
                out.append(self._value(tpl[i + 1:j], ctx))
                i = j + 1
            else:
                out.append(tpl[i])
                i += 1
        return "".join(out)

    # ---- сценарії сесій ----------------------------------------------------
    def _normal_session(self, noise: float = 0.0) -> list[tuple[str, dict]]:
        r = self.rnd
        user = r.choice(USERS)
        ev: list[tuple[str, dict]] = [("E1", {})]
        if r.random() < noise:                      # рідкісна, але нормальна поведінка
            variant = r.choice(["abort", "cached", "health"])
            if variant == "abort":                  # клієнт перервав запит
                return ev + [("E2", {"user": user}), ("E5", {"status": "499"})]
            if variant == "cached":                 # відповідь повністю з кешу
                return ev + [("E4", {"hitmiss": "hit"}), ("E5", {"status": "304"})]
            return ev + [("E5", {"status": "200"})]  # health-check без автентифікації
        if r.random() < 0.05:                       # помилка в паролі, потім успіх
            ev.append(("E11", {"user": user}))
        if r.random() < 0.2:
            ev.append(("E19", {"user": user}))
        ev.append(("E2", {"user": user}))
        for _ in range(r.choice([0, 1, 1, 2])):
            ev.append(("E4", {}))
        if r.random() < 0.06:                       # тимчасовий збій мережі
            host = r.choice(HOSTS)
            ev.append(("E7", {"host": host, "n": 1}))
            ev.append(("E8", {"host": host}))
        for _ in range(r.randint(1, 3)):
            ev.append(("E6", {"ms": r.randint(800, 2500)}) if r.random() < 0.05 else ("E3", {}))
        if r.random() < 0.3:
            ev.append(("E17", {}))
        if r.random() < 0.04:                       # «безпечна» помилка метрик
            ev.append(("E9", {}))
        ev.append(("E5", {}))
        return ev

    def _anomalous_session(self, kind: str) -> list[tuple[str, dict]]:
        r = self.rnd
        user = r.choice(USERS)
        if kind == "brute_force":
            k = r.randint(4, 8)
            return [("E1", {"method": "POST", "path": "/api/v1/login"})] + \
                   [("E11", {"user": user})] * k + [("E12", {"user": user, "n": k}), ("E5", {"status": "403"})]
        if kind == "db_timeout":
            host = r.choice(HOSTS[:2])
            return [("E1", {}), ("E2", {"user": user})] + \
                   [("E7", {"host": host, "n": i}) for i in range(1, r.randint(3, 4))] + \
                   [("E13", {"ms": r.randint(5000, 30000)}), ("E14", {}), ("E5", {"status": "500"})]
        if kind == "crash":
            return [("E1", {}), ("E2", {"user": user}), ("E3", {}), ("E15", {}), ("E16", {})]
        if kind == "incomplete":
            return [("E1", {}), ("E2", {"user": user}), ("E4", {}), ("E3", {})]
        if kind == "retry_storm":
            host = r.choice(HOSTS)
            return [("E1", {}), ("E2", {"user": user})] + \
                   [("E7", {"host": host, "n": i}) for i in range(1, r.randint(6, 11))] + \
                   [("E8", {"host": host}), ("E3", {}), ("E5", {})]
        if kind == "rate_limit":
            ip = self._value("ip", {})
            return [("E1", {"ip": ip})] + [("E18", {"ip": ip})] * r.randint(5, 10) + [("E5", {"status": "429"})]
        if kind == "payment_dup":
            return [("E1", {"method": "POST", "path": "/api/v1/payments"}), ("E2", {"user": user}), ("E3", {})] + \
                   [("E17", {})] * r.randint(3, 5) + [("E5", {})]
        raise ValueError(kind)

    # ---- генерація журналу ---------------------------------------------------
    def generate(self, n_sessions: int = 2000, anomaly_rate: float = 0.06,
                 start: Optional[datetime] = None, duration_minutes: int = 120,
                 heartbeat_seconds: int = 15, noise: float = 0.01, loss: float = 0.001) -> GeneratedLog:
        """noise — частка нормальних сесій з рідкісною поведінкою;
        loss — імовірність втрати рядка під час збирання журналу (реалістичний шум)."""
        r = self.rnd
        start = start or datetime(2026, 11, 20, 9, 0, 0)
        span = duration_minutes * 60.0
        entries: list[tuple[float, str, str, Optional[str]]] = []  # (t, eid, msg, session)
        labels: dict[str, tuple[int, str]] = {}
        for s in range(n_sessions):
            sid = f"S{s:06d}"
            if r.random() < anomaly_rate:
                kind = r.choice(ANOMALY_TYPES)
                events = self._anomalous_session(kind)
                labels[sid] = (1, kind)
            else:
                events = self._normal_session(noise)
                labels[sid] = (0, "normal")
            t = r.uniform(0, span)
            for eid, ctx in events:
                t += r.uniform(0.002, 0.4)
                if loss and r.random() < loss:
                    continue
                entries.append((t, eid, self._render(eid, ctx), sid))
        t = 0.0
        while t < span:                       # фонові події без сесії
            entries.append((t, "E10", self._render("E10"), None))
            t += heartbeat_seconds
        entries.sort(key=lambda e: e[0])

        lines, line_events = [], []
        for t, eid, msg, sid in entries:
            ts = start + timedelta(seconds=t)
            level, comp, _ = EVENTS[eid]
            sess = f"[session={sid}] " if sid else ""
            lines.append(f"{ts:%Y-%m-%d %H:%M:%S}.{ts.microsecond // 1000:03d} {level:<5} [{comp}] {sess}{msg}")
            line_events.append(eid)
        return GeneratedLog(lines, line_events, labels)


def save_generated(gen: GeneratedLog, out_dir: Path, name: str = "app") -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / f"{name}.log"
    log_path.write_text("\n".join(gen.lines) + "\n", encoding="utf-8")
    ev_path = out_dir / f"{name}_events_gt.csv"
    with ev_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["line_no", "event_id"])
        for i, e in enumerate(gen.line_events, start=1):
            w.writerow([i, e])
    lab_path = out_dir / f"{name}_labels.csv"
    with lab_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["session", "label", "anomaly_type"])
        for sid, (lab, kind) in gen.labels.items():
            w.writerow([sid, lab, kind])
    tpl_path = out_dir / "templates_gt.csv"
    with tpl_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["event_id", "level", "component", "template"])
        for eid, (lvl, comp, tpl) in EVENTS.items():
            w.writerow([eid, lvl, comp, tpl])
    return {"log": log_path, "events": ev_path, "labels": lab_path, "templates": tpl_path}


if __name__ == "__main__":
    import argparse
    from app.config import DATA_DIR

    ap = argparse.ArgumentParser(description="Генерація синтетичного журналу з розміткою")
    ap.add_argument("--sessions", type=int, default=2000)
    ap.add_argument("--anomaly-rate", type=float, default=0.06)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--name", default="app")
    a = ap.parse_args()
    g = LogGenerator(a.seed).generate(a.sessions, a.anomaly_rate)
    paths = save_generated(g, DATA_DIR / "raw", a.name)
    print(f"Згенеровано {len(g.lines)} рядків, {len(g.labels)} сесій")
    for k, p in paths.items():
        print(f"  {k}: {p}")
