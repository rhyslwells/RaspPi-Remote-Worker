"""
Quality checks for daily bars. Pure functions on rows (dicts with symbol, date, open, high, low, close,
volume, as ``fetch.rows_1d`` produces and ``bars_1d`` stores); no database or network access here.

Serious flags (restated, split, pence_pounds, bad_ohlc) point at data that could quietly ruin a backtest.
Minor flags (big_move, zero_volume, gap) are worth a look but rarely wrong the numbers: on real data the
20%+ days are almost all earnings moves (NFLX -35% in April 2022, DUOL's results days), so a big move is
only serious when its ratio matches a stock split.
"""

import math
from collections import defaultdict
from datetime import date, datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

from stocks.collector import config

SERIOUS = {"restated", "split", "pence_pounds", "bad_ohlc", "duplicate"}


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


def _is_split_ratio(r: float) -> bool:
    """A close-to-close ratio within SPLIT_TOLERANCE of a common split (2:1, 3:2, 10:1 ...), either way."""
    return any(abs(r / s - 1) <= config.CHECK_SPLIT_TOLERANCE for f in config.CHECK_SPLIT_FACTORS
               for s in (f, 1 / f))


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
                    kind, note = ("split", "looks like a split ratio") if _is_split_ratio(ratio) else (
                        "big_move", "usually earnings or news")
                    issues.append(Issue(kind, sym, day,
                                        f"close {prev['close']:g} -> {c:g} ({ratio - 1:+.0%}): {note}"))
                gap = (date.fromisoformat(day) - date.fromisoformat(prev["date"])).days
                if gap > config.CHECK_GAP_DAYS:
                    issues.append(Issue("gap", sym, day, f"{gap} days since the bar on {prev['date']}"))
            prev = r
        if zero_days:
            shown = ", ".join(zero_days[:3]) + (" ..." if len(zero_days) > 3 else "")
            issues.append(Issue("zero_volume", sym, zero_days[0], f"{len(zero_days)} bar(s) with no volume ({shown})"))
    return sorted(issues, key=lambda i: (i.symbol, i.date, i.kind))


def check_hourly(rows: list[dict], meta: dict[str, tuple[str, float, float]]) -> list[Issue]:
    """Check hourly bars (dicts with symbol, ts as stored in ``bars_1h``, open, high, low, close, volume).
    ``meta`` maps a symbol to (IANA timezone, session open hour, session close hour), local time. Issues
    carry the exchange-local date. Kinds: duplicate, bad_ohlc, pence_pounds (serious); zero_volume,
    short_day (fewer bars than the feature minimum), long_day (more than the session has hours)."""
    by_symbol = defaultdict(list)
    for r in rows:
        by_symbol[r["symbol"]].append(r)
    issues: list[Issue] = []
    for sym, bars in by_symbol.items():
        tz, opens, closes = meta.get(sym, ("UTC", 0.0, 24.0))
        zone = ZoneInfo(tz)
        expected = math.ceil(closes - opens)
        bars = sorted(bars, key=lambda r: r["ts"])
        per_day, zero_days, prev, seen = defaultdict(int), [], None, set()
        for r in bars:
            local = datetime.fromisoformat(r["ts"].replace("Z", "+00:00")).astimezone(zone)
            day = local.date().isoformat()
            if r["ts"] in seen:
                issues.append(Issue("duplicate", sym, day, f"two bars start at {r['ts']}"))
                continue
            seen.add(r["ts"])
            per_day[day] += 1
            c, h, lo = r.get("close"), r.get("high"), r.get("low")
            if c is None:
                continue
            if c <= 0:
                issues.append(Issue("bad_ohlc", sym, day, f"{r['ts']} close {c:g} is not positive"))
            elif h is not None and lo is not None and (h < lo or not lo * 0.999 <= c <= h * 1.001):
                issues.append(Issue("bad_ohlc", sym, day, f"{r['ts']} close {c:g} outside low {lo:g} to high {h:g}"))
            if not r.get("volume"):
                zero_days.append(day)
            if prev and prev > 0 and c > 0 and _ratio_is_unit_switch(c / prev):
                issues.append(Issue("pence_pounds", sym, day, f"{r['ts']} close {prev:g} -> {c:g}: pence vs pounds?"))
            prev = c
        for day, n in sorted(per_day.items()):
            if n < config.HOURLY_MIN_BARS:
                issues.append(Issue("short_day", sym, day, f"{n} hourly bar(s), fewer than {config.HOURLY_MIN_BARS}"))
            elif n > expected:
                issues.append(Issue("long_day", sym, day, f"{n} hourly bars, session has about {expected}"))
        if zero_days:
            shown = ", ".join(zero_days[:3]) + (" ..." if len(zero_days) > 3 else "")
            issues.append(Issue("zero_volume", sym, zero_days[0], f"{len(zero_days)} bar(s) with no volume ({shown})"))
    return sorted(issues, key=lambda i: (i.symbol, i.date, i.kind))


def bars_per_day(rows: list[dict], tz: str) -> dict[str, int]:
    """Hourly bar count per exchange-local date, for reporting coverage."""
    zone, out = ZoneInfo(tz), defaultdict(int)
    for r in rows:
        out[datetime.fromisoformat(r["ts"].replace("Z", "+00:00")).astimezone(zone).date().isoformat()] += 1
    return dict(out)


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
