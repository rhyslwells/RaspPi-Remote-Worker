# Objective

What this repository is for, and how to tell whether the work is getting there. Written 2026-12-06 from the user's own words (2026-12-05) and the measured state. Behaviour is documented in [README](README.md) and `docs/`; this file is where a new chat, or a brainstorm step, starts. From here, pick work from [docs/ideas.md](docs/ideas.md).

**How to read the labels.** *(decided)* is the user's. *(placeholder)* is Claude's working default from 2026-12-06 and is **not** the user's decision: work on it, say in your reply that you did, and replace it here when the user answers. The ask-first list in [.claude/CLAUDE.md](.claude/CLAUDE.md) (schema, systemd, dependencies, anything on the Pi) overrides every default on this page.

## 1. The runner: small, reliable, unattended

A Raspberry Pi runs Python task scripts when you press Run on a phone. Success is a runner that stays small and keeps working without attention; new work is almost always "add or fix a task script", not "change the web engine". The rules are in [.claude/CLAUDE.md](.claude/CLAUDE.md).

## 2. Stocks: following the suggestions should make the most profit

This is the open objective and the reason the stocks subsystem exists. Status: **not met yet** (see [Status](#status-2026-12-06)).

### Goal (user, 2026-12-05)

**Purpose.** If I followed the suggestions I should make the most profit. Each suggestion has to be confident in its capability, as well as balancing the profit.

**Main objective.** Create models that provide champions for stocks. A champion makes the most money, and it is the most accurate as a forecast than all other models and the baselines.

### What that means in the code (decided)

- A champion is picked **per stock and hold length** (1, 2, 5, 10 and 21 trading days). Forecasts are daily; hourly bars are model inputs.
- It must make the most money after costs **and** be the most accurate forecast, ahead of every other model and the baselines (`naive`, `seasonal_naive`, always-long, plus a 60-day drift forecast as a stricter yardstick).
- Suggestions come only from champions. **No champion means no trade, and that is a valid answer.**
- **Default stance is cash.** The user cannot assume they already own the stock, so a hold means no position and makes exactly £0. Suggestions are judged against cash; always-long stays as the capability yardstick so a rising market is not mistaken for skill.
- **Sells stay.** A sell is scored as a short, "as if there were stock backing it". The sell side has to earn its profit too.
- Profits are shown in GBP, and only real data is used.

### Profit first, price accuracy second *(user, 2026-12-13)*

**The user's words:** judged from the ledger, "you essentially want to make the most money as possible, not
necessarily what's the best forecast for what the price would be". And, in the same message: "I just feel
like having a better price forecast would be really handy."

So both are wanted, and the order between them is now settled: **the measure that decides whether work
counts is money in the ledger.** A better price forecast is a means to that and a thing worth having in
its own right, not the target to maximise. Two consequences for how work is chosen:

- A change that improves forecast error but earns nothing is not progress. A change that earns without
  improving forecast error is.
- What a suggestion needs is a **direction and a confidence**, not a price. A model can be poor at
  predicting where a stock closes in 21 days and still be worth having if it knows which days are worth
  betting on. Nothing in the system does that yet: `p_up` is read off the shared band, so the confidence
  shown beside a suggestion has no model behind it.

**Still to answer, because it changes the champion rule** (ask-first, see [.claude/CLAUDE.md](.claude/CLAUDE.md)):
the rule today requires a champion to be the most profitable **and** the most accurate, and the open
question below ("if the most profitable and the most accurate model differ, which wins?") still carries
the working default "neither: no champion". This note leans towards profit winning, but it does not
change the rule. Say so explicitly before the rule moves.

### How progress is judged

1. **Headline measure:** followed-suggestions profit against cash and against what a random timer in the market as often would earn, per hold length, walk-forward, with an overlap-aware confidence interval. Built in 0.36.0 and refined in 0.36.1: `python scripts/stocks/forecast.py headline` and the top of the dashboard's Ledger page ([docs/stocks.md](docs/stocks.md#the-headline-what-following-the-suggestions-earned)). Every other change is judged by it. Buy-and-hold is shown but not judged (see below).
2. **Proof order:** champions that survive the 400-day backtest, then the live ledger. A change that only improves the in-sample picture does not count. A change to the champion rule also has to survive the placebo run (`tools/stocks_placebo.py`): it must not crown more lucky champions.
3. **Honesty over hit-rate:** a suggestion shows how much evidence stands behind it (capability) separately from how large the expected move is against costs (the call).

### Done when *(the bar against buy-and-hold is decided; the rest is a placeholder)*

**Decided (user, 2026-12-06):** the rule has to beat a **random timer in the market as often as it is, in the same buy and sell mix** (the same-exposure yardstick), not owning the stock all the time. The default stance is cash, so a rule that is in the market on a minority of days cannot beat buy-and-hold in a rising market whatever its timing; buy-and-hold stays shown beside it as the opportunity cost of sitting in cash.

For a hold length, on the live ledger (on the 400-day walk-forward until the ledger has enough trades):

- followed-suggestions net profit is above cash, and above the same-exposure random timer with the lower end of an overlap-aware 80% interval on the edge above zero (the headline's verdict checks this and the next two);
- at least 30 non-overlapping trades back it across the stocks, and the sells earn on their own, not carried by the buys;
- the placebo run at the same champion bar crowns at most about one lucky pair in 50.

One hold length passing is a first win; the objective is met when the hold lengths the suggestions are offered for pass. If none ever does, the honest result is all cash, and the work is to show that, not to force a champion.

### Open questions, with working defaults *(placeholder)*

| Question | Working default | Why |
|---|---|---|
| If the most profitable and the most accurate model differ, which wins? | Neither: no champion | "Most money **and** most accurate" needs both, and cash is a cheap place to wait |
| "Most money": per trade or total, and on which sample? | Total net GBP profit over the same walk-forward window for every model, with trade count and per-trade average shown beside it | It is the purpose in the user's words; one shared window makes total and per-trade differ only by trade count |
| Keep the significance requirement (Diebold-Mariano p at most 0.10)? A multiple-testing correction across 50 pairs? | Keep p at most 0.10 for now, and set the real bar with the placebo run instead of a formula correction | At p at most 0.10, luck alone crowns about 4 of the 50 pairs, so about 4 of today's 7 champions are expected to be luck |
| "Most accurate": return error, pinball loss, or ranking quality? | Return error, as today; show pinball loss beside it, not as a gate | Keeps the rule unchanged while the evidence question is open |
| Cost: flat 10 bps against what Trading 212 charges | Keep 10 bps; show 0, 10 and 30 bps for 1 to 2 day holds. Change it only after one real round trip is checked in the Trading 212 history | The 30 bps (GBP-funded US share) is from search summaries, unchecked, and it decides the 1 to 2 day holds only |

### Current focus *(placeholder)*

1. ~~Build the headline measure~~ Done in 0.36.0, and its bar against buy-and-hold decided in 0.36.1.
2. **Set the significance bar with the placebo run** (`tools/stocks_placebo.py --skill-p ... --min-trades ...`, built in 0.36.0). It answers the third question above with a number: the loosest bar where the placebo rounds crown about one pair or none, and how many real champions survive it. A first full sweep (8 bars, 12 rounds) was stopped for time after 3 rounds, so there is no result yet. A quick one: `python tools/stocks_placebo.py --rounds 4 --skill-p 0.10 0.01 0.002 --min-trades 30`.
3. **Then the first real attempt to move the headline** from "Stocks: champions" in [docs/ideas.md](docs/ideas.md). The headline says where: the 10 and 21 day edges are positive but unproven, the sells lose, and the rule is in the market on a minority of days. Judge champions on timing alpha with buys and sells separately, or prove a model across stocks before assigning it per stock.

Take them in this order unless the user says otherwise.

### How to work on this

1. Read this file and the "Stocks: champions" and "Stocks: cleanup decisions" sections of [docs/ideas.md](docs/ideas.md). Ideas there are a menu, not plans.
2. Take the current focus. If it is still vague, `/brainstorming`; then `/scope` (the gate), `/implement`, `/test`, `/review` ([WORKFLOW.md](.claude/WORKFLOW.md#skills-in-the-workflow)).
3. Before calling a champion-rule change better, replay and then run the placebo: `python scripts/stocks/forecast.py replay`, `python tools/stocks_placebo.py` ([docs/stocks.md](docs/stocks.md#commands)). Both work on a scratch copy; neither touches the Pi.
4. Keep this file true: update [Status](#status-2026-12-06) when a number changes, replace a placeholder when the user answers, and delete an idea from ideas.md when it is built ([CHANGELOG.md](CHANGELOG.md) keeps the history).

### Status (2026-12-06)

Walk-forward replay, 10 stocks, 19,482 suggestions of £10 each, net of costs:

- 93% of suggestions were holds. Followed suggestions trail always-long at 5, 10 and 21 days (21 days: +0.22% against +0.98% per suggestion).
- **Headline** (`forecast.py headline`, 0.36.1), edge of followed over a random timer in the market as often (% of the stake per suggestion, 80% interval): 1 day +0.00 (-0.00 to +0.01), 2 days +0.00 (-0.00 to +0.01), 5 days -0.05 (-0.08 to -0.02), 10 days +0.05 (-0.03 to +0.12), 21 days +0.11 (-0.13 to +0.34). The rule is in the market on 2%, 1%, 4%, 12% and 17% of suggestions. **None of the five meets the four tests.** The 10 and 21 day edges are positive but not clear of zero; the 5-day hold is clearly worse than chance (its 4% of buys and sells land on the wrong days); the 1 and 2 day holds are in the market too rarely to judge. Against owning the stocks (shown, not judged) it trails at every hold length, 21 days: +0.22 against +1.08, because it sits in cash while a rising market earns +0.75 a suggestion on those days. Independent trades: 68, 31, 40, 52 and 37. The sells lose at 2, 10 and 21 days (-1.0% each over 11, -1.1% over 55, -4.9% over 84; overlapping calls on a few stocks, so a pattern to look at, not a proof); dropping them lifts 21 days from +0.22 to +0.33.
- Buys made £147 in a rising market; the 167 sells lost £46 (34% won).
- Only `ag_direct` sits above naive on forecast error, by +0.0% (1 day) to +1.1% (21 days).
- 7 of 50 stock/hold pairs hold a champion locally. **Placebo run** (12 rounds): models with no skill put through the same replay crown 4.4 of the 50 pairs on average (1 to 10), so the 7 cannot be told from luck. Following placebo suggestions earns about what cash does (21 days: +0.05% against the real +0.22%, placebo range -0.10 to +0.36).
- The real models held the title on more days than any placebo round (8.5% of suggestion-days against 1.9 to 7.3%), the one sign of something. Real sells lose at long holds (21 days: -4.9% each over 84, placebo +0.5%).
- Nothing stocks-related is installed or running on the Pi yet, so the live ledger (the only true out-of-sample record) has not started.

To refresh these numbers: `forecast.py replay`, then `tools/stocks_placebo.py`.

### Status addendum (2026-12-13): nine models, none beats naive

Three new per-stock candidates were built and measured against the live set on identical days, through
the real scoring code (`tools/stocks_candidates.py`, see [tools/candidates/README.md](tools/candidates/README.md)):
an analogue (k-nearest-neighbour) forecaster, a local-linear-trend state-space model and per-stock
gradient-boosted trees. All passed a look-ahead self-test first.

- **None is more accurate than `naive` at any hold.** Error skill, best window: analogue -2.3% (1 day) to
  -6.4% (21 days); gbm -1.5% to -6.8%; lltrend -0.1% to -2.5%. The best single number across all nine
  models is `ag_direct` at +0.13% (10 days), which is noise. `ag_direct` remains the best model.
- **Training window: more data wins, at every hold, for all three candidates.** One year against the full
  ~1,500 daily bars: gbm at 21 days -33.9% against -6.8%, analogue -11.4% against -6.4%, lltrend -9.6%
  against -2.5%. A one-year window is not enough to forecast 21 days.
- **A model's own band is worse than the shared one once made honest.** Rescaled to true 80% coverage at
  21 days: shared band 19.9%, analogue 22.3%, gbm 23.8%, lltrend 19.9%. The analogue band looked 21%
  tighter and was simply overconfident (63.7% coverage against 80%). The route to tighter ranges is the
  shared band, not a model-native one.
- **Flexibility on per-stock data is the problem, not the solution.** The most flexible per-stock model
  (gbm) is the worst, and the two best models of the nine (`ag_direct`, `ridge_pooled`) are the two that
  see more than one stock.
- `ag_direct` at 21 days earns £0.10 a suggestion and always-long earns £0.10 over the same days: its
  profit is from being long, not from timing.

The candidates were not graduated: none earned it. They stay in `tools/candidates/` as worked examples,
and the harness is the lasting part -- the next model is a file and a registry line.

### Out of scope

- No Chronos-2 or other deep time-series models in this repo.
- No 15 to 20 year daily backfill ("we don't need that much data"); use the stored history.
- No new dependencies and no commands against the Pi unless asked.

## Where to read next

| For | Read |
|---|---|
| What is left to do | [docs/ideas.md](docs/ideas.md) ("Stocks: champions" and "Stocks: cleanup decisions") |
| How the stocks pipeline works, and its commands | [docs/stocks.md](docs/stocks.md), [docs/models.md](docs/models.md) |
| How the champion rule is judged for luck | [docs/stocks.md](docs/stocks.md#is-a-champion-luck-the-placebo-run) |
