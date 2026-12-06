#!/usr/bin/env python3
"""
Placebo run for the stocks champion rule: how many champions does it crown, and what does following them earn,
when no model has any skill?

    python tools/stocks_placebo.py                          # 12 placebo rounds on a scratch copy of data/stocks.db
    python tools/stocks_placebo.py --rounds 10 --symbol AAPL MSFT
    python tools/stocks_placebo.py --source D:/copy/stocks.db --keep D:/scratch/placebo.db

The database in use (data/stocks.db, or STOCKS_DB, or --source) is only read: it is copied once to a scratch file
and everything else happens there. The scratch file is deleted at the end unless --keep names one.

A placebo is a real model's own forecasts moved in time: on each issue day it makes the call the model made
``shift`` days later (wrapping round the end). Size, direction mix, run-lengths and bands are exactly the
model's; only the link to what happened after the issue day is cut. One shift is used for every stock, hold and
model in a round, so models still agree with each other as they do in life and the stocks still move together:
the number of independent bets is the real one. The placebo calls go through the real code, unchanged:
``engine.insert_forecast`` and ``engine.evaluate`` write and score them (cost, stake, always-long), and
``suggest.replay`` runs the champion rule walk-forward. The report sets the real models beside the placebo
rounds. Rounds use shifts spread evenly over the middle half of the history, so they are not independent
draws: read the range as indicative, and the middle as the answer.
"""

import argparse
import sqlite3
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from stocks.collector import config, db  # noqa: E402
from stocks.collector.cli import select  # noqa: E402
from stocks.forecaster import engine, models, suggest  # noqa: E402

PREFIX = "placebo_"


def load_calls(conn, symbols: list[str], names: list[str]) -> dict:
    """{(symbol, hold, model): [(issued_at, move, q10_move, q90_move, p_up), ...]} oldest first: each model's daily
    calls as moves (shares of the issue-day close), the form a placebo can reuse on another day. A forecast
    without a band is left out (every forecaster writes one)."""
    out: dict = defaultdict(list)
    for sym in symbols:
        for r in conn.execute(
                f"SELECT horizon_bars AS h, model, issued_at, last_close AS c, pred_close, q10, q90, p_up FROM forecasts "
                f"WHERE bar_size = '1d' AND symbol = ? AND model IN ({','.join('?' * len(names))}) "
                f"AND q10 IS NOT NULL AND q90 IS NOT NULL ORDER BY issued_at", (sym, *names)):
            out[(sym, r["h"], r["model"])].append(
                (r["issued_at"], r["pred_close"] / r["c"] - 1, r["q10"] / r["c"] - 1, r["q90"] / r["c"] - 1, r["p_up"]))
    return out


def shifted(calls: list, s: int) -> list:
    """``calls`` with the moves of the call ``s`` places later (wrapping round): the call on day t becomes the one
    the model made on day t + s. The days stay the model's own."""
    n = len(calls)
    return [(calls[i][0], *calls[(i + s) % n][1:]) for i in range(n)]


def pair_shift(s: int, n: int, hold: int):
    """The shift to use for a list of ``n`` calls at a hold length: ``s`` taken round the list, or its middle when
    that would land within one hold of the start or end (the forecast would still be looking at the same
    outcome). None when the list is too short for any shift to be clear of the hold."""
    s %= n
    if min(s, n - s) > hold:
        return s
    return n // 2 if n // 2 > hold else None


def round_shifts(rounds: int, span: int) -> list[int]:
    """``rounds`` shifts spread evenly over the middle half of a history of ``span`` calls: the midpoints of
    ``rounds`` equal slices, so no round sits at the extremes and none repeats while rounds <= span / 2."""
    lo, hi = span // 4, span - span // 4
    return [lo + int((hi - lo) * (k + 0.5) / rounds) for k in range(rounds)]


