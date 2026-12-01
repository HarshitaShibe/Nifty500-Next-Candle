"""Train the timeframe models.

    python -m app.train                          # all 4 timeframes, full Nifty 500
    python -m app.train --interval 5m 15m        # selected timeframes
    python -m app.train --universe nifty50       # faster, 50 stocks
    python -m app.train --max-symbols 100        # first N stocks of the universe
    python -m app.train --source upstox          # 5m/15m history from Upstox (see README)
"""
from __future__ import annotations

import argparse
import json
import time

from .config import INTERVALS, TRAIN_SOURCE, UPSTOX_INTERVALS, UPSTOX_TRAIN_PERIOD
from .data import CachedFetcher, make_source
from .model import train
from .universe import load_universe, to_yahoo


def run(
    intervals: list[str], universe: str, max_symbols: int | None, fetcher: CachedFetcher | None = None,
    source: str | None = None,
):
    source = (source or TRAIN_SOURCE).lower()
    fetchers: dict[str, CachedFetcher] = {}

    def fetcher_for(iv: str) -> tuple[CachedFetcher, str, str]:
        """(fetcher, source name, period) for one timeframe."""
        if fetcher is not None:
            return fetcher, "custom", INTERVALS[iv].train_period
        name = "upstox" if source == "upstox" and iv in UPSTOX_INTERVALS else "yahoo"
        if name not in fetchers:
            fetchers[name] = CachedFetcher(make_source(name))
        period = UPSTOX_TRAIN_PERIOD[iv] if name == "upstox" else INTERVALS[iv].train_period
        return fetchers[name], name, period

    uni = load_universe(universe)
    industry = dict(zip(uni["symbol"], uni["industry"].fillna("")))
    syms = uni["symbol"].tolist()
    if max_symbols:
        syms = syms[:max_symbols]
    tickers = [to_yahoo(s) for s in syms]
    results = {}
    for iv in intervals:
        f, src, period = fetcher_for(iv)
        t0 = time.time()
        print(f"\n=== {iv}: downloading {len(tickers)} symbols from {src}, period={period}")
        bars, market = f.get_with_market(tickers, iv, period=period)
        print(f"    got {len(bars)} symbols in {time.time() - t0:.0f}s, training...")
        model = train(bars, iv, market, industry)
        model.save()
        m = model.metrics
        print(
            f"    accuracy {m['accuracy']:.3f} (baseline {m['baseline_accuracy']:.3f}), "
            f"AUC {m['auc']:.3f}, signal accuracy {m['signal_accuracy']:.3f} "
            f"on {m['signal_coverage']:.0%} of bars (threshold {m['buy_threshold']:.2f}: {m['threshold_rule']}), "
            f"rank spread {m['rank_spread_bps']:.1f} bps, "
            f"{time.time() - t0:.0f}s total"
        )
        if m.get("walk_forward"):
            wf = m["walk_forward"]
            per_period = ", ".join(f"{f['signal_accuracy']:.1%}" for f in wf)
            print(f"    walk-forward: calls beat guessing in {m['walk_forward_beats_baseline']} of {len(wf)} periods ({per_period})")
        cal = m["calibration"]
        print(f"    calibration: predictions off by {cal['mean_gap']:.1%} on average, Brier {cal['brier']:.4f} "
              f"(guessing {cal['brier_baseline']:.4f})")
        for k, v in model.backtest["strategies"].items():
            print(f"      {v['label']:<48} {v['summary']['total_return_pct']:+8.2f}%")
        results[iv] = m
    return results


def main():
    p = argparse.ArgumentParser(description="Train Nifty 500 next-bar direction models")
    p.add_argument("--interval", nargs="+", default=list(INTERVALS), choices=list(INTERVALS))
    p.add_argument("--universe", default="nifty500", choices=["nifty500", "nifty50"])
    p.add_argument("--max-symbols", type=int, default=None)
    p.add_argument("--source", choices=["yahoo", "upstox"], default=None, help="default: TRAIN_SOURCE in .env")
    a = p.parse_args()
    res = run(a.interval, a.universe, a.max_symbols, source=a.source)
    hide = {"threshold_grid", "calibration", "walk_forward"}
    print(json.dumps({k: {x: y for x, y in v.items() if x not in hide} for k, v in res.items()}, indent=2, default=str))


if __name__ == "__main__":
    main()
