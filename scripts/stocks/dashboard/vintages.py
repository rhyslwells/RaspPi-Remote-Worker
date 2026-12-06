"""
Forecast vintages: the scoring maths behind the Vintages page. Pure functions on DataFrames (no database, no Dash).

A vintage is one issued forecast path: the median and q10 to q90 band for each of the next trading days, as one
model made it on one issue day (table ``forecast_paths``). Paths are scored against the actual closes at read
time. Errors are shares of the actual price, so a stock quoted in pence, dollars or euros reads the same.

Fairness rules: vintages are compared only on target dates that every compared
vintage predicted and that now have an actual close; the naive baseline (no change from that vintage's own issue
day close) is scored on the very same points; a number resting on fewer than ``config.VINTAGE_MIN_POINTS`` points
gets no verdict.
"""

import pandas as pd

from stocks.collector import config

TIE_SHARE = 0.05  # two vintages whose average errors are within this share of each other are called a tie

PATH_COLUMNS = ["issued_at", "step", "target_date", "model_version", "trained_at", "source", "last_close",
                "pred_close", "q10", "q90"]


def score(paths: pd.DataFrame, actuals: dict) -> pd.DataFrame:
    """The path rows with the real close of each target date (NaN while the day has no bar) and, for the rows
    that have one: ``err`` (forecast over actual, minus 1), ``abs_err``, ``in_band`` (actual within q10 to q90)
    and ``naive_abs_err`` (the error of "no change from the issue day close")."""
    out = paths.copy()
    out["actual"] = out["target_date"].map(actuals).astype(float)
    known = out["actual"].notna()
    out["scored"] = known
    actual = out["actual"].where(known)
    out["err"] = out["pred_close"] / actual - 1
    out["abs_err"] = out["err"].abs()
    out["in_band"] = ((out["q10"] <= actual) & (actual <= out["q90"])).where(known)
    out["naive_abs_err"] = (out["last_close"] / actual - 1).abs()
    return out


def shared_dates(scored: pd.DataFrame) -> list:
    """Target dates that every vintage in ``scored`` predicted and that have an actual close, oldest first. With
    one vintage that is simply its scored dates."""
    by_vintage = [set(g.loc[g["scored"], "target_date"]) for _, g in scored.groupby("issued_at")]
    if not by_vintage:
        return []
    return sorted(set.intersection(*by_vintage))


def summary(scored: pd.DataFrame, dates: list) -> list:
    """One row per vintage (oldest first) over the target ``dates``: points scored, mean absolute error, bias
    (positive: it forecast too high), the share of actuals inside the band (aim 80%), the mean band width, the
    naive error on the same points and skill against it (share of naive's error removed; positive beats naive).
    ``few`` marks a row on fewer than VINTAGE_MIN_POINTS points."""
    rows = []
    for issued, whole in scored.groupby("issued_at"):
        g = whole[whole["target_date"].isin(dates) & whole["scored"]]
        n = len(g)
        mae = float(g["abs_err"].mean()) if n else None
        naive = float(g["naive_abs_err"].mean()) if n else None
        first = whole.iloc[0]
        rows.append({
            "issued_at": issued, "trained_at": first["trained_at"], "model_version": first["model_version"],
            "source": first["source"], "n": n, "mae": mae,
            "bias": float(g["err"].mean()) if n else None,
            "coverage": float(g["in_band"].astype(float).mean()) if n else None,
            "width": float(((g["q90"] - g["q10"]) / g["actual"]).mean()) if n else None,
            "naive_mae": naive,
            "skill": (1 - mae / naive) if n and naive else None,
            "few": n < config.VINTAGE_MIN_POINTS,
        })
    return sorted(rows, key=lambda r: r["issued_at"])


def lead_errors(scored: pd.DataFrame) -> pd.DataFrame:
    """Mean absolute error by steps ahead for each vintage, over all of its own scored points: rows are steps,
    columns are issue days. Steps with no scored point are NaN."""
    s = scored[scored["scored"]]
    return s.pivot_table(index="step", columns="issued_at", values="abs_err", aggfunc="mean").sort_index()


def verdict(rows: list) -> str:
    """One sentence on which of two vintages was closer, or why nothing is said. Only two vintages are judged;
    more than two (the overlay) get the table without a winner."""
    if len(rows) != 2:
        return "Pick two vintages to see which was closer."
    old, new = rows
    n = min(old["n"], new["n"])
    if n == 0:
        return ("No date is covered by both vintages and already has a closing price, so nothing can be scored yet. "
                "A new vintage can only be judged on days after its issue date that have since closed.")
    if n < config.VINTAGE_MIN_POINTS:
        return (f"Only {n} shared day{'s' if n != 1 else ''} to score (at least {config.VINTAGE_MIN_POINTS} wanted): "
                "too few to say which was closer.")
    a, b = old["mae"], new["mae"]
    closer, other, name = (new, old, "the newer") if b < a else (old, new, "the older")
    gap = 1 - closer["mae"] / other["mae"] if other["mae"] else 0.0
    if gap < TIE_SHARE:
        return (f"On {n} shared days the two vintages are too close to call: average error {a:.2%} (older) and "
                f"{b:.2%} (newer), under {TIE_SHARE:.0%} apart.")
    beat = "and beat" if closer["skill"] is not None and closer["skill"] > 0 else "but did not beat"
    return (f"On {n} shared days {name} vintage ({closer['issued_at'][:10]}) was closer, with {gap:.0%} less average "
            f"error, {beat} the no-change forecast. The newer vintage has seen more data, so it is expected to look "
            "better on near days: check the error by lead time before crediting the retrain.")


def band_path(paths: pd.DataFrame) -> pd.DataFrame:
    """One vintage's path with its starting point: the issue day and close as step 0, so a line drawn from it
    starts where the model stood. Needs ``issued_at`` and ``last_close`` on every row."""
    first = paths.iloc[0]
    start = {"issued_at": first["issued_at"], "step": 0, "target_date": first["issued_at"][:10],
             "last_close": first["last_close"], "pred_close": first["last_close"], "q10": first["last_close"],
             "q90": first["last_close"]}
    return pd.concat([pd.DataFrame([start]), paths.sort_values("step")], ignore_index=True)
