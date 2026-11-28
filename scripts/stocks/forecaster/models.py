"""
Baseline forecast models. Each takes the daily closes up to the issue date (oldest first) and a
horizon in trading days and returns the median simple return it expects over that horizon.
Nothing is fitted or tuned: these exist to be beaten (naive) or to show what a trivial rule
does after costs. The spread (the q10 to q90 band) is shared by all models, from recent volatility.
"""

import math

import numpy as np

WARMUP = 61  # closes needed: 60 daily returns


def naive(closes: np.ndarray, h: int) -> float:
    """Tomorrow looks like today: no move, so it never trades. The baseline everything is judged against."""
    return 0.0


def drift_60(closes: np.ndarray, h: int) -> float:
    """The average daily return of the last 60 sessions, carried forward h sessions."""
    mean_log = float(np.mean(np.diff(np.log(closes[-WARMUP:]))))
    return math.exp(mean_log * h) - 1


def momentum_20(closes: np.ndarray, h: int) -> float:
    """The last 20 sessions' pace carried forward: that return, scaled to h sessions."""
    past = closes[-1] / closes[-21] - 1
    return past * h / 20


# name -> (function, version recorded with each forecast)
MODELS = {
    "naive": (naive, "naive-1"),
    "drift_60": (drift_60, "drift60-1"),
    "momentum_20": (momentum_20, "mom20-1"),
}


def sigma(closes: np.ndarray, h: int) -> float:
    """Spread of an h-session return: recent daily volatility times sqrt(h)."""
    return float(np.std(np.diff(np.log(closes[-WARMUP:])), ddof=1)) * math.sqrt(h)
