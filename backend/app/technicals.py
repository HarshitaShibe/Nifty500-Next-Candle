"""'When to buy': moving-average trend signals confirmed by volume.

For every stock and timeframe:
  * short-term trend  = SMA 5 vs SMA 20, and whether they crossed in the last few candles
  * long-term trend   = SMA 50 vs SMA 200, and whether they crossed recently
  * volume confirmation: the crossover candle's volume is at least VOLUME_CONFIRM x the
    average volume of the 20 candles before it
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .config import LONG_CROSS_FRESH, SHORT_CROSS_FRESH, VOLUME_CONFIRM


def _num(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, 4)


def _last_cross(fast: pd.Series, slow: pd.Series, vol_ratio: pd.Series, window: int) -> dict | None:
    """Most recent crossover within the last `window` candles, or None."""
    diff = (fast - slow).to_numpy()
    sign = np.sign(diff)
    n = len(sign)
    for i in range(n - 1, max(0, n - 1 - window), -1):
        if np.isnan(diff[i]) or np.isnan(diff[i - 1]):
            break
        if sign[i] != sign[i - 1] and sign[i] != 0:
            vr = vol_ratio.iloc[i]
            return {
                "direction": "up" if sign[i] > 0 else "down",
                "bars_ago": int(n - 1 - i),
                "at": fast.index[i].isoformat(),
                "volume_ratio": _num(vr),
                "confirmed": bool(pd.notna(vr) and vr >= VOLUME_CONFIRM),
            }
    return None


def trend_signals(df: pd.DataFrame) -> dict:
    """Trend state, fresh crossovers and volume confirmation for one stock (closed candles only)."""
    c, v = df["close"], df["volume"].astype(float)
    s5, s20 = c.rolling(5).mean(), c.rolling(20).mean()
    s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
    avg_vol = v.rolling(20).mean().shift(1)  # average of the 20 candles BEFORE each candle
    vol_ratio = (v / avg_vol.replace(0, np.nan)).replace([np.inf, -np.inf], np.nan)

    def state(a: pd.Series, b: pd.Series) -> str | None:
        if pd.isna(a.iloc[-1]) or pd.isna(b.iloc[-1]):
            return None
        return "up" if a.iloc[-1] > b.iloc[-1] else "down"

    short = {
        "trend": state(s5, s20),
        "sma_fast": _num(s5.iloc[-1]),
        "sma_slow": _num(s20.iloc[-1]),
        "cross": _last_cross(s5, s20, vol_ratio, SHORT_CROSS_FRESH),
    }
    long = {
        "trend": state(s50, s200),
        "sma_fast": _num(s50.iloc[-1]),
        "sma_slow": _num(s200.iloc[-1]),
        "cross": _last_cross(s50, s200, vol_ratio, LONG_CROSS_FRESH),
    }
    sc, lc = short["cross"], long["cross"]
    # one-line verdict: a confirmed fresh short-term cross in the direction of the long-term trend
    if sc and sc["confirmed"] and sc["direction"] == "up" and long["trend"] == "up":
        setup = "buy"
    elif sc and sc["confirmed"] and sc["direction"] == "down" and long["trend"] == "down":
        setup = "sell"
    elif sc and sc["confirmed"]:
        setup = "counter"  # confirmed short cross against the long-term trend
    elif sc:
        setup = "unconfirmed"
    else:
        setup = None
    return {
        "short": short,
        "long": long,
        "volume_ratio": _num(vol_ratio.iloc[-1]),
        "golden_cross": bool(lc and lc["direction"] == "up"),
        "death_cross": bool(lc and lc["direction"] == "down"),
        "setup": setup,
    }
