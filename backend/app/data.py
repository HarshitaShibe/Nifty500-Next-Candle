"""Market data access (Yahoo Finance via yfinance) with batching and caching."""
from __future__ import annotations

import threading
import time
from datetime import datetime, time as dtime, timedelta
from typing import Protocol

import pandas as pd

from .config import DOWNLOAD_BATCH, INTERVALS, IST, MARKET_INDEX

OHLCV = ["open", "high", "low", "close", "volume"]

# yfinance keeps global state and is not thread-safe: run one download at a time
_YF_LOCK = threading.Lock()


class DataSource(Protocol):
    def download(self, tickers: list[str], period: str, interval: str) -> dict[str, pd.DataFrame]:
        ...


def _normalize(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Lower-case OHLCV columns, IST tz-aware index, no empty rows."""
    df = df.rename(columns=str.lower)
    df = df[[c for c in OHLCV if c in df.columns]].copy()
    df = df.dropna(subset=["close"])
    idx = pd.DatetimeIndex(df.index)
    idx = idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
    df.index = idx
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if "volume" in df:
        df["volume"] = df["volume"].fillna(0)
    return df


class YahooSource:
    """Downloads OHLCV from Yahoo Finance in batches."""

    def download(self, tickers: list[str], period: str, interval: str) -> dict[str, pd.DataFrame]:
        import yfinance as yf

        out: dict[str, pd.DataFrame] = {}
        for i in range(0, len(tickers), DOWNLOAD_BATCH):
            batch = tickers[i : i + DOWNLOAD_BATCH]
            try:
                with _YF_LOCK:
                    raw = yf.download(
                        batch,
                        period=period,
                        interval=interval,
                        group_by="ticker",
                        auto_adjust=True,
                        threads=True,
                        progress=False,
                    )
            except Exception as exc:  # noqa: BLE001
                print(f"[data] batch {i // DOWNLOAD_BATCH} failed: {exc}")
                continue
            if raw is None or raw.empty:
                continue
            for t in batch:
                try:
                    if isinstance(raw.columns, pd.MultiIndex):
                        if t not in raw.columns.get_level_values(0):
                            continue
                        df = raw[t]
                    else:
                        df = raw
                    df = _normalize(df, interval)
                    if len(df):
                        out[t] = df
                except Exception as exc:  # noqa: BLE001
                    print(f"[data] {t}: {exc}")
        return out


def make_source(name: str | None = None) -> DataSource:
    """'yahoo' (default) or 'upstox'."""
    from .config import DATA_SOURCE

    name = (name or DATA_SOURCE).lower()
    if name == "upstox":
        from .upstox import UpstoxSource

        return UpstoxSource()
    return YahooSource()


def drop_incomplete_bar(df: pd.DataFrame, interval: str, now: datetime | None = None) -> pd.DataFrame:
    """Remove the last bar if it is still forming, so features only use closed bars."""
    if df.empty:
        return df
    now = now or datetime.now(IST)
    spec = INTERVALS[interval]
    last = df.index[-1]
    if spec.intraday:
        complete = last + timedelta(minutes=spec.minutes) <= now
        # an hourly bar starting 15:15 closes at 15:30 (market close), not 16:15
        session_end = last.normalize() + timedelta(hours=15, minutes=30)
        complete = complete or now >= session_end
    else:
        close_dt = datetime.combine(last.date(), dtime(15, 30), tzinfo=IST)
        complete = now >= close_dt
    return df if complete else df.iloc[:-1]


def market_status(now: datetime | None = None) -> dict:
    now = now or datetime.now(IST)
    open_t, close_t = dtime(9, 15), dtime(15, 30)
    is_open = now.weekday() < 5 and open_t <= now.time() <= close_t
    return {"open": is_open, "now_ist": now.isoformat(timespec="seconds")}


def next_bar_window(last_bar: pd.Timestamp, interval: str) -> tuple[str, str]:
    """Start/end of the bar being predicted (the one after the last closed bar)."""
    spec = INTERVALS[interval]
    if not spec.intraday:
        d = last_bar.date() + timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        start = datetime.combine(d, dtime(9, 15), tzinfo=IST)
        end = datetime.combine(d, dtime(15, 30), tzinfo=IST)
        return start.isoformat(), end.isoformat()
    start = last_bar + timedelta(minutes=spec.minutes)
    session_end = last_bar.normalize() + timedelta(hours=15, minutes=30)
    if start >= session_end:  # next bar is tomorrow's first bar
        d = last_bar.date() + timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        start = pd.Timestamp(datetime.combine(d, dtime(9, 15), tzinfo=IST))
    end = min(start + timedelta(minutes=spec.minutes), start.normalize() + timedelta(hours=15, minutes=30))
    return start.isoformat(), pd.Timestamp(end).isoformat()


class CachedFetcher:
    """Thread-safe TTL cache around a DataSource, keyed by (tickers, period, interval)."""

    def __init__(self, source: DataSource | None = None):
        self.source = source or make_source()
        self._cache: dict[tuple, tuple[float, dict[str, pd.DataFrame]]] = {}
        self._lock = threading.Lock()

    def get(self, tickers: list[str], interval: str, period: str | None = None, ttl: int | None = None):
        spec = INTERVALS[interval]
        period = period or spec.live_period
        ttl = spec.refresh_seconds if ttl is None else ttl
        key = (tuple(sorted(tickers)), period, interval)
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        data = self.source.download(tickers, period, interval)
        with self._lock:
            self._cache[key] = (time.time(), data)
        return data

    def get_with_market(self, tickers: list[str], interval: str, period: str | None = None):
        """Download tickers plus the Nifty index; returns (data, market_df_or_None)."""
        data = self.get(list(tickers) + [MARKET_INDEX], interval, period)
        market = data.get(MARKET_INDEX)
        stocks = {k: v for k, v in data.items() if k != MARKET_INDEX}
        return stocks, market
