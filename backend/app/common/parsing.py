"""
Reading numbers out of configuration, one way everywhere.

Settings arrive as environment strings, JSON numbers, or JSON strings that were
a `${VAR}` until it was filled — the same number in three shapes. Two parsers
written by hand for two of those shapes disagreed about whitespace and zero, so
there is one of each kind here, and every caller says its own minimum.
"""

import math
from typing import Any


def parse_int(name: str, value: Any, *, minimum: int) -> int:
    """`value` as a whole number of at least `minimum`, or a ValueError naming `name`."""
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        value = int(value.strip())
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"'{name}' must be a whole number of at least {minimum}; got {value!r}")
    return value


def parse_float(name: str, value: Any, *, above: float) -> float:
    """
    `value` as a finite number greater than `above`, or a ValueError naming `name`.

    Finite, because JSON and float() both accept NaN and Infinity, and either
    as a timeout removes the bound it exists for — NaN by comparing false with
    everything, so `NaN <= above` passed for the wrong reason.
    """
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError(f"'{name}' must be a number greater than {above:g}; got {value!r}")
    if (
        not isinstance(value, int | float)
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value <= above
    ):
        raise ValueError(f"'{name}' must be a number greater than {above:g}; got {value!r}")
    return float(value)
