"""
AutoGluon forecasters (optional extra ``autogluon``). LightGBM-based tabular models from
autogluon.timeseries, trained across every stock at once, writing to the same forecasts table as the
other models, so the evaluator, the model assignments and the paper-trade ledger treat them alike.

Walk-forward: the issue dates are split into blocks of AG_REFIT_DAYS. For each block a predictor is
fitted only on bars up to the block's first date, then it forecasts every (stock, date) in the block
from the bars up to that date. A live run is one block of the days since the last AutoGluon run.
Nothing is kept: each predictor lives in a temporary folder deleted after its block (store forecasts,
not models). Unlike the other models, the q10 to q90 band is AutoGluon's own quantile forecast.
"""

import logging
import math
import shutil
import tempfile
from datetime import date, datetime, timezone

import pandas as pd

from stocks.collector import config
from stocks.forecaster import engine, models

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
    features (``rv``, ``late_mom``) they ride along as covariates and the series starts at the first day
    that has them, so the model learns from the same hourly history as the ridge models."""
    cov = [c for c in ("rv", "late_mom") if c in bars.columns]
    if cov:
        first = bars["rv"].first_valid_index()
        if first is None:
            return pd.DataFrame({"timestamp": pd.to_datetime([]), "target": [], **{c: [] for c in cov}})
        bars = bars.loc[first:]
    data = {"target": bars["close"].to_numpy(), **{c: bars[c].to_numpy() for c in cov}}
    s = pd.DataFrame(data, index=pd.to_datetime(bars["date"])).asfreq("B").ffill()
    if cov:
        s[cov] = s[cov].fillna(0.0)
    return s.rename_axis("timestamp").reset_index()


def _p_up(median: float, q10: float, q90: float, last_close: float) -> float:
    """Chance the price ends above the last close, reading the band as a normal distribution."""
    sd = (q90 - q10) / (2 * engine.Z90)
    return engine.phi((median - last_close) / sd) if sd > 0 else 0.5


def walk_forward(conn, entries: list[dict], dates: dict[str, list[str]], bars: dict[str, pd.DataFrame]) -> dict:
    """Issue AutoGluon forecasts for each symbol on each of its ``dates`` (trading days present in its bars),
    refitting every AG_REFIT_DAYS dates on data up to the block's first date only. Returns counts."""
    from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
    from autogluon.timeseries import __version__ as ag_version

    by_symbol = {e["yahoo"]: e for e in entries}
    series = {s: business_days(b) for s, b in bars.items()}
    row_of = {s: dict(zip(b["date"], range(len(b)), strict=True)) for s, b in bars.items()}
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
                version = f"ag{ag_version}-{fitted}-fit{block[0]}"
                pred = predictor.predict(context, model=fitted)
                for item, frame in pred.groupby(level="item_id"):
                    s, d = str(item).split("|")
                    i, entry = row_of[s][d], by_symbol[s]
                    last_close = float(bars[s]["close"].iloc[i])
                    for h in config.DAILY_HORIZONS:
                        q10, median, q90 = (float(frame[str(q)].iloc[h - 1]) for q in QUANTILES)
                        if not all(map(math.isfinite, (q10, median, q90))):
                            continue
                        out["issued"] += engine.insert_forecast(conn, entry, bars[s], i, h, name, version,
                                                                median, q10, q90,
                                                                _p_up(median, q10, q90, last_close))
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
        result = walk_forward(conn, entries, dates, bars)
        for key in ("issued", "fits", "failed_fits"):
            out[key] += result[key]
    with conn:
        for e in entries:
            if e["yahoo"] in bars:
                out["scored"] += engine.evaluate(conn, e, bars[e["yahoo"]])
    return out
