"""
AutoGluon forecasters (optional extra ``autogluon``). LightGBM-based tabular models from
autogluon.timeseries, trained across every stock at once, writing to the same forecasts table as the
other models, so the evaluator, the model assignments and the paper-trade ledger treat them alike.

Walk-forward: the issue dates are split into blocks of AG_REFIT_DAYS. For each block a predictor is
fitted only on bars up to the block's first date, then it forecasts every (stock, date) in the block
from the bars up to that date. A live run is one block of the days since the last AutoGluon run.
Nothing is kept: each predictor lives in a temporary folder deleted after its block (store forecasts,
not models. The model sees daily price changes (``differences=[1]`` in AG_HYPERPARAMETERS) and AutoGluon rebuilds the price: fitted on raw prices it forecast a pull back to the context window's average, up to 8% below the close
in a rising market. Its median is the forecast; the q10 to q90 band is the per-stock band from ``bands.py`` around that
median, the same band every other model gets. AutoGluon's own quantiles are not used: after differencing they are summed step by step, which makes the band grow
in proportion to the hold instead of its square root (it held 94 to 100% of outcomes at 5 to 21 days).
"""

import logging
import math
import shutil
import tempfile
from datetime import date, datetime, timezone

import pandas as pd

from stocks.collector import config
from stocks.forecaster import bands, engine, features, models

logger = logging.getLogger(__name__)
QUANTILES = [0.1, 0.5, 0.9]
NAMES = list(config.AG_MODEL_NAMES.values())


def available() -> bool:
    """True when the autogluon extra is installed."""
    try:
        import autogluon.timeseries  # noqa: F401
    except ImportError:
        return False
    return True


def business_days(bars: pd.DataFrame) -> pd.DataFrame:
    """One stock's closes on a Monday-to-Friday calendar (AutoGluon needs a regular frequency).
    A holiday repeats the previous close, which reads as a day with no move. When ``bars`` carries the hourly
    features the series starts at the first day that has them, so the model learns from the same history as
    the ridge models. Only the close goes in: DirectTabular cannot use past covariates, so hourly features
    do not reach the model."""
    if "rv" in bars.columns:
        first = bars["rv"].first_valid_index()
        if first is None:
            return pd.DataFrame({"timestamp": pd.to_datetime([]), "target": []})
        bars = bars.loc[first:]
    s = pd.DataFrame({"target": bars["close"].to_numpy()}, index=pd.to_datetime(bars["date"])).asfreq("B").ffill()
    return s.rename_axis("timestamp").reset_index()


