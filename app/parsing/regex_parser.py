"""Базовий (baseline) парсер: маскування регулярними виразами.

Кожен токен, що містить цифру, замінюється на <*>; шаблоном вважається
отриманий рядок. Метод простий і швидкий, але не розпізнає змінних частин
без цифр (імена користувачів, назви таблиць, слова hit/miss тощо),
тому породжує надлишкову кількість шаблонів.
"""
from __future__ import annotations

import hashlib
import re

from app.parsing.base import WILDCARD, BaseParser, apply_masks

_HAS_DIGIT = re.compile(r"\d")


class RegexParser(BaseParser):
    name = "regex"

    def __init__(self) -> None:
        super().__init__()
        self._index: dict[str, str] = {}

    @staticmethod
    def to_template(message: str) -> str:
        toks = [WILDCARD if (_HAS_DIGIT.search(t) or WILDCARD in t) else t for t in apply_masks(message).split()]
        return " ".join(toks)

    def add(self, message: str) -> str:
        tpl = self.to_template(message)
        tid = self._index.get(tpl)
        if tid is None:
            tid = "R" + hashlib.md5(tpl.encode()).hexdigest()[:8]
            self._index[tpl] = tid
            self.templates[tid] = tpl
            self.counts[tid] = 0
        self.counts[tid] += 1
        return tid
