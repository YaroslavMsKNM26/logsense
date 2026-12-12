"""Завантаження лог-файлів і розбір заголовків рядків.

Заголовок (час, рівень, компонент) відокремлюється регулярним виразом формату,
а «тіло» повідомлення далі передається парсеру шаблонів (Drain або Regex).
Формат визначається автоматично за часткою рядків, що відповідають виразу.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterable, Optional

from app.models import LogRecord

LEVELS = ("TRACE", "DEBUG", "INFO", "NOTICE", "WARN", "WARNING", "ERROR", "FATAL", "CRITICAL", "SEVERE")


@dataclass
class LogFormat:
    name: str
    pattern: re.Pattern
    ts_builder: Callable[[dict], Optional[str]]
    ts_format: Optional[str]


def _ts_plain(g: dict) -> Optional[str]:
    return g.get("timestamp")


def _ts_hdfs(g: dict) -> Optional[str]:
    return f"{g['date']} {g['time']}"


FORMATS: list[LogFormat] = [
    LogFormat(
        "logsense",
        re.compile(
            r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+"
            r"(?P<level>[A-Z]+)\s+\[(?P<component>[^\]]+)\]\s+"
            r"(?:\[(?:session|req|trace)=(?P<session>[^\]]+)\]\s+)?(?P<message>.*)$"
        ),
        _ts_plain,
        None,
    ),
    LogFormat(
        "hdfs",
        re.compile(r"^(?P<date>\d{6})\s(?P<time>\d{6})\s(?P<pid>\d+)\s(?P<level>[A-Z]+)\s(?P<component>[^:]+):\s(?P<message>.*)$"),
        _ts_hdfs,
        "%y%m%d %H%M%S",
    ),
    LogFormat(
        "generic",
        re.compile(
            r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+"
            r"(?:\[?(?P<level>[A-Z]{4,8})\]?:?\s+)?(?P<message>.*)$"
        ),
        _ts_plain,
        None,
    ),
]

# Вирази для вилучення ідентифікатора сесії з тексту повідомлення
SESSION_PATTERNS = [
    re.compile(r"(blk_-?\d+)"),
    re.compile(r"session[=:](\w+)"),
    re.compile(r"request[_-]?id[=:]([\w-]+)"),
]

_LEVEL_RE = re.compile(r"\b(" + "|".join(LEVELS) + r")\b")


def parse_timestamp(value: Optional[str], fmt: Optional[str] = None) -> Optional[float]:
    if not value:
        return None
    if fmt:
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            return None
    v = value.replace("T", " ").replace(",", ".")
    for f in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(v, f).timestamp()
        except ValueError:
            continue
    return None


def detect_format(lines: list[str], sample: int = 200) -> Optional[LogFormat]:
    """Обирає формат, якому відповідає найбільша частка перших рядків (≥ 50 %)."""
    head = [ln for ln in lines[:sample] if ln.strip()]
    if not head:
        return None
    best, best_ratio = None, 0.0
    for fmt in FORMATS:
        ratio = sum(1 for ln in head if fmt.pattern.match(ln)) / len(head)
        if ratio > best_ratio:
            best, best_ratio = fmt, ratio
    return best if best_ratio >= 0.5 else None


def normalize_level(level: Optional[str]) -> str:
    if not level:
        return "UNKNOWN"
    level = level.upper()
    return {"WARNING": "WARN", "SEVERE": "ERROR", "CRITICAL": "FATAL"}.get(level, level)


def parse_lines(lines: Iterable[str], fmt: Optional[LogFormat] = None) -> list[LogRecord]:
    lines = [ln.rstrip("\r\n") for ln in lines]
    if fmt is None:
        fmt = detect_format(lines)
    records: list[LogRecord] = []
    for i, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        rec = LogRecord(line_no=i, raw=line, message=line)
        m = fmt.pattern.match(line) if fmt else None
        if m:
            g = m.groupdict()
            rec.timestamp = fmt.ts_builder(g)
            rec.ts_epoch = parse_timestamp(rec.timestamp, fmt.ts_format)
            rec.level = normalize_level(g.get("level"))
            rec.component = (g.get("component") or "").strip()
            rec.session = g.get("session")
            rec.message = g.get("message", line)
        else:
            lm = _LEVEL_RE.search(line)
            rec.level = normalize_level(lm.group(1) if lm else None)
            # рядок продовження (наприклад, stack trace) приєднуємо до попереднього запису
            if records and (line.startswith((" ", "\t")) or line.startswith("at ")):
                records[-1].message += " " + line.strip()
                records[-1].raw += "\n" + line
                continue
        if rec.session is None:
            for sp in SESSION_PATTERNS:
                sm = sp.search(rec.message)
                if sm:
                    rec.session = sm.group(1)
                    break
        records.append(rec)
    return records


def load_file(path: str, encoding: str = "utf-8") -> list[LogRecord]:
    with open(path, "r", encoding=encoding, errors="replace") as fh:
        return parse_lines(fh.readlines())


def load_text(text: str) -> list[LogRecord]:
    return parse_lines(text.splitlines())
