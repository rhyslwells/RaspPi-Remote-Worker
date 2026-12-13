#!/usr/bin/env python3
"""
Measure a candidate forecasting model against the live ones, on the same days, with the same scoring code.

    python tools/stocks_candidates.py                                   # every candidate, default windows
    python tools/stocks_candidates.py --candidate analogue --window 252
    python tools/stocks_candidates.py --window 126 252 504 0            # 0 = every bar available
    python tools/stocks_candidates.py --candidate analogue --explain AAPL --hold 21
    python tools/stocks_candidates.py --selftest                        # look-ahead check, writes nothing

Why this exists
---------------
The objective is suggestions that make money in the ledger, so a candidate has to be judged on what the
ledger will judge it on, not on a private score. Everything here therefore goes through the real pipeline:
candidate forecasts are written with ``engine.write_forecast`` and scored with ``engine.evaluate``, the
same functions the nightly run uses, so cost, stake, direction threshold, always-long and band coverage
all mean exactly what they mean on the dashboard. A candidate that wins here wins on the real measure,
and graduating it is a move into ``scripts/stocks/forecaster/`` plus a name in ``models.NAMES`` -- not a
rewrite.

``data/stocks.db`` is only read. It is copied once to a scratch file; every write happens there and the
scratch file is deleted at the end unless ``--keep`` names one. Nothing touches the Pi.

Fairness rules, and why each one is here
----------------------------------------
- **Same days.** The live models forecast only on days with hourly features, which caps them at about 700
  days. A daily-only candidate could forecast on all ~1,500. By default candidates are held to the same
  issue days, so a comparison is like for like; ``--all-days`` relaxes it to show what the extra days buy.
  Training is never restricted this way: a candidate may *train* on the full daily history whatever window
  it is given. More training data with identical test days is the whole point.
- **Paired accuracy.** Error skill is computed against ``naive`` on the identical (stock, day, hold) rows,
  never on each model's own sample. Two models measured on different days are not comparable, and the
  difference is large enough to flip the sign of the answer.
- **No-trade rows count.** ``forecast_evals.status`` is 'scored' only when a forecast took a side, so
  filtering on it silently drops every no-trade row -- which is most of them, and all of ``naive``'s.
  Accuracy here uses 'scored' and 'no_trade' together; profit counts a no-trade as the zero it earns.
- **Independent trades.** Daily-issued h-day forecasts overlap, so the trade count overstates the evidence.
  A non-overlapping count is reported beside it; read that one.
"""

import argparse
import logging
import math
import shutil
import sqlite3
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))

from stocks.collector import config, db  # noqa: E402
from stocks.collector.cli import select  # noqa: E402
from stocks.forecaster import engine, models  # noqa: E402

import candidates as cand_api  # noqa: E402

logger = logging.getLogger("candidates")
LIVE_MODELS = ("naive", "ridge_stock", "ridge_pooled", "ensemble", "ag_direct")
DEFAULT_WINDOWS = (126, 252, 504)


# --- data ----------------------------------------------------------------------------------------


def build_panel(conn, entries: list[dict]) -> dict[str, cand_api.Series]:
    """One ``Series`` per stock, with the peer factor aligned across the watchlist.

    The peer factor is deliberately **lagged by one day**. The watchlist spans London, Frankfurt and New
    York: SHEL.L closes at 16:30 London, hours before the US close, so the US stocks' same-day return is
    not knowable at SHEL's close. Using it would be look-ahead on exactly the stock where the peer factor
    matters least (SHEL's beta to the group measures 0.02). One shared lag keeps every stock honest.
    """
    raw: dict[str, pd.DataFrame] = {}
    for e in entries:
        bars = engine.load_bars(conn, e)
        if len(bars) > cand_api.YEAR:
            raw[e["yahoo"]] = bars

    rets = {}
    for sym, bars in raw.items():
        r = pd.Series(np.log(bars["close"].to_numpy(dtype=float)), index=bars["date"]).diff()
        rets[sym] = r
    panel = pd.DataFrame(rets)

    out: dict[str, cand_api.Series] = {}
    for sym, bars in raw.items():
        closes = bars["close"].to_numpy(dtype=float)
        logc = np.log(closes)
        ret1 = np.concatenate([[np.nan], np.diff(logc)])
        vol = cand_api.ewma_vol(ret1)
        others = panel.drop(columns=[sym]).mean(axis=1).shift(1)  # lagged: see the docstring
        peer = others.reindex(bars["date"]).to_numpy(dtype=float)
        rv = bars["rv"].to_numpy(dtype=float) if "rv" in bars else np.full(len(bars), np.nan)
        late = bars["late_mom"].to_numpy(dtype=float) if "late_mom" in bars else np.full(len(bars), np.nan)
        feats = cand_api.daily_features(logc, closes, vol, peer)
        out[sym] = cand_api.Series(
            symbol=sym, dates=bars["date"].to_numpy(dtype=str), closes=closes, logc=logc, ret1=ret1,
            vol=vol, rv=rv, late_mom=late, has_hourly=np.isfinite(rv) & np.isfinite(late),
            peer=peer, feats=feats)
    return out


