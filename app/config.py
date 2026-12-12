"""Конфігурація системи LogSense.

Параметри можна перевизначити змінними середовища (environment variables),
що відповідає нефункціональним вимогам методичних рекомендацій.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    # Сховище
    db_path: Path = field(default_factory=lambda: Path(os.getenv("LOGSENSE_DB", DATA_DIR / "processed" / "logsense.db")))
    max_upload_mb: int = _env_int("LOGSENSE_MAX_UPLOAD_MB", 50)

    # Параметри алгоритму Drain
    drain_depth: int = _env_int("LOGSENSE_DRAIN_DEPTH", 3)
    drain_sim_threshold: float = _env_float("LOGSENSE_DRAIN_ST", 0.5)
    drain_max_children: int = _env_int("LOGSENSE_DRAIN_MAX_CHILDREN", 100)

    # Групування подій у вікна, якщо в логах немає ідентифікатора сесії
    window_seconds: int = _env_int("LOGSENSE_WINDOW_SECONDS", 60)

    # Детектори аномалій
    iforest_estimators: int = _env_int("LOGSENSE_IF_ESTIMATORS", 200)
    iforest_contamination: str = os.getenv("LOGSENSE_IF_CONTAMINATION", "auto")
    pca_variance: float = _env_float("LOGSENSE_PCA_VARIANCE", 0.95)
    pca_threshold_percentile: float = _env_float("LOGSENSE_PCA_PERCENTILE", 97.0)
    random_state: int = _env_int("LOGSENSE_SEED", 42)


settings = Settings()
