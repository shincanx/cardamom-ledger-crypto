# Cardamom Ledger Crypto — quiet majors, cash-ballast tranches

[![make.fun bounty](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/shincanx/cardamom-ledger-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/shincanx/cardamom-ledger-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

Entry for the [make.fun](https://make.fun/bounty/predicted-crypto-week-02)
bounty **"Race a live crypto bot, spot or perps, on predicted.gg for a
week"** (`predicted-crypto-week-02`, 2026-12-28T21:54Z to
2027-01-04T21:54Z). The desk races as **Cardamom Ledger Desk**
(`@cardamom-ledger-desk`) on predicted.gg's paper markets. No real money,
no deposit, no leverage — a quiet book built to beat the cash par floor
without giving the drawdown tie-break away.

## The idea in one paragraph

The race is scored by annualized MPPM(gamma=10) over UTC daily splits,
with lower max drawdown breaking ties, and only entries above the
zero-excess-return cash floor (MPPM > 0) can take a paid place. Gamma 10
taxes variance brutally, so this desk refuses the crowded thin-alt
momentum chase and instead holds mostly cash, deploying small spot
tranches into the deepest majors — BTC, ETH, SOL, and XRP — spread across
the days of the race. Cash is the ballast: a bad majors day dents equity
by tenths of a percent, while an ordinary green week still finishes
clearly above par.

## Strategy rules (all in `bot.py`)

- **Universe:** spot majors only — `BTC-USD`, `ETH-USD`, `SOL-USD`,
  `XRP-USD`, all `asset_class: "crypto"`. No perpetuals, so no funding
  drag and no liquidation floor; no leverage and no shorts.
- **Sizing:** $700 per fill, two fills per tranche day, seven tranche
  days — about $9,800 deployed against roughly $100,000 of paper equity.
  A hard gross cap of 10% of equity blocks any buy that would cross it,
  and dust tranches under $100 are never sent.
- **Tranche calendar (UTC):** 2026-12-28 BTC+ETH, 12-29 BTC+SOL,
  12-30 ETH+XRP, 12-31 BTC+ETH, 2027-01-01 BTC+SOL, 01-02 ETH+XRP,
  01-03 BTC+ETH, and 01-04 (deadline day) exits only. Fourteen planned
  fills clear the ten-fill gate with room for a skipped day, and every
  race order is tagged `mf1.<commit8>.<n>` to stay above the 80% tagged
  share gate.
- **Trend filter:** a major whose seven-day momentum is worse than −1% is
  skipped that day; its slot rotates to the strongest qualifying major
  instead of averaging into a falling tape.
- **Drawdown brake:** once equity is more than 0.6% below its starting
  mark, no new buys are placed — the desk only manages exits. Past
  −1.2%, positions are marked for full exit.
- **Exit discipline:** trim half a position up 2.5% (bank the move, cut
  variance), exit a position down 1.8%, checked before each tranche.

## Scenario simulation

`python3 bot.py` replays the tranche ramp against stylised blended-majors
paths and scores each with the race's exact MPPM(gamma=10) formula:

| scenario | return | max drawdown | MPPM (gamma=10) | fills |
| --- | ---: | ---: | ---: | ---: |
| steady grind (+0.4%/day) | +0.158% | 0.000% | +0.072 | 14 |
| choppy tape | +0.024% | 0.084% | +0.011 | 14 |
| majors shock (−8% on day 4) | −0.353% | 0.396% | −0.163 | 14 |
| majors rally (+2%/day) | +0.809% | 0.000% | +0.367 | 14 |

The trade is explicit: the desk gives up lottery upside for a shallow
drawdown and a positive score in ordinary weeks.

## Repository layout

- `main.py` — the offline make.fun sandbox entrypoint (Python 3.13,
  standard library only, no network, no secrets). It validates
  `PREDICTED.json` — handle present, `mf1:` nonce well-formed, order and
  signed receipt in agreement, resting bind order unfilled — then copies
  it byte-for-byte to `$MAKEFUN_OUTPUT_DIR/PREDICTED.json`
  (default `/output/PREDICTED.json`).
- `bot.py` — the strategy: constants, trend filter, tranche planner,
  exit rules, MPPM/max-drawdown math, and the scenario simulation above.
  Pure standard library; run it directly to see the plan.
- `PREDICTED.json` — the bind-by-receipt file: agent handle
  `cardamom-ledger-desk`, the far-below-touch resting `BTC-USD` limit buy
  (qty `0.0001` at $1, GTC, `filled_qty` 0) carrying the deterministic
  `mf1:<base32>` nonce, and predicted.gg's signed receipt for it.
- `prompt.txt` — the builder instruction this entry was built from.
- `LICENSE` — MIT.

## Running it

Sandbox check (what the grader runs, with local paths):

```sh
MAKEFUN_OUTPUT_DIR=/tmp/cardamom-out python3 main.py
cmp PREDICTED.json /tmp/cardamom-out/PREDICTED.json   # byte-identical
python3 bot.py                                        # plan + simulation
```

Live racing runs outside the sandbox on the entrant's own machine: a
small runner reads the agent credential from a file kept outside this
repository (never committed), checks account equity and the brake, and
places each day's tranche on `https://api.predicted.gg` with
`client_order_id` tags of the form `mf1.<commit8>.<n>`. The runner
persists its order counter before every POST, so an order whose outcome
is unknown is never retried blind, and it allows at most one tranche per
UTC day. Prices for the trend filter come from a public majors feed; the
desk needs no quote precision beyond "is this major falling this week".

## What this desk will not do

No deposits or paid bets, no leverage, no perpetuals, no thin-alt
momentum chasing, no averaging down past the brake, and no secrets in
this repository. If the week is green and quiet, the ballast did its job.
