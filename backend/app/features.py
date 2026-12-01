"""Feature engineering.

The user never looks at candlesticks or indicators; the model does. Every feature
is scale-free (returns, ratios, z-scores), so one model per timeframe can be
trained on all 500 stocks pooled together.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import BARS_PER_DAY, BARS_PER_HOUR

EPS = 1e-12

# Cross-sectional features: computed across all stocks at the same timestamp
CS_COLS = [
    "breadth_up", "breadth_ret_1", "breadth_ret_5", "dispersion_5",
    "sector_ret_5", "rel_sector_5", "cs_rank_1", "cs_rank_5",
]


def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / (dn + EPS)
    return 100 - 100 / (1 + rs)


def _atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def build_features(df: pd.DataFrame, interval: str, market: pd.DataFrame | None = None) -> pd.DataFrame:
    """Return a feature frame aligned to df.index (rows with NaN warmup included)."""
    c, o, h, l, v = df["close"], df["open"], df["high"], df["low"], df["volume"]
    logc = np.log(c)
    r1 = logc.diff()
    f: dict = {}  # columns collected in a dict, framed once at the end (much faster)

    # --- momentum / returns
    for k in (1, 2, 3, 5, 10, 20):
        f[f"ret_{k}"] = logc.diff(k)
    vol20 = r1.rolling(20).std()
    f["vol_10"] = r1.rolling(10).std()
    f["vol_20"] = vol20
    f["vol_ratio"] = f["vol_10"] / (vol20 + EPS)
    f["ret_1_z"] = r1 / (vol20 + EPS)
    f["ret_5_z"] = f["ret_5"] / (vol20 * np.sqrt(5) + EPS)

    # --- trend
    sma20 = c.rolling(20).mean()
    sma50 = c.rolling(50).mean()
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    sig = macd.ewm(span=9, adjust=False).mean()
    f["dist_sma20"] = c / sma20 - 1
    f["dist_sma50"] = c / sma50 - 1
    f["sma20_slope"] = sma20.pct_change(5)
    f["macd"] = macd / c
    f["macd_hist"] = (macd - sig) / c

    # --- oscillators
    f["rsi_14"] = _rsi(c, 14) / 100
    f["rsi_7"] = _rsi(c, 7) / 100
    std20 = c.rolling(20).std()
    f["bb_pctb"] = (c - (sma20 - 2 * std20)) / (4 * std20 + EPS)
    f["bb_width"] = 4 * std20 / (sma20 + EPS)
    lo14, hi14 = l.rolling(14).min(), h.rolling(14).max()
    f["stoch_k"] = (c - lo14) / (hi14 - lo14 + EPS)
    f["atr_pct"] = _atr(df) / c

    # --- candle structure (what a trader reads from the chart)
    rng = (h - l).replace(0, np.nan)
    f["body"] = (c - o) / rng
    f["upper_wick"] = (h - np.maximum(c, o)) / rng
    f["lower_wick"] = (np.minimum(c, o) - l) / rng
    f["range_pct"] = (h - l) / c
    f["gap"] = o / c.shift(1) - 1
    f["close_loc_20"] = (c - l.rolling(20).min()) / (h.rolling(20).max() - l.rolling(20).min() + EPS)

    # --- volume
    lv = np.log1p(v)
    f["vol_z"] = (lv - lv.rolling(20).mean()) / (lv.rolling(20).std() + EPS)
    f["vol_trend"] = v.rolling(5).mean() / (v.rolling(20).mean() + EPS)
    f["signed_vol"] = np.sign(r1) * f["vol_z"]

    # --- calendar
    idx = df.index
    f["dow"] = idx.dayofweek
    if interval != "1d":
        mins = (idx.hour * 60 + idx.minute - 555).astype(float)  # minutes since 09:15
        f["tod_sin"] = np.sin(2 * np.pi * mins / 375)
        f["tod_cos"] = np.cos(2 * np.pi * mins / 375)
        f["first_bar"] = (mins <= 0).astype(int)
    else:
        f["month"] = idx.month

    # --- higher-timeframe context (the 1h/1d/5d picture behind a 5m candle)
    bpd = BARS_PER_DAY[interval]
    if interval != "1d":
        bph = BARS_PER_HOUR[interval]
        if bph > 1:
            f["htf_ret_1h"] = logc.diff(bph)
            f["htf_dist_1h"] = c / c.rolling(bph * 3).mean() - 1
        f["htf_ret_1d"] = logc.diff(bpd)
        f["htf_ret_5d"] = logc.diff(5 * bpd)
        f["htf_dist_1d"] = c / c.rolling(bpd).mean() - 1
        f["htf_dist_5d"] = c / c.rolling(5 * bpd).mean() - 1
        f["htf_vol_1d"] = r1.rolling(bpd).std() / (vol20 + EPS)

        # --- session context (today so far)
        day = pd.Series(idx.normalize(), index=idx)
        day_open = o.groupby(day).transform("first")
        hi_sess = h.groupby(day).cummax()
        lo_sess = l.groupby(day).cummin()
        f["sess_ret"] = np.log(c / day_open)
        f["sess_pos"] = (c - lo_sess) / (hi_sess - lo_sess).replace(0, np.nan)
        prev_close = day.map(c.groupby(day).last().shift(1))
        f["gap_day"] = np.log(day_open / prev_close)
        f["vs_prev_close"] = np.log(c / prev_close)
        cum_v = v.groupby(day).cumsum().replace(0, np.nan)
        vwap = (((h + l + c) / 3) * v).groupby(day).cumsum() / cum_v
        f["vwap_dist"] = c / vwap - 1
    else:
        f["ret_60"] = logc.diff(60)
        f["dist_sma100"] = c / c.rolling(100).mean() - 1
        lo250 = l.rolling(250, min_periods=120).min()
        hi250 = h.rolling(250, min_periods=120).max()
        f["pos_52w"] = (c - lo250) / (hi250 - lo250 + EPS)

    # --- market context (Nifty 50 index)
    if market is not None and not market.empty:
        mc = np.log(market["close"]).reindex(df.index, method="ffill")
        mr1 = mc.diff()
        f["mkt_ret_1"] = mr1
        f["mkt_ret_5"] = mc.diff(5)
        f["mkt_dist_sma20"] = np.exp(mc) / np.exp(mc).rolling(20).mean() - 1
        f["rel_ret_5"] = f["ret_5"] - f["mkt_ret_5"]
        cov = r1.rolling(20).cov(mr1)
        f["beta_20"] = cov / (mr1.rolling(20).var() + EPS)
    else:
        for col in ("mkt_ret_1", "mkt_ret_5", "mkt_dist_sma20", "rel_ret_5", "beta_20"):
            f[col] = np.nan

    out = pd.DataFrame(f, index=df.index)
    vals = out.to_numpy(dtype=float)
    vals[~np.isfinite(vals)] = np.nan
    return pd.DataFrame(vals, index=df.index, columns=out.columns)


def cross_section(feats: dict[str, pd.DataFrame], industry: dict[str, str]) -> dict | None:
    """Market breadth, sector strength and relative rank across the whole universe.
    `feats` maps symbol -> feature frame (from build_features)."""
    if not feats:
        return None
    r1 = pd.DataFrame({s: f["ret_1"] for s, f in feats.items()})
    r5 = pd.DataFrame({s: f["ret_5"] for s, f in feats.items()})
    up = (r1 > 0).astype(float).where(r1.notna())
    market = pd.DataFrame({
        "breadth_up": up.mean(axis=1),        # share of stocks whose last candle closed up
        "breadth_ret_1": r1.mean(axis=1),     # average stock move, last candle
        "breadth_ret_5": r5.mean(axis=1),     # average stock move, last 5 candles
        "dispersion_5": r5.std(axis=1),       # how differently stocks are moving
    })
    groups = pd.Series({s: industry.get(s, "") or "Other" for s in r5.columns})
    sector = r5.T.groupby(groups).mean().T    # timestamp x sector
    return {
        "market": market,
        "sector": sector,
        "rank1": r1.rank(axis=1, pct=True),
        "rank5": r5.rank(axis=1, pct=True),
    }


def apply_cross_section(f: pd.DataFrame, symbol: str, industry: str, ctx: dict | None) -> pd.DataFrame:
    """Attach cross-sectional context for one stock (NaN when unavailable)."""
    f = f.copy()
    if ctx is None:
        for col in CS_COLS:
            f[col] = np.nan
        return f
    m = ctx["market"].reindex(f.index)
    for col in m.columns:
        f[col] = m[col].to_numpy()
    sec = ctx["sector"]
    key = industry or "Other"
    f["sector_ret_5"] = sec[key].reindex(f.index).to_numpy() if key in sec.columns else np.nan
    f["rel_sector_5"] = f["ret_5"] - f["sector_ret_5"]
    for k, col in (("rank1", "cs_rank_1"), ("rank5", "cs_rank_5")):
        tab = ctx[k]
        f[col] = tab[symbol].reindex(f.index).to_numpy() if symbol in tab.columns else np.nan
    return f


def build_labels(df: pd.DataFrame) -> pd.DataFrame:
    """Next-bar targets: direction (1 = closes higher) and log return.
    Unchanged closes (common on 5m) have no direction, so they are left unlabelled
    instead of being counted as 'down'."""
    fwd = np.log(df["close"].shift(-1) / df["close"])
    target = (fwd > 0).astype(float).where(fwd.notna() & (fwd != 0))
    return pd.DataFrame({"fwd_ret": fwd, "target": target})


def feature_columns(interval: str) -> list[str]:
    """Stable feature ordering for a timeframe."""
    dummy_idx = pd.date_range("2024-01-01 09:15", periods=80, freq="5min", tz="Asia/Kolkata")
    rng = np.random.default_rng(0)
    p = 100 + rng.standard_normal(80).cumsum()
    d = pd.DataFrame({"open": p, "high": p + 1, "low": p - 1, "close": p, "volume": 1000.0}, index=dummy_idx)
    return list(build_features(d, interval, d).columns) + CS_COLS
