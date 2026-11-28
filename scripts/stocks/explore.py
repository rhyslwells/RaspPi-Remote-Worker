"""
Statistics for the stocks exploration notebooks (scripts/marimo/stocks_*.py).

Pure numpy and the standard library: no database writes, no network, nothing fitted for
trading. The only I/O is ``load_closes``, which reads daily bars from an open connection.
Kept out of the notebooks so the maths can be unit-tested (tests/test_stocks_explore.py).
"""

import math
from statistics import NormalDist

import numpy as np


def load_closes(conn, symbol: str) -> tuple[list[str], np.ndarray]:
    """Daily (dates, closes) for one symbol, oldest first, from bars_1d."""
    rows = conn.execute(
        "SELECT date, close FROM bars_1d WHERE symbol=? AND close IS NOT NULL AND close > 0 ORDER BY date",
        (symbol,),
    ).fetchall()
    return [r[0] for r in rows], np.array([r[1] for r in rows], dtype=float)


def log_returns(closes: np.ndarray) -> np.ndarray:
    return np.diff(np.log(closes))


def autocorr(r: np.ndarray, max_lag: int) -> np.ndarray:
    """Autocorrelation of a return series at lags 1..max_lag."""
    x = r - r.mean()
    denom = float(np.dot(x, x))
    if denom == 0:
        return np.zeros(max_lag)
    return np.array([float(np.dot(x[:-k], x[k:])) / denom for k in range(1, max_lag + 1)])


def variance_ratio(r: np.ndarray, q: int) -> float:
    """Var of overlapping q-day returns over q times the 1-day variance. 1 is a random walk,
    above 1 means moves tend to continue (trending), below 1 that they tend to reverse."""
    c = np.concatenate([[0.0], np.cumsum(r)])
    rq = c[q:] - c[:-q]
    v1 = float(np.var(r, ddof=1))
    return float(np.var(rq, ddof=1)) / (q * v1) if v1 else float("nan")


def past_future(r: np.ndarray, h: int) -> tuple[np.ndarray, np.ndarray]:
    """Overlapping pairs (past h-day return, next h-day return), one pair per day."""
    c = np.concatenate([[0.0], np.cumsum(r)])
    n = len(r)
    past = c[h : n - h + 1] - c[0 : n - 2 * h + 1]
    future = c[2 * h : n + 1] - c[h : n - h + 1]
    return past, future


def past_future_corr(r: np.ndarray, h: int) -> float:
    past, future = past_future(r, h)
    if len(past) < 3 or past.std() == 0 or future.std() == 0:
        return float("nan")
    return float(np.corrcoef(past, future)[0, 1])


def momentum_hit_stats(r: np.ndarray, h: int) -> dict:
    """How often the sign of the past h days matched the next h days, against the share of
    next-h-day windows that simply went up (what always-long would 'hit')."""
    past, future = past_future(r, h)
    mask = past != 0
    return {
        "momentum_hit": float(np.mean(np.sign(past[mask]) == np.sign(future[mask]))) if mask.any() else float("nan"),
        "up_share": float(np.mean(future > 0)),
        "pairs": int(len(past)),
    }


def shuffle_null(r: np.ndarray, stat, n: int = 300, seed: int = 0) -> np.ndarray:
    """Values of ``stat(returns)`` over ``n`` random orderings of the same returns. Shuffling
    destroys any serial structure but keeps the return distribution, so this is what the
    statistic looks like when there is nothing to find (including the overlap quirks)."""
    rng = np.random.default_rng(seed)
    return np.array([stat(rng.permutation(r)) for _ in range(n)])


def empirical_p(observed: float, null: np.ndarray) -> float:
    """Two-sided share of shuffled values at least as extreme as the observed one."""
    return float((1 + np.sum(np.abs(null - np.mean(null)) >= abs(observed - np.mean(null)))) / (1 + len(null)))


def required_trades(edge_bps: float, sigma_bps: float, alpha: float = 0.05, power: float = 0.8) -> float:
    """Independent trades needed to show a mean net edge of ``edge_bps`` per trade (one-sided test
    at ``alpha`` with the given power) when single trades vary by ``sigma_bps``."""
    if edge_bps <= 0:
        return math.inf
    nd = NormalDist()
    z = nd.inv_cdf(1 - alpha) + nd.inv_cdf(power)
    return (z * sigma_bps / edge_bps) ** 2


def block_bootstrap_ci(x: np.ndarray, block: int, n: int = 2000, seed: int = 0, level: float = 0.95):
    """Mean of ``x`` with a moving-block bootstrap interval. Blocks keep neighbouring values
    together, so overlapping trades are not counted as independent. Returns (mean, lo, hi)."""
    x = np.asarray(x, dtype=float)
    size = len(x)
    if size == 0:
        return float("nan"), float("nan"), float("nan")
    block = max(1, min(block, size))
    rng = np.random.default_rng(seed)
    starts = np.arange(size - block + 1)
    per = math.ceil(size / block)
    means = np.empty(n)
    for i in range(n):
        picks = rng.choice(starts, per)
        sample = np.concatenate([x[s : s + block] for s in picks])[:size]
        means[i] = sample.mean()
    tail = (1 - level) / 2
    lo, hi = np.quantile(means, [tail, 1 - tail])
    return float(x.mean()), float(lo), float(hi)
