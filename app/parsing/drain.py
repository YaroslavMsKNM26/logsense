"""Реалізація алгоритму Drain — онлайн-парсингу журналів деревом фіксованої глибини.

He P., Zhu J., Zheng Z., Lyu M. R. Drain: An Online Log Parsing Approach with
Fixed Depth Tree. IEEE ICWS 2017.

Кроки для кожного повідомлення:
  1. попередня обробка — маскування IP, чисел, hex (domain knowledge);
  2. вибір вузла за довжиною (кількістю токенів) повідомлення;
  3. спуск деревом за першими (depth − 2) токенами; токени з цифрами йдуть у гілку <*>;
  4. у листі — пошук групи з найбільшою подібністю simSeq;
  5. якщо simSeq ≥ st — оновлення шаблону групи (розбіжні токени → <*>),
     інакше — створення нової групи.
Складність обробки одного повідомлення — O(depth + c·n), де c — кількість груп у листі,
n — довжина повідомлення; тобто не залежить від загального обсягу журналу.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.parsing.base import WILDCARD, BaseParser, apply_masks, tokenize


@dataclass
class LogCluster:
    cluster_id: str
    tokens: list[str]
    size: int = 0


@dataclass
class Node:
    children: dict[str, "Node"] = field(default_factory=dict)
    clusters: list[LogCluster] = field(default_factory=list)


def _has_digit(tok: str) -> bool:
    return any(ch.isdigit() for ch in tok)


class DrainParser(BaseParser):
    name = "drain"

    def __init__(self, depth: int = 4, sim_threshold: float = 0.5, max_children: int = 100) -> None:
        super().__init__()
        if depth < 3:
            raise ValueError("depth must be >= 3")
        self.depth = depth
        self.max_depth = depth - 2          # кількість рівнів «за токенами»
        self.st = sim_threshold
        self.max_children = max_children
        self.root = Node()
        self.clusters: dict[str, LogCluster] = {}

    # ---- допоміжні --------------------------------------------------------
    @staticmethod
    def sim_seq(template: list[str], tokens: list[str]) -> tuple[float, int]:
        """Подібність (частка збігів позицій) та кількість параметрів шаблону."""
        same, params = 0, 0
        for t1, t2 in zip(template, tokens):
            if t1 == WILDCARD:
                params += 1
                continue
            if t1 == t2:
                same += 1
        return same / len(template), params

    def _fast_match(self, clusters: list[LogCluster], tokens: list[str]) -> Optional[LogCluster]:
        best, best_sim, best_params = None, -1.0, -1
        for c in clusters:
            sim, params = self.sim_seq(c.tokens, tokens)
            if sim > best_sim or (sim == best_sim and params > best_params):
                best, best_sim, best_params = c, sim, params
        return best if best is not None and best_sim >= self.st else None

    @staticmethod
    def _merge(template: list[str], tokens: list[str]) -> list[str]:
        return [t1 if t1 == t2 else WILDCARD for t1, t2 in zip(template, tokens)]

    def _leaf(self, tokens: list[str], create: bool) -> Optional[Node]:
        length_key = str(len(tokens))
        node = self.root.children.get(length_key)
        if node is None:
            if not create:
                return None
            node = self.root.children[length_key] = Node()
        for depth, tok in enumerate(tokens):
            if depth >= self.max_depth:
                break
            key = WILDCARD if _has_digit(tok) else tok
            if key in node.children:
                node = node.children[key]
            elif not create:
                nxt = node.children.get(WILDCARD)
                if nxt is None:
                    return None
                node = nxt
            elif key == WILDCARD or len(node.children) < self.max_children - 1:
                # створюємо нову гілку (одне місце резервується під <*>)
                node = node.children.setdefault(key, Node())
            else:
                node = node.children.setdefault(WILDCARD, Node())
        return node

    # ---- основний метод -------------------------------------------------------
    def add(self, message: str) -> str:
        tokens = tokenize(apply_masks(message))
        if not tokens:
            tokens = [""]
        leaf = self._leaf(tokens, create=True)
        assert leaf is not None
        cluster = self._fast_match(leaf.clusters, tokens)
        if cluster is None:
            cid = f"T{len(self.clusters) + 1:04d}"
            cluster = LogCluster(cid, list(tokens))
            leaf.clusters.append(cluster)
            self.clusters[cid] = cluster
        else:
            cluster.tokens = self._merge(cluster.tokens, tokens)
        cluster.size += 1
        self.templates[cluster.cluster_id] = " ".join(cluster.tokens)
        self.counts[cluster.cluster_id] = cluster.size
        return cluster.cluster_id

    def match(self, message: str) -> Optional[str]:
        """Пошук шаблону без зміни моделі (режим inference)."""
        tokens = tokenize(apply_masks(message))
        leaf = self._leaf(tokens, create=False)
        if leaf is None:
            return None
        c = self._fast_match(leaf.clusters, tokens)
        return c.cluster_id if c else None