def walk_forward(conn, entries: list[dict], dates: dict[str, list[str]], bars: dict[str, pd.DataFrame],
                 live: bool = False) -> dict:
    """Issue AutoGluon forecasts for each symbol on each of its ``dates`` (trading days present in its bars),
    refitting every AG_REFIT_DAYS dates on data up to the block's first date only. Returns counts."""
    from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
    from autogluon.timeseries import __version__ as ag_version

    by_symbol = {e["yahoo"]: e for e in entries}
    series = {s: business_days(b) for s, b in bars.items()}
    row_of = {s: dict(zip(b["date"], range(len(b)), strict=True)) for s, b in bars.items()}
    ewma = {s: features.ewma_rv(b["rv"]) for s, b in bars.items()}  # the fallback band's volatility
    # The same per-stock band the other models get (bands.py), filled from the whole watchlist so a
    # --symbol run gives the same band as a full one, exactly as engine.run does.
    bandbook = engine.band_book(conn, 1 if live else config.AG_REFIT_DAYS)
    all_dates = sorted({d for ds in dates.values() for d in ds})
    horizon = max(config.DAILY_HORIZONS)
    out = {"issued": 0, "fits": 0, "failed_fits": 0}
    for start in range(0, len(all_dates), config.AG_REFIT_DAYS):
        block = all_dates[start:start + config.AG_REFIT_DAYS]
        cutoff = pd.Timestamp(block[0])
        train = []
        for s, df in series.items():
            past = df[df["timestamp"] <= cutoff].tail(config.AG_TRAIN_DAYS)
            if len(past) >= 3 * horizon:  # AutoGluon holds back the last `horizon` days to validate
                train.append(past.assign(item_id=s))
        if not train:
            continue
        # One item per (stock, issue date): that stock's recent history up to the date, so a single predict
        # call covers the whole block.
        ctx = []
        for s, ds in dates.items():
            for d in ds:
                if block[0] <= d <= block[-1] and d in row_of[s]:
                    past = series[s][series[s]["timestamp"] <= pd.Timestamp(d)].tail(config.AG_CONTEXT_DAYS)
                    ctx.append(past.assign(item_id=f"{s}|{d}"))
        if not ctx:
            continue
        path = tempfile.mkdtemp(prefix="stocks-ag-")
        try:
            predictor = TimeSeriesPredictor(prediction_length=horizon, freq="B", target="target",
                                            quantile_levels=QUANTILES, path=path, verbosity=0)
            predictor.fit(TimeSeriesDataFrame.from_data_frame(pd.concat(train, ignore_index=True)),
                          hyperparameters=config.AG_HYPERPARAMETERS, time_limit=config.AG_TIME_LIMIT_S)
            out["fits"] += 1
            context = TimeSeriesDataFrame.from_data_frame(pd.concat(ctx, ignore_index=True))
            for fitted in predictor.model_names():
                name = config.AG_MODEL_NAMES.get(fitted)
                if not name:
                    continue
                version = f"ag{ag_version}-{fitted}-diff-{bands.VERSION}-fit{block[0]}"
                pred = predictor.predict(context, model=fitted)
                for item, frame in pred.groupby(level="item_id"):
                    s, d = str(item).split("|")
                    i, entry = row_of[s][d], by_symbol[s]
                    closes = bars[s]["close"].to_numpy()[: i + 1]
                    last_close = float(closes[-1])
                    source = "live" if live and i == len(bars[s]) - 1 else "backfill"
                    trained = engine.close_ts(block[0], entry)  # the fit saw bars up to the block's first date
                    for h in config.forecast_steps():
                        median = float(frame["0.5"].iloc[h - 1])
                        if not math.isfinite(median):
                            continue
                        ret = median / last_close - 1
                        sig = models.sigma(closes, h, float(ewma[s][i]))
                        lo, hi, half = engine.band_of(bandbook, s, h, i, ret, sig)
                        out["issued"] += engine.write_forecast(
                            conn, entry, bars[s], i, h, name, version, trained, source, median,
                            last_close * (1 + lo), last_close * (1 + hi),
                            engine.phi(ret * bands.Z80 / half) if half > 0 else 0.5)
            conn.commit()
        except Exception as exc:  # noqa: BLE001 - one failed fit skips its block, not the whole run
            out["failed_fits"] += 1
            logger.warning("AutoGluon block from %s failed: %s: %s", block[0], type(exc).__name__, exc)
        finally:
            shutil.rmtree(path, ignore_errors=True)
    return out


def run(conn, entries: list[dict], issue_days: int, live: bool = False, rebuild: bool = False,
        today: date | None = None) -> dict:
    """The AutoGluon counterpart of engine.run: pick each symbol's issue dates, issue walk-forward, score.

    Backtest: the last ``issue_days`` trading days. Live: every close since the last AutoGluon forecast
    (at most CATCHUP_MAX_DAYS), skipping a symbol whose newest bar is older than STALE_BAR_DAYS."""
    out = {"issued": 0, "scored": 0, "cleared": 0, "fits": 0, "failed_fits": 0, "short_history": [],
           "stale": []}
    today = today or datetime.now(timezone.utc).date()
    if rebuild:
        with conn:
            out["cleared"] = engine.rebuild_clear(conn, [e["yahoo"] for e in entries], NAMES)
    bars, dates = {}, {}
    for e in entries:
        b = engine.load_bars(conn, e)  # closes with each day's hourly features
        if len(b) < models.WARMUP + 1:
            out["short_history"].append(e["yahoo"])
            continue
        bars[e["yahoo"]] = b
        if live and (today - date.fromisoformat(b["date"].iloc[-1])).days > config.STALE_BAR_DAYS:
            out["stale"].append(f"{e['yahoo']} (newest bar {b['date'].iloc[-1]})")
            continue
        first = engine.catch_up_from(conn, e, b, NAMES) if live else max(models.WARMUP, len(b) - issue_days)
        tail = b.iloc[first:]  # only days with hourly features, like every other model
        dates[e["yahoo"]] = tail.loc[tail["rv"].notna(), "date"].tolist()
    if dates:
        result = walk_forward(conn, entries, dates, bars, live)
        for key in ("issued", "fits", "failed_fits"):
            out[key] += result[key]
    with conn:
        for e in entries:
            if e["yahoo"] in bars:
                out["scored"] += engine.evaluate(conn, e, bars[e["yahoo"]])
    return out