def live_issue_days(conn, symbol: str) -> set[str]:
    """The issue timestamps the live models actually used for this stock, so a candidate can be held to
    exactly the same days."""
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT issued_at FROM forecasts WHERE symbol=? AND bar_size='1d' AND model='naive'",
        (symbol,))}


# --- the walk-forward run -------------------------------------------------------------------------


def run_candidate(conn, entries: list[dict], panel: dict, maker, window: int, holdout: int,
                  refit: int, all_days: bool) -> dict:
    """Issue one candidate's forecasts over the last ``holdout`` issue days of each stock, refitting every
    ``refit`` days on at most ``window`` trailing bars (0 = all of them). Returns counts."""
    model_name = f"{maker.name}_w{window or 0}"
    stats = {"model": model_name, "rows": 0, "abstained": 0, "fits": 0, "days": 0}
    for e in entries:
        s = panel.get(e["yahoo"])
        if s is None:
            continue
        bars = engine.load_bars(conn, e)
        allowed = None if all_days else live_issue_days(conn, e["yahoo"])
        inst = maker()
        want = tuple(h for h in config.forecast_steps()
                     if inst.horizons is None or h in inst.horizons)
        n = len(s)
        first = max(cand_api.YEAR, n - holdout)
        fit, fit_at = None, -1
        for i in range(first, n):
            issued = engine.close_ts(s.dates[i], e)
            if allowed is not None and issued not in allowed:
                continue
            if inst.needs_hourly and not s.has_hourly[i]:
                continue
            stats["days"] += 1
            if fit is None or i - fit_at >= refit:
                w = window if window else i + 1
                fit = inst.fit(s, i, w)   # rows 0..i only
                fit_at = i
                stats["fits"] += 1
            preds = inst.predict(fit, s, i, want)
            if not preds:
                stats["abstained"] += 1
                continue
            closes = s.closes[: i + 1]
            last = float(closes[-1])
            trained = engine.close_ts(s.dates[fit_at], e)
            for h, p in sorted(preds.items()):
                if not math.isfinite(p.median):
                    continue
                sig = models.sigma(closes, h)
                q10 = p.q10 if math.isfinite(p.q10) else p.median - engine.Z90 * sig
                q90 = p.q90 if math.isfinite(p.q90) else p.median + engine.Z90 * sig
                own = math.isfinite(p.q10) and math.isfinite(p.q90)
                half = (q90 - q10) / 2 if own else engine.Z90 * sig
                p_up = engine.phi(p.median / (half / engine.Z90)) if half > 0 else 0.5
                stats["rows"] += engine.write_forecast(
                    conn, e, bars, i, h, model_name, maker.version, trained, "backfill",
                    last * (1 + p.median), last * (1 + q10), last * (1 + q90), p_up)
        conn.commit()
    for e in entries:
        engine.evaluate(conn, e, engine.load_bars(conn, e))
    conn.commit()
    return stats


# --- scoring -------------------------------------------------------------------------------------

SCORE_SQL = """
SELECT f.model, f.symbol, f.horizon_bars AS h, f.issued_at, f.direction,
       e.actual_return, e.pred_return, e.abs_error, e.in_band, e.pnl_gbp,
       e.baseline_long_pnl_gbp, e.direction_hit, e.status,
       (f.q90 - f.q10) / f.last_close AS band
FROM forecasts f JOIN forecast_evals e ON e.forecast_id = f.id
WHERE f.bar_size = '1d' AND e.status IN ('scored', 'no_trade')
"""


def load_scores(conn) -> pd.DataFrame:
    rows = conn.execute(SCORE_SQL).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


def independent_trades(df: pd.DataFrame, h: int) -> int:
    """Greedy count of non-overlapping trades: within a stock, take a trade then skip h issue days."""
    total = 0
    for _, g in df[df.direction != "no_trade"].groupby("symbol"):
        last = None
        for d in sorted(g.issued_at):
            if last is None or (pd.Timestamp(d) - pd.Timestamp(last)).days >= h * 7 / 5:
                total += 1
                last = d
    return total


