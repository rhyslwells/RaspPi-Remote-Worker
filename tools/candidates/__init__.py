"""
Candidate forecasting models under exploration, and the contract they answer.

A candidate is a model that is *not* in the live set yet. It is written here, measured by
``tools/stocks_candidates.py`` against the live models on the same days, and only then (if it earns it)
graduated into ``scripts/stocks/forecaster/``. Nothing here runs on the Pi and nothing here writes to
``data/stocks.db``: the harness works on a scratch copy.

Add a new candidate
-------------------
1. Write a module beside this one with a class answering the ``Candidate`` protocol below.
2. Add it to ``REGISTRY``.
3. ``python tools/stocks_candidates.py --candidate <name>``.

The contract (and why it is shaped this way)
--------------------------------------------
``fit`` and ``predict`` are separate because a real run refits on a schedule and forecasts every night:
the harness calls ``fit`` only on refit days, exactly as ``RidgeBook`` does, so a candidate cannot
accidentally be measured with a model fitted on data it would not have had. Everything a candidate may
look at arrives in ``Series``, and it must read only rows ``0..i`` of it. A candidate that peeks at
``i + 1`` will score well here and lose money in the ledger, so the harness tests for it
(``--selftest``).

``predict`` returns a median move and, where the model has one of its own, a q10/q90 move. Returning
``nan`` for the band means "use the shared volatility band", which is what every live model does today;
a candidate with its own band (the analogue model, the state-space model) is the only way the q10-q90
range can ever be tighter than that shared one, so it is worth returning when the model has it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple, Protocol

import numpy as np
import pandas as pd

LAMBDA = 0.94  # EWMA decay for daily volatility, as in forecaster/features.py
WEEK, MONTH, YEAR = 5, 21, 252


class Pred(NamedTuple):
    """One horizon's forecast as simple returns on the issue close. ``q10``/``q90`` are nan when the
    model has no band of its own and the shared volatility band should be used."""

    median: float
    q10: float = float("nan")
    q90: float = float("nan")


@dataclass
class Series:
    """One stock's causal history: everything a candidate is allowed to look at.

    Every array is one entry per daily bar and is causal, so ``x[:i + 1]`` is exactly what was knowable
    at the close of day ``i``. ``rv``/``late_mom`` are NaN before hourly data starts (Feb 2024), which is
    why ``vol`` is built from daily returns instead: a daily-only candidate can then use the full history.
    """

    symbol: str
    dates: np.ndarray        # ISO dates, ascending
    closes: np.ndarray       # daily closes
    logc: np.ndarray         # log closes
    ret1: np.ndarray         # daily log return (NaN on row 0)
    vol: np.ndarray          # EWMA daily volatility from daily returns: defined over the whole history
    rv: np.ndarray           # realised variance from hourly bars (NaN where absent)
    late_mom: np.ndarray     # last-two-hourly-bars log return (NaN where absent)
    has_hourly: np.ndarray   # bool: the day has usable hourly features
    peer: np.ndarray         # mean daily log return of the OTHER watchlist stocks that day
    feats: pd.DataFrame      # named daily features, all unit-free (see daily_features)

    def __len__(self) -> int:
        return len(self.closes)


class Candidate(Protocol):
    """What ``tools/stocks_candidates.py`` requires of a model under exploration."""

    name: str          # short slug; the scratch model name becomes "<name>_w<window>"
    version: str       # recorded as model_version, so two tries can be told apart
    needs_hourly: bool  # True if it cannot forecast on a day without hourly features
    horizons: tuple[int, ...] | None  # None = answer every step the harness asks for

    def fit(self, s: Series, upto: int, window: int) -> object:
        """Fit on rows ``0..upto`` only, using at most the last ``window`` of them. Return whatever
        ``predict`` needs, or None when there is too little data (the candidate then abstains)."""

    def predict(self, fit: object, s: Series, i: int, horizons: tuple[int, ...]) -> dict[int, Pred]:
        """Forecast from the close of row ``i``. Omit a horizon to abstain on it."""


# --- shared helpers ------------------------------------------------------------------------------


def ewma_vol(ret: np.ndarray, lam: float = LAMBDA) -> np.ndarray:
    """EWMA daily volatility of a return series, causal: ``out[t]`` uses returns up to and including t."""
    out = np.full(len(ret), np.nan)
    cur = np.nan
    for t, r in enumerate(ret):
        if not math.isfinite(r):
            out[t] = cur
            continue
        cur = r * r if math.isnan(cur) else lam * cur + (1 - lam) * r * r
        out[t] = math.sqrt(cur) if cur > 0 else np.nan
    return out


def daily_features(logc: np.ndarray, closes: np.ndarray, vol: np.ndarray, peer: np.ndarray,
                   volume: np.ndarray | None = None) -> pd.DataFrame:
    """The daily, unit-free features a candidate may use. Causal by construction.

    These are the long-hold signals the live ridge models never see, because those read hourly bars and so
    are capped at the ~700 days with hourly data. All of them are available over the full ~1,500 daily bars.

    - ``mom12_1``: 12-month momentum skipping the last month, scaled by volatility
    - ``from_high``: log distance below the 252-day high (0 at a new high, negative below it)
    - ``rev5``: last week's return, negated and volatility-scaled (short-term reversal)
    - ``peer_rel``: the stock's last-month return minus its peers' (relative strength)
    - ``peer1``: the peer group's return today, volatility-scaled (the market covariate)
    """
    n = len(logc)
    sc = np.where(np.isfinite(vol) & (vol > 0), vol, np.nan)

    def lag_ret(k: int) -> np.ndarray:
        r = np.full(n, np.nan)
        if k < n:
            r[k:] = logc[k:] - logc[:-k]
        return r

    r21, r252 = lag_ret(MONTH), lag_ret(YEAR)
    mom12_1 = (r252 - r21) / (sc * math.sqrt(YEAR - MONTH))
    roll_high = pd.Series(closes).rolling(YEAR, min_periods=MONTH).max().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        from_high = np.log(closes / roll_high)
    rev5 = -lag_ret(WEEK) / (sc * math.sqrt(WEEK))
    peer21 = pd.Series(peer).rolling(MONTH, min_periods=MONTH).sum().to_numpy()
    peer_rel = (r21 - peer21) / (sc * math.sqrt(MONTH))
    peer1 = peer / sc
    cols = {"mom12_1": mom12_1, "from_high": from_high, "rev5": rev5,
            "peer_rel": peer_rel, "peer1": peer1}
    return pd.DataFrame(cols)


FEATURE_NAMES = ("mom12_1", "from_high", "rev5", "peer_rel", "peer1")


def scaled_target(logc: np.ndarray, vol: np.ndarray, t: np.ndarray, h: int) -> np.ndarray:
    """The h-day log return from each row in ``t``, divided by that row's volatility times sqrt(h):
    unit-free, so rows from calm and turbulent stretches are comparable."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return (logc[t + h] - logc[t]) / (vol[t] * math.sqrt(h))


def unscale(z: float, vol_now: float, h: int) -> float:
    """A scaled log return back to a simple return on the issue close."""
    if not math.isfinite(z) or not math.isfinite(vol_now):
        return float("nan")
    return math.expm1(z * vol_now * math.sqrt(h))


def build_registry() -> dict:
    """Imported lazily so a missing optional dependency only breaks its own candidate."""
    from candidates import analogue, local_trend

    reg: dict = {analogue.Analogue.name: analogue.Analogue,
                 local_trend.LocalTrend.name: local_trend.LocalTrend}
    try:
        from candidates import gbm
        reg[gbm.Gbm.name] = gbm.Gbm
    except ImportError:  # lightgbm only arrives with the heavy `autogluon` extra
        pass
    return reg
