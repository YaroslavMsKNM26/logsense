"""Детектори аномалій у журналах.

Порівнюються чотири підходи:
  * RuleDetector    — базовий: група аномальна, якщо містить події рівня ERROR/FATAL;
  * PCADetector     — метод головних компонент (Xu et al., SOSP 2009): аномалія, якщо
                      квадрат залишку проєкції на «нормальний» підпростір (SPE)
                      перевищує поріг Q-статистики (Jackson & Mudholkar, 1979);
  * IForestDetector — Isolation Forest (Liu, Ting, Zhou, ICDM 2008) на векторах
                      кількостей подій та агрегованих ознаках групи;
  * MarkovDetector  — марковська модель першого порядку переходів між шаблонами
                      (спрощений аналог DeepLog, Du et al., CCS 2017): аномалія, якщо
                      в сесії трапився перехід з імовірністю нижче порогу θ.
Жоден детектор не використовує мітки під час навчання.
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from typing import Optional

import numpy as np
from scipy.stats import norm
from sklearn.ensemble import IsolationForest

from app.config import settings
from app.features.windowing import EventMatrix

START, END = "<START>", "<END>"


class BaseDetector(ABC):
    name = "base"
    title = ""

    def __init__(self) -> None:
        self.mean_: Optional[np.ndarray] = None
        self.std_: Optional[np.ndarray] = None
        self.threshold_: float = 0.0

    def fit(self, data: EventMatrix) -> "BaseDetector":
        self.mean_ = data.X.mean(axis=0)
        self.std_ = data.X.std(axis=0) + 1e-6
        self._fit(data)
        return self

    def _fit(self, data: EventMatrix) -> None:
        pass

    @abstractmethod
    def score(self, data: EventMatrix) -> np.ndarray:
        """Оцінка аномальності: чим більше значення, тим аномальніша група."""

    def predict(self, data: EventMatrix) -> np.ndarray:
        return (self.score(data) > self.threshold_).astype(int)

    def explain(self, data: EventMatrix, i: int, top: int = 3) -> str:
        """Шаблони з найбільшим відхиленням від середнього профілю (z-оцінка)."""
        if self.mean_ is None:
            return ""
        x = data.X[i]
        z = (x - self.mean_) / self.std_
        idx = np.argsort(-np.abs(z))[:top]
        parts = [f"{data.template_ids[j]}: {int(x[j])} (z={z[j]:+.1f})" for j in idx if abs(z[j]) > 2]
        return "; ".join(parts)


class RuleDetector(BaseDetector):
    """Евристика «є помилка — є проблема», яку часто використовують адміністратори."""
    name = "rules"
    title = "Правила (ERROR/FATAL)"

    def __init__(self, min_errors: int = 1) -> None:
        super().__init__()
        self.min_errors = min_errors
        self.threshold_ = min_errors - 0.5

    def score(self, data: EventMatrix) -> np.ndarray:
        return np.array([lv.get("ERROR", 0) + lv.get("FATAL", 0) for lv in data.levels], dtype=float)

    def explain(self, data: EventMatrix, i: int, top: int = 3) -> str:
        lv = data.levels[i]
        return f"ERROR/FATAL: {lv.get('ERROR', 0) + lv.get('FATAL', 0)}, WARN: {lv.get('WARN', 0)}"


class PCADetector(BaseDetector):
    name = "pca"
    title = "PCA (SPE + Q-статистика)"

    def __init__(self, variance: Optional[float] = None, alpha: float = 0.001, use_tfidf: bool = True) -> None:
        super().__init__()
        self.variance = variance if variance is not None else settings.pca_variance
        self.alpha = alpha
        self.use_tfidf = use_tfidf

    def _weight(self, X: np.ndarray) -> np.ndarray:
        return X * self.idf_ if self.use_tfidf else X

    def _fit(self, data: EventMatrix) -> None:
        X = data.X
        n = X.shape[0]
        df = (X > 0).sum(axis=0)
        self.idf_ = np.log((n + 1) / (df + 1)) + 1.0
        Y = self._weight(X)
        self.center_ = Y.mean(axis=0)
        Yc = Y - self.center_
        _, s, vt = np.linalg.svd(Yc, full_matrices=False)
        lam = (s ** 2) / max(n - 1, 1)
        ratio = np.cumsum(lam) / max(lam.sum(), 1e-12)
        k = int(np.searchsorted(ratio, self.variance) + 1)
        k = max(1, min(k, len(lam) - 1)) if len(lam) > 1 else 1
        self.k_ = k
        self.P_ = vt[:k].T                                  # базис «нормального» підпростору
        rest = lam[k:]
        phi1, phi2, phi3 = rest.sum(), (rest ** 2).sum(), (rest ** 3).sum()
        if phi1 <= 1e-12 or phi2 <= 1e-12:
            self.threshold_ = float(np.percentile(self._spe(Yc), 99)) + 1e-9
            return
        # поріг Q-статистики Джексона–Мадхолкара для рівня значущості alpha
        h0 = 1 - 2 * phi1 * phi3 / (3 * phi2 ** 2)
        c = norm.ppf(1 - self.alpha)
        self.threshold_ = float(phi1 * (c * math.sqrt(2 * phi2 * h0 ** 2) / phi1 + 1
                                        + phi2 * h0 * (h0 - 1) / phi1 ** 2) ** (1 / h0))

    def _spe(self, Yc: np.ndarray) -> np.ndarray:
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            resid = Yc - Yc @ self.P_ @ self.P_.T
            spe = (resid ** 2).sum(axis=1)
        return np.nan_to_num(spe, nan=0.0, posinf=np.finfo(float).max)

    def score(self, data: EventMatrix) -> np.ndarray:
        return self._spe(self._weight(data.X) - self.center_)


class IForestDetector(BaseDetector):
    name = "iforest"
    title = "Isolation Forest"

    def __init__(self, n_estimators: Optional[int] = None, contamination=None, random_state: Optional[int] = None) -> None:
        super().__init__()
        self.n_estimators = n_estimators or settings.iforest_estimators
        c = settings.iforest_contamination if contamination is None else contamination
        self.contamination = float(c) if isinstance(c, str) and c != "auto" else c
        self.random_state = settings.random_state if random_state is None else random_state

    @staticmethod
    def features(data: EventMatrix) -> np.ndarray:
        X = data.X
        total = X.sum(axis=1, keepdims=True)
        lv = data.levels
        warn = np.array([[l.get("WARN", 0)] for l in lv], dtype=float)
        err = np.array([[l.get("ERROR", 0) + l.get("FATAL", 0)] for l in lv], dtype=float)
        return np.hstack([
            np.log1p(X),                               # профіль подій
            np.log1p(total),                           # довжина сесії
            (X > 0).sum(axis=1, keepdims=True),        # кількість різних шаблонів
            np.log1p(X.max(axis=1, keepdims=True)),    # найбільше повторення події
            warn / (total + 1e-9), err / (total + 1e-9),
        ])

    def _fit(self, data: EventMatrix) -> None:
        self.model_ = IsolationForest(n_estimators=self.n_estimators, contamination=self.contamination,
                                      random_state=self.random_state, n_jobs=1)
        self.model_.fit(self.features(data))
        self.threshold_ = 0.0          # decision_function < 0 => аномалія (знак інвертовано)

    def score(self, data: EventMatrix) -> np.ndarray:
        return -self.model_.decision_function(self.features(data))


class MarkovDetector(BaseDetector):
    name = "markov"
    title = "Марковська модель переходів"

    def __init__(self, theta: float = 0.005, smoothing: float = 0.1) -> None:
        super().__init__()
        self.theta = theta
        self.smoothing = smoothing
        self.threshold_ = -math.log(theta)

    def _fit(self, data: EventMatrix) -> None:
        self.trans_: dict[str, Counter] = defaultdict(Counter)
        vocab = {START, END}
        for seq in data.sequences:
            s = [START] + seq + [END]
            vocab.update(seq)
            for a, b in zip(s, s[1:]):
                self.trans_[a][b] += 1
        self.vocab_size_ = len(vocab) + 1               # +1 для невідомих подій
        self.totals_ = {a: sum(c.values()) for a, c in self.trans_.items()}

    def prob(self, a: str, b: str) -> float:
        c = self.trans_.get(a)
        cnt = c[b] if c else 0
        return (cnt + self.smoothing) / (self.totals_.get(a, 0) + self.smoothing * self.vocab_size_)

    def _rarest(self, seq: list[str]) -> tuple[float, str, str]:
        s = [START] + seq + [END]
        best = (0.0, "", "")
        for a, b in zip(s, s[1:]):
            nll = -math.log(self.prob(a, b))
            if nll > best[0]:
                best = (nll, a, b)
        return best

    def score(self, data: EventMatrix) -> np.ndarray:
        return np.array([self._rarest(seq)[0] for seq in data.sequences])

    def explain(self, data: EventMatrix, i: int, top: int = 3) -> str:
        nll, a, b = self._rarest(data.sequences[i])
        return f"рідкісний перехід {a} → {b} (p={math.exp(-nll):.4f})"


DETECTORS = ("rules", "pca", "iforest", "markov")


def make_detector(name: str, **kwargs) -> BaseDetector:
    cls = {"rules": RuleDetector, "pca": PCADetector, "iforest": IForestDetector, "markov": MarkovDetector}.get(name)
    if cls is None:
        raise ValueError(f"Невідомий детектор: {name}")
    return cls(**kwargs)