def report(conn, names: list[str], holds: tuple) -> pd.DataFrame:
    """One row per (hold, model): accuracy paired against naive on identical rows, band behaviour, and the
    ledger measures. Models not present are skipped."""
    df = load_scores(conn)
    if df.empty:
        return df
    df = df[df.model.isin(names)]
    nv = df[df.model == "naive"][["symbol", "h", "issued_at", "abs_error"]].rename(
        columns={"abs_error": "ae_naive"})
    out = []
    for h in holds:
        for m in names:
            g = df[(df.model == m) & (df.h == h)]
            if g.empty:
                continue
            paired = g.merge(nv[nv.h == h].drop(columns="h"), on=["symbol", "issued_at"], how="inner")
            skill = (1 - paired.abs_error.mean() / paired.ae_naive.mean()) * 100 if len(paired) else np.nan
            trades = g[g.direction != "no_trade"]
            # Raw width cannot be compared across models whose bands are calibrated differently: a narrow
            # band that only holds 64% of outcomes is not tighter, it is wrong. band80_% rescales each
            # model's band to the width it would need for an honest 80% coverage, which is the only
            # width worth comparing. A model beats the shared volatility band only if it wins on this.
            half = g.band.to_numpy(dtype=float) / 2
            miss = (g.actual_return - g.pred_return).abs().to_numpy(dtype=float)
            with np.errstate(divide="ignore", invalid="ignore"):
                z = np.where(half > 0, miss / half, np.nan)
            scale = np.nanpercentile(z, 80) if np.isfinite(z).any() else np.nan
            out.append({
                "hold": h, "model": m, "n": len(g), "paired": len(paired),
                "skill_%": skill,
                "band_%": g.band.mean() * 100,
                "cover_%": g.in_band.mean() * 100,
                "band80_%": g.band.mean() * scale * 100,
                "trades": len(trades),
                "indep": independent_trades(g, h),
                "hit_%": trades.direction_hit.mean() * 100 if len(trades) else np.nan,
                "p&l/sugg": g.pnl_gbp.mean(),
                "p&l/trade": trades.pnl_gbp.mean() if len(trades) else np.nan,
                "long_/sugg": g.baseline_long_pnl_gbp.mean(),
            })
    return pd.DataFrame(out)


def show(r: pd.DataFrame) -> None:
    if r.empty:
        print("no scored rows")
        return
    cols = ["model", "n", "paired", "skill_%", "band_%", "cover_%", "band80_%", "trades", "indep",
            "hit_%", "p&l/sugg", "p&l/trade", "long_/sugg"]
    for h in sorted(r.hold.unique()):
        g = r[r.hold == h].sort_values("skill_%", ascending=False)
        print(f"\n--- {h}-day hold " + "-" * 58)
        print(g[cols].to_string(index=False, float_format=lambda v: f"{v:8.2f}", na_rep="   -"))
    print("""
skill_%     error skill against naive on identical rows (positive = closer than "no change")
band_%      mean q10-q90 width, % of the issue price; cover_% should be 80
band80_%    that width rescaled to honest 80% coverage: THE band comparison. Lower is better,
            and a band_% below band80_% simply means the model is overconfident
indep       non-overlapping trades: the honest sample size. Under ~30 read nothing into p&l
p&l/sugg    GBP per suggestion after costs, no-trades counted as the 0 they earn (stake £10)
long_/sugg  what buying every time would have earned over the same days""")


# --- look-ahead self-test --------------------------------------------------------------------------


def selftest(conn, entries: list[dict], panel: dict, registry: dict, window: int = 252) -> int:
    """A candidate must give the same forecast when every bar after the issue day is destroyed. If it does
    not, it is reading the future and any score it earns is fiction."""
    bad = 0
    for name, maker in registry.items():
        for e in entries[:3]:
            s = panel.get(e["yahoo"])
            if s is None:
                continue
            i = len(s) - 40
            inst = maker()
            want = tuple(h for h in (1, 5, 21) if inst.horizons is None or h in inst.horizons)
            full = inst.predict(inst.fit(s, i, window), s, i, want)
            cut = cand_api.Series(**{**s.__dict__})
            for arr in ("closes", "logc", "ret1", "vol", "rv", "late_mom", "peer"):
                a = getattr(cut, arr).copy()
                a[i + 1:] = np.nan
                setattr(cut, arr, a)
            cut.feats = s.feats.copy()
            cut.feats.iloc[i + 1:] = np.nan
            inst2 = maker()
            after = inst2.predict(inst2.fit(cut, i, window), cut, i, want)
            same = (set(full) == set(after)
                    and all(abs(full[h].median - after[h].median) < 1e-9 for h in full))
            print(f"  {name:10s} {e['yahoo']:7s} {'ok' if same else 'LOOK-AHEAD'}"
                  f"  ({len(full)} horizons)")
            bad += 0 if same else 1
    return bad


