"""
Quality checks for daily bars. Pure functions on rows (dicts with symbol, date, open, high, low, close,
volume, as ``fetch.rows_1d`` produces and ``bars_1d`` stores); no database or network access here.

Serious flags (restated, jump, pence_pounds, bad_ohlc) point at data that could quietly ruin a backtest.
Minor flags (zero_volume, gap) are worth a look but rarely wrong the numbers.
"""

from collections import defaultdict
from datetime import date
from typing import NamedTuple

from stocks.collector import config

SERIOUS = {"restated", "jump", "pence_pounds", "bad_ohlc"}


class Issue(NamedTuple):
    kind: str
    symbol: str
    date: str
    detail: str

    @property
    def serious(self) -> bool:
        return self.kind in SERIOUS

    def __str__(self) -> str:
        return f"{self.symbol} {self.date} {self.kind}: {self.detail}"


def _ratio_is_unit_switch(r: float) -> bool:
    return 80 <= r <= 125 or 1 / 125 <= r <= 1 / 80  # about 100x either way: pence vs pounds


def check_series(rows: list[dict]) -> list[Issue]:
    """Check one or more symbols' bars (any order). Returns issues sorted by symbol and date."""
    by_symbol = defaultdict(list)
    for r in rows:
        by_symbol[r["symbol"]].append(r)
    issues: list[Issue] = []
    for sym, bars in by_symbol.items():
        bars = sorted(bars, key=lambda r: r["date"])
        prev = None
        zero_days = []
        for r in bars:
            c, h, lo, day = r.get("close"), r.get("high"), r.get("low"), r["date"]
            if c is None:
                continue
            if c <= 0:
                issues.append(Issue("bad_ohlc", sym, day, f"close {c:g} is not positive"))
            elif h is not None and lo is not None and (h < lo or not lo * 0.999 <= c <= h * 1.001):
                issues.append(Issue("bad_ohlc", sym, day, f"close {c:g} outside low {lo:g} to high {h:g}"))
            if not r.get("volume"):
                zero_days.append(day)
            if prev is not None and prev["close"] > 0 and c > 0:
                ratio = c / prev["close"]
                if _ratio_is_unit_switch(ratio):
                    issues.append(Issue("pence_pounds", sym, day,
                                        f"close {prev['close']:g} -> {c:g} (x{ratio:.3g}): pence vs pounds?"))
                elif abs(ratio - 1) > config.CHECK_JUMP_PCT:
                    issues.append(Issue("jump", sym, day,
                                        f"close {prev['close']:g} -> {c:g} ({ratio - 1:+.0%}): split or bad data?"))
                gap = (date.fromisoformat(day) - date.fromisoformat(prev["date"])).days
                if gap > config.CHECK_GAP_DAYS:
                    issues.append(Issue("gap", sym, day, f"{gap} days since the bar on {prev['date']}"))
            prev = r
        if zero_days:
            shown = ", ".join(zero_days[:3]) + (" ..." if len(zero_days) > 3 else "")
            issues.append(Issue("zero_volume", sym, zero_days[0], f"{len(zero_days)} bar(s) with no volume ({shown})"))
    return sorted(issues, key=lambda i: (i.symbol, i.date, i.kind))


def check_restated(new_rows: list[dict], stored: dict[tuple[str, str], float]) -> list[Issue]:
    """Re-downloaded closes that differ from the stored ones: Yahoo has restated the history (a split or an
    adjustment), so overwriting would leave old and new bars on different bases. ``stored`` maps
    (symbol, date) to the stored close."""
    issues = []
    for r in new_rows:
        old, new = stored.get((r["symbol"], r["date"])), r.get("close")
        if old and new and abs(new / old - 1) > config.CHECK_RESTATED_PCT:
            issues.append(Issue("restated", r["symbol"], r["date"],
                                f"stored close {old:g}, Yahoo now says {new:g} ({new / old - 1:+.1%})"))
    return sorted(issues, key=lambda i: (i.symbol, i.date))


def summary(issues: list[Issue], limit: int = 10) -> list[str]:
    """Lines to print: serious issues first, capped at ``limit`` with a count of the rest."""
    ordered = sorted(issues, key=lambda i: (not i.serious, i.symbol, i.date))
    lines = [str(i) for i in ordered[:limit]]
    if len(ordered) > limit:
        lines.append(f"... and {len(ordered) - limit} more")
    return lines