def write_placebos(conn, entries: dict, bars: dict, calls: dict, shift: int) -> int:
    """Write every model's placebo (``placebo_<model>``) for this shift, through ``engine.insert_forecast``, so the
    rows are exactly what a model writes, then score them. Returns rows written."""
    index = {sym: {d: i for i, d in enumerate(b["date"])} for sym, b in bars.items()}
    n = 0
    for (sym, h, model), rows in calls.items():
        s = pair_shift(shift, len(rows), h)
        if s is None:
            continue
        for issued_at, move, lo, hi, p_up in shifted(rows, s):
            i = index[sym].get(engine.local_date(issued_at, entries[sym]))
            if i is None:
                continue
            c = float(bars[sym]["close"].iloc[i])
            n += engine.insert_forecast(conn, entries[sym], bars[sym], i, h, PREFIX + model, f"placebo-shift-{s}",
                                        c * (1 + move), c * (1 + lo), c * (1 + hi), p_up)
    for sym in {k[0] for k in calls}:
        engine.evaluate(conn, entries[sym], bars[sym])
    return n


def measure(conn) -> dict:
    """Run the champion rule walk-forward over whatever models the database holds and read what it did:
    {"pairs", "last" (pairs holding a champion on the newest day), "ever" (pairs that had one on some day),
    "share" (share of suggestion-days that came from a champion), "holds": {hold: {"n", "followed", "long",
    "sells", "sell_pnl"}}}. The money figures are per suggestion as a share of the stake: ``followed`` is what
    following every suggestion earned (a hold earns nothing), ``long`` what always-long earned on the same days.
    Only suggestions whose call has been scored count."""
    suggest.replay(conn)
    one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    out = {
        "pairs": one("SELECT count(*) FROM (SELECT DISTINCT symbol, horizon_bars FROM suggestions)"),
        "last": one("SELECT count(*) FROM suggestions s WHERE s.reason_code IN ('champion', 'champion_abstained') AND "
                    "s.issued_at = (SELECT max(issued_at) FROM suggestions t WHERE t.symbol = s.symbol "
                    "AND t.horizon_bars = s.horizon_bars)"),
        "ever": one("SELECT count(*) FROM (SELECT DISTINCT symbol, horizon_bars FROM suggestions "
                    "WHERE reason_code = 'champion')"),
        "share": one("SELECT coalesce(avg(reason_code = 'champion'), 0) FROM suggestions"),
        "holds": {},
    }
    for r in conn.execute(
            "SELECT s.horizon_bars AS h, count(*) AS n, sum(e.pnl_gbp / e.stake_gbp) AS followed, "
            "sum(e.baseline_long_pnl_gbp / e.stake_gbp) AS long_, sum(s.action = 'sell') AS sells, "
            "coalesce(sum(CASE WHEN s.action = 'sell' THEN e.pnl_gbp / e.stake_gbp END), 0) AS sell_pnl "
            "FROM suggestions s JOIN forecast_evals e ON e.forecast_id = s.forecast_id "
            "WHERE e.status IN ('scored', 'no_trade') GROUP BY s.horizon_bars ORDER BY s.horizon_bars"):
        out["holds"][r["h"]] = {"n": r["n"], "followed": r["followed"] / r["n"], "long": r["long_"] / r["n"],
                                "sells": r["sells"], "sell_pnl": r["sell_pnl"]}
    return out


def drop_models(conn, names: list[str]) -> None:
    """Delete these models' forecasts and scores (and every suggestion, which points at them)."""
    marks = ",".join("?" * len(names))
    with conn:
        conn.execute("DELETE FROM suggestions")
        conn.execute(f"DELETE FROM forecast_evals WHERE forecast_id IN (SELECT id FROM forecasts WHERE model IN ({marks}))",
                     names)
        conn.execute(f"DELETE FROM forecasts WHERE model IN ({marks})", names)


