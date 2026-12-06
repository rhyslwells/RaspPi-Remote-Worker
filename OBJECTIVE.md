# Objective

What this repository is for, in one page. Written 2026-12-06 from the user's own words (2026-12-05) and the measured state in `debug/stocks/`. Behaviour is documented in [README](README.md) and `docs/`; this file says what the work is **for**, so a new chat (or a brainstorm step) can start from the goal instead of the code.

## 1. The runner: small, reliable, unattended

A Raspberry Pi runs Python task scripts when you press Run on a phone. Success is a runner that stays small and keeps working without attention. New work is almost always "add or fix a task script", not "change the web engine". Rules: [.claude/CLAUDE.md](.claude/CLAUDE.md), [SCRIPT_CONTRACT](.claude/SCRIPT_CONTRACT.md), [DEPLOYMENT](.claude/DEPLOYMENT.md).

## 2. Stocks: following the suggestions should make the most profit

This is the open objective and the reason the stocks subsystem exists.

**Purpose (user, 2026-12-05).** If I followed the suggestions I should make the most profit. Each suggestion has to be confident in its capability, as well as balancing the profit.

**Main objective (user, 2026-12-05).** Create models that provide champions for stocks. A champion makes the most money, and it is the most accurate as a forecast than all other models and the baselines.

What that means in the code:

- A champion is picked **per stock and hold length** (1, 2, 5, 10 and 21 trading days). Forecasts are daily; hourly bars are model inputs.
- It must make the most money after costs **and** be the most accurate forecast, ahead of every other model and the baselines (`naive`, `seasonal_naive`, always-long, plus a 60-day drift forecast as a stricter yardstick).
- Suggestions come only from champions. **No champion means no trade, and that is a valid answer.**
- **Default stance is cash (decided).** The user cannot assume they already own the stock, so a hold means no position and makes exactly £0. Suggestions are judged against cash; always-long stays as the capability yardstick so a rising market is not mistaken for skill.
- **Sells stay (decided).** A sell is scored as a short, "as if there were stock backing it". The sell side has to earn its profit too.
- Profits are shown in GBP, and only real data is used.

### Where it stands (2026-12-06): not met yet

Walk-forward replay, 10 stocks, 19,482 suggestions of £10 each, net of costs:

- 93% of suggestions were holds. Followed suggestions trail buy-and-hold at 5, 10 and 21 days (21 days: +0.22% against +0.98% per suggestion).
- Buys made £147 in a rising market; the 167 sells lost £46 (34% won).
- Only `ag_direct` sits above naive on forecast error, by +0.0% (1 day) to +1.1% (21 days). 7 of 50 stock/hold pairs hold a champion locally, mostly by chance.
- Nothing stocks-related is installed or running on the Pi yet, so the live ledger (the only true out-of-sample record) has not started.

### How progress is judged

1. **Headline measure:** followed-suggestions profit against buy-and-hold and against cash, per hold length, walk-forward, with an overlap-aware confidence interval.
2. **Proof order:** champions that survive the 400-day backtest, then the live ledger. A change that only improves the in-sample picture does not count.
3. **Honesty over hit-rate:** a suggestion shows how much evidence stands behind it (capability) separately from how large the expected move is against costs (the call).

### Not decided (ask before building on these)

- If the most profitable and the most accurate model differ, which wins, or is there no champion?
- "Most money": per trade or total, and on which sample?
- Keep the significance requirement (Diebold-Mariano p at most 0.10), and any multiple-testing correction across 50 pairs?
- "Most accurate": return error (today), pinball loss, or ranking quality?
- Cost: the flat 10 bps against what Trading 212 charges (about 30 bps for a GBP-funded US share). It decides the 1 to 2 day holds only.

Full list, the evidence behind it and Claude's undecided proposal: [debug/stocks/champion-objective.md](debug/stocks/champion-objective.md).

### Out of scope

- No Chronos-2 or other deep time-series models in this repo.
- No 15 to 20 year daily backfill ("we don't need that much data"); use the stored history.
- No new dependencies and no commands against the Pi unless asked.

## Where to read next

| For | Read |
|---|---|
| The full stocks hand-off (definition, evidence, commands, rules) | [debug/stocks/champion-objective.md](debug/stocks/champion-objective.md) |
| Measured ideas, the cost question, the suggested order | [debug/stocks/champion-brainstorm-2026-12-05.md](debug/stocks/champion-brainstorm-2026-12-05.md) |
| What is left to do | [docs/ideas.md](docs/ideas.md) ("Stocks: champions" and "Stocks: cleanup decisions") |
| How the stocks pipeline works | [docs/stocks.md](docs/stocks.md), [docs/models.md](docs/models.md) |
