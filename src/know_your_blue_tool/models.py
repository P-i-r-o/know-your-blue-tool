"""Catalogue of known products."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources


@dataclass(frozen=True)
class Model:
    """A product and the settings it offers.

    Attributes:
        name: Commercial name.
        category: Product family, for example ``charger``.
        numbers: Product (bare tool) numbers.
        elo_numbers: Numbers of the electronics, shared between products.
        features: Names of supported commands.
    """

    name: str
    category: str
    numbers: tuple[str, ...]
    elo_numbers: tuple[str, ...]
    features: tuple[str, ...]

    @property
    def is_charger(self) -> bool:
        return self.category == "charger"


@lru_cache(maxsize=1)
def all_models() -> tuple[Model, ...]:
    """Return the whole catalogue."""
    text = resources.files(__package__).joinpath("data/models.json").read_text("utf-8")
    return tuple(
        Model(
            name=entry["name"],
            category=entry["category"],
            numbers=tuple(entry["numbers"]),
            elo_numbers=tuple(entry["elo_numbers"]),
            features=tuple(entry["features"]),
        )
        for entry in json.loads(text)
    )


def find_model(number: str) -> Model | None:
    """Find a product by its number, written forwards or backwards.

    Product numbers take precedence over electronics numbers.
    """
    candidates = {number, number[::-1]} - {""}
    models = all_models()
    for model in models:
        if candidates.intersection(model.numbers):
            return model
    for model in models:
        if candidates.intersection(model.elo_numbers):
            return model
    return None