def scratch_copy(source: Path, dest: Path, tickers: list[str] | None) -> tuple[list[dict], int]:
    """Copy ``source`` (read-only) to ``dest`` and strip what the run does not use: every suggestion, champion,
    ledger row and stored path, and the forecasts of any stock not asked for. Returns the stocks that remain
    (watchlist entries with forecasts) and how many stock and hold pairs the source database had a champion for."""
    src = db.connect_ro(source)
    out = sqlite3.connect(dest)
    try:
        src.backup(out)
        assigned = src.execute("SELECT count(*) FROM champions WHERE bar_size = '1d'").fetchone()[0]
    finally:
        out.close()
        src.close()
    conn = db.connect(dest)
    have = {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM forecasts WHERE bar_size = '1d'")}
    entries = [e for e in select(tickers) if e["yahoo"] in have]
    keep = [e["yahoo"] for e in entries]
    with conn:
        for table in ("suggestions", "champion_history", "champions", "paper_trades", "forecast_paths"):
            conn.execute(f"DELETE FROM {table}")
        marks = ",".join("?" * len(keep))
        conn.execute(f"DELETE FROM forecast_evals WHERE forecast_id IN (SELECT id FROM forecasts "
                     f"WHERE bar_size = '1d' AND symbol NOT IN ({marks}))", keep)
        conn.execute(f"DELETE FROM forecasts WHERE bar_size = '1d' AND symbol NOT IN ({marks})", keep)
    conn.close()
    return entries, assigned


def spread(values: list) -> str:
    return f"{sum(values) / len(values):.1f} ({min(values):g} to {max(values):g})" if values else "-"


def _sells(n: float, pnl: float, per: bool = False) -> str:
    """'+7.3% x 2': the average result of a sell and how many there were ('none' when there were none).
    ``pnl`` is the total over the ``n`` sells, or already the average of one when ``per`` is set."""
    if not n:
        return "none"
    return f"{100 * (pnl if per else pnl / n):+.1f}% x {n:.0f}"


def report(real: dict, assigned: int, rounds: list[dict], span: int, tested: list[str], n_stocks: int) -> str:
    """The text report: the real models beside the placebo rounds."""
    pairs, k = real["pairs"], len(rounds)
    lines = [
        f"Placebo run: {n_stocks} stocks, {pairs} stock and hold pairs, {len(tested)} models tested "
        f"({', '.join(tested)}), {k} rounds, shifted by {span // 4} to {span - span // 4} of {span} days.",
        "Each placebo is the real model's own forecasts moved in time: same size, same direction mix, no link to "
        "what followed. Same champion rule, same costs, same walk-forward replay.", "",
        f"{'':46}{'real':>8}   placebo rounds: mean (range)",
    ]
    for label, key in (("pairs holding a champion on the last day", "last"), ("pairs that had a champion on some day", "ever")):
        lines.append(f"{label:46}{real[key]:>8}   {spread([r[key] for r in rounds])}   "
                     f"rounds at least as many as real: {sum(r[key] >= real[key] for r in rounds)} of {k}")
    lines.append(f"{'suggestion-days from a champion':46}{100 * real['share']:>7.1f}%   "
                 f"{spread([round(100 * r['share'], 1) for r in rounds])} %")
    lines.append(f"{'champion pairs in the database today':46}{assigned:>8}")
    lines += ["", "Following every suggestion, % of the stake per suggestion, net of costs (a hold earns 0).",
              "A sell is scored as a short; '% x n' is the average result of a sell and how many there were.",
              f"{'hold':>8}{'followed':>10}{'always-long':>13}{'sells':>14}   {'placebo followed: mean (range)':<34}placebo sells"]
    for h in sorted(real["holds"]):
        r = real["holds"][h]
        p = [x["holds"][h] for x in rounds if h in x["holds"]]
        if not p:
            continue
        pf = [100 * x["followed"] for x in p]
        n_sell, pnl_sell = sum(x["sells"] for x in p), sum(x["sell_pnl"] for x in p)
        lines.append(f"{str(h) + ' day' + ('s' if h != 1 else ''):>8}{100 * r['followed']:>+10.2f}{100 * r['long']:>+13.2f}"
                     f"{_sells(r['sells'], r['sell_pnl']):>14}   "
                     f"{f'{sum(pf) / len(pf):+.2f} ({min(pf):+.2f} to {max(pf):+.2f})':<34}"
                     f"{_sells(n_sell / len(p), pnl_sell / n_sell if n_sell else 0, per=True)}")
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Placebo run for the stocks champion rule (the database is only read)")
    p.add_argument("--source", type=Path, default=config.DB_PATH, help="database to read (default: data/stocks.db or STOCKS_DB)")
    p.add_argument("--rounds", type=int, default=12, help="placebo rounds (default 12)")
    p.add_argument("--symbol", nargs="+", help="tickers to include; default every stock with forecasts")
    p.add_argument("--keep", type=Path, help="keep the scratch database at this path (default: a temporary file)")
    args = p.parse_args(argv)
    if not args.source.exists():
        print(f"placebo: no database at {args.source}")
        return 1
    if args.rounds < 1:
        print("placebo: --rounds must be at least 1")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        dest = args.keep or Path(tmp) / "placebo.db"
        if dest.exists() or dest.resolve() == args.source.resolve():
            print(f"placebo: {dest} exists or is the source; give --keep a new path")
            return 1
        entries, assigned = scratch_copy(args.source, dest, args.symbol)
        if not entries:
            print("placebo: no stock with forecasts")
            return 1
        conn = db.connect(dest)
        try:
            return run(conn, entries, args.rounds, assigned)
        finally:
            conn.close()


def experiment(conn, entries: list[dict], rounds: int) -> dict:
    """The real models measured, then ``rounds`` placebo rounds on the same database: {"real", "rounds" (one
    ``measure`` result per round), "span" (calls in the shortest model history), "tested", "shifts"}. The real
    models' forecasts are deleted from ``conn`` once measured. Raises ValueError when there is nothing to copy
    or a model's history is too short to shift clear of the longest hold."""
    tested = [r[0] for r in conn.execute("SELECT DISTINCT model FROM forecasts WHERE bar_size = '1d' ORDER BY model")
              if r[0] not in models.BASELINES]
    if not tested:
        raise ValueError("no real model has forecasts to copy")
    by_symbol = {e["yahoo"]: e for e in entries}
    bars = {e["yahoo"]: engine.load_closes(conn, e["yahoo"]) for e in entries}
    calls = load_calls(conn, list(by_symbol), tested)
    need = 8 * max(config.DAILY_HORIZONS)
    short = sorted({model for (_s, _h, model), rows in calls.items() if len(rows) < need})
    if short:
        raise ValueError(f"{', '.join(short)} has fewer than {need} days of forecasts for some stock, too few to "
                         f"shift clear of a {max(config.DAILY_HORIZONS)}-day hold; build its history first")
    span = min(len(v) for v in calls.values())
    shifts = round_shifts(rounds, span)
    real = measure(conn)
    print(f"placebo: real models measured ({real['pairs']} pairs); {rounds} placebo rounds", file=sys.stderr)
    drop_models(conn, tested)
    results = []
    for k, shift in enumerate(shifts, 1):
        write_placebos(conn, by_symbol, bars, calls, shift)
        results.append(measure(conn))
        print(f"placebo: round {k} of {rounds} (shift {shift}): {results[-1]['last']} champion pairs on the last day",
              file=sys.stderr)
        drop_models(conn, [PREFIX + m for m in tested])
    return {"real": real, "rounds": results, "span": span, "tested": tested, "shifts": shifts}


def run(conn, entries: list[dict], rounds: int, assigned: int) -> int:
    """Run the experiment and print the report. 1 when it cannot run, with the reason."""
    try:
        out = experiment(conn, entries, rounds)
    except ValueError as exc:
        print(f"placebo: {exc}")
        return 1
    print(report(out["real"], assigned, out["rounds"], out["span"], out["tested"], len(entries)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
