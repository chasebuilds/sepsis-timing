"""Percentiles and small summaries.

Percentile method (documented and tested): linear interpolation between the closest ranks,
the same as R type 7, NumPy's default and Excel PERCENTILE.INC. For n sorted values and a
percentile p (0 to 100), the position is h = (n - 1) * p / 100 counted from zero, and the
result is x[floor(h)] + (h - floor(h)) * (x[floor(h) + 1] - x[floor(h)]). One value is its own
percentile at every p. Nothing is rounded here; reports round to one decimal.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        raise ValueError("percentile of no values")
    if not 0 <= p <= 100:
        raise ValueError(f"percentile {p} is outside 0 to 100")
    xs = sorted(values)
    h = (len(xs) - 1) * p / 100
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def median(values: Sequence[float]) -> float:
    return percentile(values, 50)


def summary(values: Sequence[float]) -> dict[str, float]:
    """Median, p90 and p95 rounded to one decimal; an empty input gives zeros."""
    if not values:
        return {"median": 0.0, "p90": 0.0, "p95": 0.0}
    return {"median": round(median(values), 1), "p90": round(percentile(values, 90), 1),
            "p95": round(percentile(values, 95), 1)}


def pct(part: int, whole: int) -> float:
    """Percent to one decimal, 0.0 when there is nothing to divide by."""
    return round(100 * part / whole, 1) if whole else 0.0
