"""분포 통계 헬퍼(툴 없음) - geostats(attrib_stats)와 measure(measure_geometry)가 함께 쓴다.

값 배열을 받아 min/max/mean/std, 분위수, NaN/Inf 개수, 히스토그램으로 줄인다. 값 자체를 모델에게
보내지 않기 위해서다.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy


DEFAULT_PERCENTILES = (5.0, 25.0, 50.0, 75.0, 95.0)


def percentile_key(percent: float) -> str:
    """5 -> p05, 99.9 -> p99.9"""
    return f"p{int(percent):02d}" if float(percent).is_integer() else f"p{percent:g}"


def component_stats(
    values: numpy.ndarray, index: int | None, percentiles: Sequence[float] = DEFAULT_PERCENTILES
) -> dict[str, Any]:
    finite = values[numpy.isfinite(values)]
    stats: dict[str, Any] = {"nan": int(numpy.isnan(values).sum()), "inf": int(numpy.isinf(values).sum())}
    if finite.size:
        quantiles = numpy.quantile(finite, [p / 100.0 for p in percentiles])
        stats.update({
            "min": float(finite.min()),
            "max": float(finite.max()),
            "mean": float(finite.mean()),
            "std": float(finite.std()),
            "quantiles": {percentile_key(p): float(q) for p, q in zip(percentiles, quantiles)},
        })
    if index is not None:
        stats["index"] = index
    return stats


def histogram(values: numpy.ndarray, bins: int) -> dict[str, Any] | None:
    finite = values[numpy.isfinite(values)]
    if not finite.size:
        return None
    low, high = float(finite.min()), float(finite.max())
    if low == high:
        return {"edges": [low, high], "counts": [int(finite.size)], "constant": True}
    counts, edges = numpy.histogram(finite, bins=bins, range=(low, high))
    return {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts], "constant": False}


MAX_PERCENTILES = 12


def check_percentiles(percentiles: list[float] | None) -> tuple[float, ...]:
    if not percentiles:
        return DEFAULT_PERCENTILES
    if len(percentiles) > MAX_PERCENTILES:
        raise ValueError(f"{len(percentiles)} percentiles given. Max is {MAX_PERCENTILES}.")
    bad = [p for p in percentiles if not 0 <= p <= 100]
    if bad:
        raise ValueError(f"percentiles must be between 0 and 100: {bad}. E.g. [1, 50, 99].")
    return tuple(sorted(float(p) for p in percentiles))
