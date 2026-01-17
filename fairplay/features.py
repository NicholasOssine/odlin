from __future__ import annotations

import numpy as np

FEATURE_VERSION = "quick-clock-v1"


def finite(value):
    return float(value) if value is not None and np.isfinite(value) else None


def mean(values):
    return finite(np.mean(values)) if len(values) else None


def median(values):
    return finite(np.median(values)) if len(values) else None


def corr(a, b):
    if len(a) < 5 or np.std(a) < 1e-8 or np.std(b) < 1e-8:
        return None
    return finite(np.corrcoef(a, b)[0, 1])


def elapsed(previous, current, increment, tolerance=1.0):
    if previous is None or current is None or current < 0:
        return None
    value = previous + increment - current
    if value < -tolerance or value > previous + increment + tolerance:
        return None
    return max(0.0, value)
