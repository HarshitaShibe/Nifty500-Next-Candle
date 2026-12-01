"""Offline tests for the SMA crossover screener and the fundamentals checks."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.config import IST
from app.fundamentals import evaluate
from app.technicals import trend_signals


def _frame(close, volume):
    idx = pd.date_range("2026-01-01", periods=len(close), freq="D", tz=IST)
    c = np.asarray(close, float)
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": np.asarray(volume, float)}, index=idx)


def test_fresh_bullish_cross_confirmed_by_volume():
    # 230 candles drifting up (long-term trend up), a dip, then a sharp bounce on heavy volume
    close = list(np.linspace(100, 160, 230)) + [150, 148, 147, 146, 145, 144, 143, 215]
    vol = [1000] * (len(close) - 1) + [5000]
    t = trend_signals(_frame(close, vol))
    assert t["long"]["trend"] == "up"
    c = t["short"]["cross"]
    assert c and c["direction"] == "up" and c["bars_ago"] <= 1
    # the cross happens on one of the last two candles; volume confirmation only if it is the heavy one
    if c["bars_ago"] == 0:
        assert c["confirmed"] and c["volume_ratio"] >= 4.5 and t["setup"] == "buy"


def test_no_cross_on_steady_trend():
    close = np.linspace(100, 200, 260)
    t = trend_signals(_frame(close, [1000] * 260))
    assert t["short"]["trend"] == "up" and t["short"]["cross"] is None and t["setup"] is None


def test_fundamental_checks_and_lender_exemptions():
    raw = {
        "roe": 0.22, "roce": 0.19, "revenue_cagr": 0.14, "eps_cagr": 0.12, "de": 0.3, "icr": 8.0,
        "pe": 28.0, "peg": 1.2, "promoter": 0.55, "institutions": 0.25,
        "op_margin": [{"year": 2023, "value": 18.0}, {"year": 2024, "value": 20.0}],
        "net_margin": [{"year": 2023, "value": 9.0}, {"year": 2024, "value": 11.0}],
        "ocf": [{"year": 2023, "value": 900.0}, {"year": 2024, "value": 1100.0}],
        "fcf": [{"year": 2024, "value": 400.0}],
    }
    good = evaluate(raw, "Information Technology")
    assert good["passed"] == good["judged"] == 13 and good["grade"] == "A"
    bank = evaluate({**raw, "de": 6.0}, "Financial Services")
    assert bank["checks"]["de"]["pass"] is None and bank["judged"] == 7  # 6 checks skipped for lenders
    weak = evaluate({**raw, "roe": 0.05, "de": 2.5, "pe": -10}, "Information Technology")
    assert not weak["checks"]["roe"]["pass"] and not weak["checks"]["de"]["pass"] and not weak["checks"]["pe"]["pass"]
