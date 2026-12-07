"""Deterministic size-aware batching for image inference jobs.

Jobs with similar aspect ratios and pixel budgets are grouped together. This
reduces pathological padding / allocator churn while hard-capping queued pixels.
"""
from __future__ import annotations

import math
from typing import Iterable


def _dimensions(job: dict) -> tuple[int, int]:
    w = int(job.get("pixel_width") or 0)
    h = int(job.get("pixel_height") or 0)
    if w <= 0 or h <= 0:
        pixels = int(job.get("pixel_count") or 1)
        w, h = pixels, 1
    return w, h


def bucket_key(job: dict) -> tuple[int, int]:
    w, h = _dimensions(job)
    area = max(1, w * h)
    aspect = max(w, h) / max(1, min(w, h))
    # Half-octave bins for area; quarter-octave bins for aspect ratio.
    area_bin = int(math.floor(math.log2(area) * 2))
    aspect_bin = int(math.floor(math.log2(aspect) * 4))
    return aspect_bin, area_bin


def build_batches(
    jobs: Iterable[dict],
    max_items: int = 8,
    max_pixels: int = 12_000_000,
    *,
    size_buckets: bool = True,
) -> list[list[dict]]:
    """Build deterministic batches respecting item-count and pixel budgets.

    A single image larger than max_pixels is emitted alone rather than dropped.
    The caller should render/cap such images before scheduling if a hard single
    image limit is required.
    """
    if max_items < 1 or max_pixels < 1:
        raise ValueError("max_items and max_pixels must be positive")
    rows = list(jobs)
    if size_buckets:
        rows.sort(key=lambda j: (bucket_key(j), int(j.get("page_no") or 0), j.get("job_id", "")))
    else:
        rows.sort(key=lambda j: (int(j.get("page_no") or 0), j.get("job_id", "")))

    batches: list[list[dict]] = []
    current: list[dict] = []
    current_pixels = 0
    for job in rows:
        w, h = _dimensions(job)
        pixels = int(job.get("pixel_count") or (w * h))
        would_overflow = current and (
            len(current) >= max_items or current_pixels + pixels > max_pixels
        )
        if would_overflow:
            batches.append(current)
            current, current_pixels = [], 0
        current.append(job)
        current_pixels += pixels
    if current:
        batches.append(current)
    return batches


def percentile(values: list[float], quantile: float) -> float | None:
    """Return a deterministic nearest-rank percentile (0 <= quantile <= 1)."""
    if not values:
        return None
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be between 0 and 1")
    ordered = sorted(float(v) for v in values)
    index = max(0, min(len(ordered) - 1, math.ceil(quantile * len(ordered)) - 1))
    return round(ordered[index], 2)