# --- cli -----------------------------------------------------------------------------------------


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--candidate", nargs="*", help="candidate names (default: all registered)")
    p.add_argument("--window", nargs="*", type=int, default=list(DEFAULT_WINDOWS),
                   help="trailing training bars; 0 means every bar available")
    p.add_argument("--symbol", nargs="*", help="tickers (default: the watchlist)")
    p.add_argument("--holdout-days", type=int, default=400, help="issue days measured per stock")
    p.add_argument("--refit", type=int, default=config.AG_REFIT_DAYS, help="issue days between refits")
    p.add_argument("--all-days", action="store_true",
                   help="also forecast on days the live models skip (no hourly bars)")
    p.add_argument("--source", help="database to copy (default: data/stocks.db or STOCKS_DB)")
    p.add_argument("--keep", help="keep the scratch database at this path")
    p.add_argument("--explain", help="after the run, explain one stock's latest forecast")
    p.add_argument("--hold", type=int, default=21, help="hold length for --explain")
    p.add_argument("--selftest", action="store_true", help="look-ahead check only; writes nothing")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    registry = cand_api.build_registry()
    if args.candidate:
        missing = [c for c in args.candidate if c not in registry]
        if missing:
            print(f"unknown candidate(s): {missing}. available: {sorted(registry)}")
            return 2
        registry = {k: v for k, v in registry.items() if k in args.candidate}
    if "gbm" not in registry and (not args.candidate):
        print("note: lightgbm not importable, so the gbm candidate is skipped\n")

    source = Path(args.source) if args.source else config.DB_PATH
    if not source.exists():
        print(f"no database at {source}")
        return 2
    entries = select(args.symbol)

    tmp = Path(args.keep) if args.keep else Path(tempfile.gettempdir()) / "stocks_candidates.db"
    shutil.copy2(source, tmp)
    print(f"scratch copy: {tmp}  (source {source} is only read)")
    conn = db.connect(tmp)
    conn.row_factory = sqlite3.Row
    try:
        panel = build_panel(conn, entries)
        print(f"panel: {len(panel)} stocks, "
              f"{min(len(s) for s in panel.values())}-{max(len(s) for s in panel.values())} daily bars each")

        if args.selftest:
            print("\nlook-ahead self-test (same forecast with the future destroyed?)")
            bad = selftest(conn, entries, panel, registry)
            print(f"\n{'all clear' if not bad else str(bad) + ' FAILURES'}")
            return 1 if bad else 0

        made = []
        for name, maker in registry.items():
            for w in args.window:
                st = run_candidate(conn, entries, panel, maker, w, args.holdout_days,
                                   args.refit, args.all_days)
                made.append(st["model"])
                print(f"  {st['model']:18s} days {st['days']:5d}  fits {st['fits']:4d}  "
                      f"rows {st['rows']:6d}  abstained {st['abstained']:5d}")

        names = [m for m in LIVE_MODELS] + made
        show(report(conn, names, config.DAILY_HORIZONS))

        if args.explain:
            explain_one(conn, entries, panel, registry, args)
        return 0
    finally:
        conn.close()
        if not args.keep:
            tmp.unlink(missing_ok=True)


def explain_one(conn, entries, panel, registry, args) -> None:
    """Print why each candidate says what it says for one stock: the point of preferring a model you can read."""
    e = next((x for x in entries if args.explain.upper() in (x["ticker"], x["yahoo"].upper())), None)
    s = panel.get(e["yahoo"]) if e else None
    if s is None:
        print(f"\n{args.explain}: not in the panel")
        return
    i = len(s) - 1
    print(f"\n=== why: {e['yahoo']} on {s.dates[i]}, {args.hold}-day hold " + "=" * 20)
    for name, maker in registry.items():
        inst = maker()
        fit = inst.fit(s, i, args.window[-1] or i + 1)
        pred = inst.predict(fit, s, i, (args.hold,)).get(args.hold)
        print(f"\n{name}: ", end="")
        if pred is None:
            print("abstains")
            continue
        print(f"median {pred.median * 100:+.2f}%  band {pred.q10 * 100:+.2f}% to {pred.q90 * 100:+.2f}%")
        why = getattr(inst, "explain", None)
        if why:
            got = why(fit, s, i, args.hold)
            if isinstance(got, list):
                print("  closest past days, and what followed each:")
                for d, moved in got:
                    print(f"    {d}  {moved * 100:+6.2f}%")
            elif got:
                print(f"  {got}")


if __name__ == "__main__":
    sys.exit(main())
