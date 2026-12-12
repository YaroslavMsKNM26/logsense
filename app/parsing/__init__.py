from __future__ import annotations

from app.config import settings
from app.parsing.base import BaseParser
from app.parsing.drain import DrainParser
from app.parsing.regex_parser import RegexParser

PARSERS = ("drain", "regex")


def make_parser(name: str = "drain", **kwargs) -> BaseParser:
    if name == "drain":
        return DrainParser(
            depth=kwargs.get("depth", settings.drain_depth),
            sim_threshold=kwargs.get("sim_threshold", settings.drain_sim_threshold),
            max_children=kwargs.get("max_children", settings.drain_max_children),
        )
    if name == "regex":
        return RegexParser()
    raise ValueError(f"Невідомий парсер: {name}")
