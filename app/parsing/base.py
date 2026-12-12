"""Спільний інтерфейс парсерів шаблонів журналів."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod

WILDCARD = "<*>"

# Попередня обробка (domain knowledge): маскування очевидних змінних частин
MASKS = [
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"),          # IPv4[:port]
    re.compile(r"\b0x[0-9a-fA-F]+\b"),                            # hex
    re.compile(r"(?<![\w.-])[-+]?\d+(?:\.\d+)?(?![\w.])"),      # окремі числа
]


def tokenize(message: str) -> list[str]:
    return message.strip().split()


def apply_masks(message: str) -> str:
    for rx in MASKS:
        message = rx.sub(WILDCARD, message)
    return message


class BaseParser(ABC):
    name = "base"

    def __init__(self) -> None:
        self.templates: dict[str, str] = {}
        self.counts: dict[str, int] = {}

    @abstractmethod
    def add(self, message: str) -> str:
        """Обробляє одне повідомлення, повертає ідентифікатор шаблону."""

    def parse_all(self, messages: list[str]) -> list[str]:
        return [self.add(m) for m in messages]

    def template_of(self, template_id: str) -> str:
        return self.templates[template_id]

    @staticmethod
    def extract_params(template: str, message: str) -> list[str]:
        """Значення змінних частин повідомлення відносно шаблону (за позиціями токенів)."""
        t_toks, m_toks = template.split(), message.split()
        if len(t_toks) != len(m_toks):
            return []
        return [m for t, m in zip(t_toks, m_toks) if t != m]
