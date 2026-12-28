"""Cardamom Ledger Desk — quiet majors, cash-ballast tranches.

A one-week paper-trading race on predicted.gg, scored by annualized
MPPM(gamma=10) over UTC daily splits with max drawdown as the tie-break.
That scoring shape drives every choice in this file:

* Gamma 10 punishes variance hard, so the book is mostly cash. Gross spot
  exposure is capped at ten percent of equity and the tranche plan below
  ramps toward that cap over the week. A ten percent crash in the
  majors then costs at most about one percent of equity — painful,
  not fatal, and small enough to keep the drawdown tie-break respectable.
* Only the deepest spot majors are traded (BTC, ETH, SOL, and XRP as a
  fourth rotation slot). No perpetuals, so no funding drag and no
  liquidation floor; no leverage, no shorts, nothing exotic. The crowded
  momentum chase in thin alts is deliberately left to other entrants.
* Exposure is built in small daily tranches spread across UTC days, which
  both averages the entry price and produces the ten-plus window fills the
  race requires without concentrating risk in a single print.
* A simple trend filter keeps the desk from adding into a falling tape:
  a symbol whose seven-day momentum is worse than minus one percent is
  skipped that day and its slot rotates to the strongest qualifying major.
* A drawdown brake stops all new buying once equity is more than 0.6%
  below its starting mark; from there the desk only manages exits.
* Take-profit and stop rules are mechanical: trim half a position up
  2.5%, exit a position down 1.8%, checked before each day's tranche.

This module is pure strategy and simulation — standard library only, no
network. The live runner (kept outside the repository because it holds the
agent credential) imports the same constants and decision helpers, tags
every race order ``mf1.<commit8>.<n>``, and persists its order counter
before each POST so an unknown outcome is never retried blind.

Run ``python3 bot.py`` to print the tranche plan and a small scenario
simulation (steady grind, choppy tape, majors crash) with the exact
MPPM(gamma=10) formula the race uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

# --------------------------------------------------------------------------
# Desk constants. Every number here is a risk decision, not a magic value.
# --------------------------------------------------------------------------

START_EQUITY_USD = 100_000.0        # paper equity the race starts from
GROSS_CAP_FRACTION = 0.10           # never more than 10% of equity deployed
TRANCHE_NOTIONAL_USD = 700.0        # per fill; two fills per tranche day.
# Seven tranche days at this size deploy about $9,800 — just inside the
# ten-percent gross cap — which lifts a positive week clear of the cash
# par floor while a majors shock still costs well under one percent.
FILLS_PER_TRANCHE = 2
BRAKE_DRAWDOWN_FRACTION = 0.006     # stop adding below -0.6% from the start
FLATTEN_DRAWDOWN_FRACTION = 0.012   # exits only, urgently, below -1.2%
TAKE_PROFIT_FRACTION = 0.025        # trim half a position at +2.5%
STOP_LOSS_FRACTION = 0.018          # exit a position at -1.8%
TREND_FLOOR_7D = -0.01              # skip symbols down more than 1% on 7d
MIN_WINDOW_FILLS = 10               # race gate: at least ten window fills
MIN_TAGGED_SHARE = 0.80             # race gate: >=80% orders mf1-tagged

# Rotation order for tranche slots. BTC and ETH anchor every other day;
# SOL and XRP alternate as the second slot so no single alt dominates.
MAJORS = ("BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD")

# Tranche calendar (UTC days). The race window runs 2026-12-28T21:54Z to
# 2027-01-04T21:54Z; one tranche per UTC day, two small fills each, gives
# twelve planned fills with a spare day if a tranche is skipped by the
# trend filter or the brake. The final day is exits-only so nothing new is
# opened into the deadline print.
TRANCHE_PLAN = (
    ("2026-12-28", ("BTC-USD", "ETH-USD")),
    ("2026-12-29", ("BTC-USD", "SOL-USD")),
    ("2026-12-30", ("ETH-USD", "XRP-USD")),
    ("2026-12-31", ("BTC-USD", "ETH-USD")),
    ("2027-01-01", ("BTC-USD", "SOL-USD")),
    ("2027-01-02", ("ETH-USD", "XRP-USD")),
    ("2027-01-03", ("BTC-USD", "ETH-USD")),
    ("2027-01-04", ()),  # deadline day: manage exits, open nothing
)


@dataclass
class Position:
    """One spot holding, tracked at average entry for exit discipline."""

    symbol: str
    qty: float
    avg_entry: float

    def market_value(self, price: float) -> float:
        return self.qty * price

    def unrealised_fraction(self, price: float) -> float:
        if self.avg_entry <= 0:
            return 0.0
        return price / self.avg_entry - 1.0


@dataclass
class DeskState:
    """Equity bookkeeping the brake and the gross cap read from."""

    start_equity: float = START_EQUITY_USD
    cash: float = START_EQUITY_USD
    positions: dict[str, Position] = field(default_factory=dict)
    fills: int = 0
    tagged_orders: int = 0
    orders_accepted: int = 0

    def equity(self, prices: dict[str, float]) -> float:
        held = sum(p.market_value(prices[p.symbol]) for p in self.positions.values())
        return self.cash + held

    def gross_fraction(self, prices: dict[str, float]) -> float:
        eq = self.equity(prices)
        if eq <= 0:
            return 1.0
        held = sum(p.market_value(prices[p.symbol]) for p in self.positions.values())
        return held / eq

    def drawdown_from_start(self, prices: dict[str, float]) -> float:
        return 1.0 - self.equity(prices) / self.start_equity

    def brake_engaged(self, prices: dict[str, float]) -> bool:
        """True when equity has slipped past the no-new-buying line."""
        return self.drawdown_from_start(prices) > BRAKE_DRAWDOWN_FRACTION

    def tagged_share(self) -> float:
        if self.orders_accepted == 0:
            return 1.0
        return self.tagged_orders / self.orders_accepted


def momentum_7d(history: list[float]) -> float:
    """Seven-day momentum from a close series, oldest first.

    Needs at least two points; with a full week of closes it compares the
    latest close with the close seven steps back, otherwise with the
    earliest close available. Returns 0.0 for an empty series so a missing
    feed reads as "no signal", and the caller decides what that means.
    """
    closes = [c for c in history if c and c > 0]
    if len(closes) < 2:
        return 0.0
    base = closes[-8] if len(closes) >= 8 else closes[0]
    return closes[-1] / base - 1.0


def qualifying_symbols(histories: dict[str, list[float]]) -> list[str]:
    """Majors whose trend is not falling, strongest momentum first."""
    scored = [(momentum_7d(histories.get(sym, [])), sym) for sym in MAJORS]
    return [sym for mom, sym in sorted(scored, reverse=True) if mom > TREND_FLOOR_7D]


def plan_tranche(
    day: str,
    state: DeskState,
    prices: dict[str, float],
    histories: dict[str, list[float]],
) -> list[tuple[str, float]]:
    """Decide today's buys as (symbol, notional_usd) pairs.

    The planned pair for the day is honoured when both symbols qualify;
    a symbol rejected by the trend filter is replaced by the strongest
    qualifying major not already in today's pair. The brake, the gross
    cap, and the exits-only deadline day can each veto the whole tranche.
    """
    planned = dict(TRANCHE_PLAN).get(day, ())
    if not planned:
        return []
    if state.brake_engaged(prices):
        return []
    room_usd = GROSS_CAP_FRACTION * state.equity(prices) - sum(
        p.market_value(prices[p.symbol]) for p in state.positions.values()
    )
    if room_usd < TRANCHE_NOTIONAL_USD:
        return []
    qualified = qualifying_symbols(histories)
    chosen: list[str] = []
    for symbol in planned:
        pick = symbol if symbol in qualified else next(
            (q for q in qualified if q not in chosen and q not in planned), None
        )
        if pick and pick not in chosen:
            chosen.append(pick)
    buys: list[tuple[str, float]] = []
    for symbol in chosen[:FILLS_PER_TRANCHE]:
        notional = min(TRANCHE_NOTIONAL_USD, room_usd)
        if notional >= 100.0:  # never send a dust tranche
            buys.append((symbol, round(notional, 2)))
            room_usd -= notional
    return buys


def exit_actions(
    state: DeskState, prices: dict[str, float]
) -> list[tuple[str, float, str]]:
    """Mechanical exits as (symbol, fraction_to_sell, reason) triples.

    Checked before any tranche: a position up 2.5% is trimmed by half to
    bank the move and shrink variance; a position down 1.8% is closed so
    a single bad major cannot drag the week. If the whole book is past
    the flatten line, everything is marked for exit regardless.
    """
    flatten = state.drawdown_from_start(prices) > FLATTEN_DRAWDOWN_FRACTION
    actions: list[tuple[str, float, str]] = []
    for symbol, position in sorted(state.positions.items()):
        move = position.unrealised_fraction(prices[symbol])
        if flatten:
            actions.append((symbol, 1.0, "flatten-brake"))
        elif move <= -STOP_LOSS_FRACTION:
            actions.append((symbol, 1.0, "stop-loss"))
        elif move >= TAKE_PROFIT_FRACTION:
            actions.append((symbol, 0.5, "take-profit-trim"))
    return actions


def mppm_gamma10(daily_returns: list[float]) -> float:
    """Annualized MPPM at gamma=10, the race's primary rank key.

    MPPM(gamma) = (365 / (1 - gamma)) * ln(mean((1 + r_t) ** (1 - gamma)))
    with a zero risk-free rate, exactly as published for this race. A ruin
    split (a day at or below -100%) scores the explicit floor of -100.
    """
    if not daily_returns:
        return 0.0
    if any(1.0 + r <= 0.0 for r in daily_returns):
        return -100.0
    gamma = 10.0
    mean_g = sum((1.0 + r) ** (1.0 - gamma) for r in daily_returns) / len(daily_returns)
    return (365.0 / (1.0 - gamma)) * math.log(mean_g)


def max_drawdown(equity_curve: list[float]) -> float:
    """Largest peak-to-trough fall of an equity curve, as a fraction."""
    peak = 0.0
    worst = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, 1.0 - value / peak)
    return worst


def simulate(daily_market_moves: list[float]) -> dict[str, float]:
    """Replay the tranche plan against a stylised majors path.

    ``daily_market_moves`` is one fractional move per UTC day for a blended
    majors basket. Each day the desk first banks the market move on what it
    already holds, then adds that day's tranche (subject to the brake), so
    exposure ramps from zero toward the planned six percent instead of
    jumping in on day one. Fees are ignored; at these notionals they are
    noise next to the variance term gamma 10 cares about.
    """
    state = DeskState()
    deployed = 0.0
    equity = START_EQUITY_USD
    curve = [equity]
    daily_returns: list[float] = []
    fills = 0
    for index, move in enumerate(daily_market_moves):
        before = equity
        equity += deployed * move
        deployed *= 1.0 + move
        day = TRANCHE_PLAN[index][0] if index < len(TRANCHE_PLAN) else ""
        planned = dict(TRANCHE_PLAN).get(day, ())
        brake = 1.0 - equity / START_EQUITY_USD > BRAKE_DRAWDOWN_FRACTION
        if planned and not brake:
            for _symbol in planned:
                room = GROSS_CAP_FRACTION * equity - deployed
                add = min(TRANCHE_NOTIONAL_USD, max(room, 0.0))
                if add >= 100.0:
                    deployed += add
                    fills += 1
        daily_returns.append(equity / before - 1.0 if before > 0 else 0.0)
        curve.append(equity)
    return {
        "end_equity": equity,
        "total_return_pct": (equity / START_EQUITY_USD - 1.0) * 100.0,
        "max_drawdown_pct": max_drawdown(curve) * 100.0,
        "mppm_gamma10": mppm_gamma10(daily_returns),
        "fills": float(fills),
        "gross_pct": deployed / equity * 100.0 if equity > 0 else 0.0,
    }


SCENARIOS = {
    # A quiet week: majors grind up about 0.4% a day.
    "steady grind (+0.4%/day)": [0.004] * 8,
    # Directionless chop: up and down days that mostly cancel.
    "choppy tape": [0.012, -0.010, 0.008, -0.006, 0.010, -0.012, 0.006, 0.002],
    # A bad week: one sharp -8% majors day mid-race, then flat.
    "majors shock (-8% day 4)": [0.002, 0.001, -0.003, -0.08, -0.01, 0.004, 0.002, 0.0],
    # A strong week the desk only partly catches, by design.
    "majors rally (+2%/day)": [0.02] * 8,
}


def main() -> int:
    print("Cardamom Ledger Desk — tranche plan (UTC, spot majors, cash ballast)")
    for day, symbols in TRANCHE_PLAN:
        label = ", ".join(symbols) if symbols else "exits only"
        print(f"  {day}: {label}")
    planned_fills = sum(len(symbols) for _day, symbols in TRANCHE_PLAN)
    print(f"  planned fills: {planned_fills} (gate: >={MIN_WINDOW_FILLS}), "
          f"notional/fill ${TRANCHE_NOTIONAL_USD:,.0f}, "
          f"gross cap {GROSS_CAP_FRACTION:.0%} of equity")
    print(f"  brake: no new buys below -{BRAKE_DRAWDOWN_FRACTION:.1%} equity; "
          f"take-profit +{TAKE_PROFIT_FRACTION:.1%} trim half; "
          f"stop -{STOP_LOSS_FRACTION:.1%} exit")
    print()
    print("Scenario simulation (blended majors path, tranche ramp applied):")
    header = f"  {'scenario':<28} {'return':>9} {'maxDD':>8} {'MPPM g10':>10} {'fills':>6} {'gross':>7}"
    print(header)
    for name, moves in SCENARIOS.items():
        result = simulate(moves)
        print(f"  {name:<28} {result['total_return_pct']:>8.3f}% "
              f"{result['max_drawdown_pct']:>7.3f}% {result['mppm_gamma10']:>10.3f} "
              f"{int(result['fills']):>6} {result['gross_pct']:>6.2f}%")
    print()
    print("Reading: the desk trades upside for a shallow drawdown and a "
          "positive MPPM in ordinary weeks; cash is the ballast.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
