"""Структури даних, якими обмінюються модулі системи."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LogRecord:
    """Один рядок журналу після розбору заголовка."""
    line_no: int
    raw: str
    timestamp: Optional[str] = None
    ts_epoch: Optional[float] = None
    level: str = "UNKNOWN"
    component: str = ""
    session: Optional[str] = None
    message: str = ""
    # заповнюється парсером шаблонів
    template_id: Optional[str] = None
    template: Optional[str] = None
    params: list[str] = field(default_factory=list)


@dataclass
class Template:
    template_id: str
    template: str
    count: int = 0


@dataclass
class DetectionResult:
    """Результат роботи детектора аномалій для однієї групи подій (сесії/вікна)."""
    group_id: str
    score: float
    is_anomaly: bool
    method: str
    reason: str = ""
