#!/usr/bin/env python3
"""
Measure the per-stock band (``forecaster/bands.py``) against the shared volatility band it replaces.

    python tools/stocks_bands.py                        # every stock, every hold, 400 issue days
    python tools/stocks_bands.py --symbol V NFLX --holdout-days 600
    python tools/stocks_bands.py --parts                # what each of the three parts contributes

The database is opened **read-only** and nothing is written anywhere: the band is recomputed walk-forward
and compared against the outcome that actually happened. Both bands are measured on the same issue days,
refitting on the same schedule the models use (every ``--refit`` issue days), so the only difference
between the two columns is the band itself.

What to read
------------
A band is better only if it is **narrower at the same coverage**. A narrow band that holds 64% of
outcomes when it aims at 80% is not tight, it is overconfident, and it will tell you a trade is safe
when it is not. So the honest comparison is ``width`` *and* ``cover`` together, plus ``w80``: the width
each band would need for true 80% coverage.
"""

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from stocks.collector import config, db  # noqa: E402
from stocks.collector.cli import select  # noqa: E402
from stocks.forecaster import bands, engine, features, models  # noqa: E402


def series_for(conn, entry: dict) -> dict | None:
    """Closes plus the realized-variance inputs the band needs, with squared daily returns standing in
    where there are no hourly bars, so the band is defined over the whole daily history."""
    bars = engine.load_bars(conn, entry)
    if len(bars) < 2 * config.DAILY_HORIZONS[-1] + bands.HAR_MIN_ROWS:
        return None
    closes = bars["close"].to_numpy(dtype=float)
    logc = np.log(closes)
    ret1 = np.concatenate([[np.nan], np.diff(logc)])
    rv = bars["rv"].to_numpy(dtype=float) if "rv" in bars else np.full(len(bars), np.nan)
    rv = np.where(np.isfinite(rv), rv, ret1**2)  # the fallback: a day's squared return
    ewma = features.ewma_rv(rv)
    return {"dates": bars["date"].to_numpy(dtype=str), "closes": closes, "logc": logc,
            "rv": rv, "ewma": ewma}


def run(conn, entries: list[dict], holdout: int, refit: int) -> pd.DataFrame:
    panel = {}
    for e in entries:
        s = series_for(conn, e)
        if s is not None:
            panel[e["yahoo"]] = s
    book = bands.BandBook()
    for sym, s in panel.items():
        book.add(sym, s["logc"], s["rv"], s["ewma"])

    rows = []
    for sym, s in panel.items():
        n = len(s["closes"])
        for h in config.DAILY_HORIZONS:
            first = max(bands.HAR_MIN_ROWS + 21, n - holdout)
            for i in range(first, n - h):
                upto = i - (i - first) % refit  # the last refit day, never after i
                old = models.sigma(s["closes"][: i + 1], h, float(s["ewma"][i]))
                if not math.isfinite(old) or old <= 0:
                    continue
                lo_new, hi_new, _ = book.band(sym, h, i, upto, 0.0)
                if not math.isfinite(lo_new) or not math.isfinite(hi_new):
                    continue
                actual = float(s["closes"][i + h] / s["closes"][i] - 1)
                rows.append({
                    "symbol": sym, "h": h, "actual": actual,
                    "old_lo": -bands.Z80 * old, "old_hi": bands.Z80 * old,
                    "new_lo": lo_new, "new_hi": hi_new,
                })
    return pd.DataFrame(rows)


def summarise(df: pd.DataFrame, by: str = "h") -> pd.DataFrame:
    out = []
    keys = sorted(df[by].unique())
    for k in keys:
        g = df[df[by] == k]
        for tag in ("old", "new"):
            lo, hi = g[f"{tag}_lo"].to_numpy(), g[f"{tag}_hi"].to_numpy()
            width = (hi - lo) * 100
            cover = ((g.actual >= lo) & (g.actual <= hi)).mean() * 100
            half = (hi - lo) / 2
            with np.errstate(divide="ignore", invalid="ignore"):
                z = np.where(half > 0, np.abs(g.actual.to_numpy()) / half, np.nan)
            scale = np.nanpercentile(z, 80)
            out.append({by: k, "band": tag, "n": len(g), "width_%": width.mean(),
                        "cover_%": cover, "w80_%": width.mean() * scale})
    r = pd.DataFrame(out)
    piv = r.pivot(index=by, columns="band", values=["width_%", "cover_%", "w80_%"])
    piv.columns = [f"{a}_{b}" for a, b in piv.columns]
    piv["n"] = r[r.band == "new"].set_index(by)["n"]
    piv["w80_change_%"] = (piv["w80_%_new"] / piv["w80_%_old"] - 1) * 100
    return piv


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbol", nargs="*")
    p.add_argument("--holdout-days", type=int, default=400)
    p.add_argument("--refit", type=int, default=config.AG_REFIT_DAYS)
    p.add_argument("--parts", action="store_true", help="also break the result down per stock")
    args = p.parse_args()

    conn = db.connect_ro()
    try:
        df = run(conn, select(args.symbol), args.holdout_days, args.refit)
    finally:
        conn.close()
    if df.empty:
        print("no rows")
        return 1

    cols = ["n", "width_%_old", "width_%_new", "cover_%_old", "cover_%_new",
            "w80_%_old", "w80_%_new", "w80_change_%"]
    print("\n=== the band, by hold length (old = shared volatility band, new = per stock) ===")
    print(summarise(df)[cols].to_string(float_format=lambda v: f"{v:9.2f}"))
    print("""
width_%   mean q10-q90 width, % of the issue price
cover_%   share of outcomes inside it; both bands aim at 80
w80_%     the width that band would need for TRUE 80% coverage: the honest comparison
w80_change_%  negative means the new band is genuinely tighter at the same confidence""")

    if args.parts:
        for h in config.DAILY_HORIZONS:
            print(f"\n--- {h}-day hold, per stock ---")
            print(summarise(df[df.h == h], by="symbol")[cols].to_string(
                float_format=lambda v: f"{v:9.2f}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
