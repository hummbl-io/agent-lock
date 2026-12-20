"""Strict JSON object decoding for the CLI and static registries."""

import json
import math
from typing import Any


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _finite_number(token: str) -> float:
    number = float(token)
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return number


def require_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    raise ValueError("expected a JSON object")


def decode_object(text: str) -> dict[str, Any]:
    data = json.loads(
        text,
        object_pairs_hook=_unique_keys,
        parse_constant=_finite_number,
        parse_float=_finite_number,
    )
    return require_object(data)
