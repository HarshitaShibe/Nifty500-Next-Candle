"""Upstox data source (official NSE data via a broker API).

Why Upstox: free API, official exchange data, and 5-minute candles back to Jan 2022
(Yahoo only gives 60 days of 5m/15m history).

Auth: create an **Analytics Token** (read-only, valid 1 year) on the Upstox Developer Apps
page and put it in backend/.env as UPSTOX_ACCESS_TOKEN=...

Design:
  * Native 5-minute and daily candles are downloaded; 15m and 1h candles are built by
    resampling 5m, so one download serves three timeframes.
  * History is fetched in calendar-aligned chunks (months for 5m, decades for 1d). Finished
    chunks never change, so they are cached on disk and downloaded only once.
  * Today's candles come from the intraday endpoint (cached for 30 s in memory).
  * A rate limiter keeps requests inside Upstox's limits (50/s, 500/min, 2000/30min).
"""
from __future__ import annotations

import gzip
import io
import json
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import quote

import pandas as pd
import requests

from .config import DATA_DIR, IST

BASE = "https://api.upstox.com/v3/historical-candle"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
INDEX_KEYS = {"^NSEI": "NSE_INDEX|Nifty 50"}
CACHE_DIR = DATA_DIR / "upstox_cache"
MAP_FILE = DATA_DIR / "upstox_nse_eq.json"


class RateLimiter:
    """Sliding-window limiter for several windows at once (kept a bit under Upstox's limits)."""

    def __init__(self, limits=((1, 45), (60, 450), (1800, 1900))):
        self.limits = limits
        self.calls: deque[float] = deque()
        self.lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self.lock:
                now = time.time()
                while self.calls and now - self.calls[0] > self.limits[-1][0]:
                    self.calls.popleft()
                delay = 0.0
                for window, cap in self.limits:
                    recent = [t for t in self.calls if now - t <= window]
                    if len(recent) >= cap:
                        delay = max(delay, window - (now - recent[0]) + 0.01)
                if delay <= 0:
                    self.calls.append(now)
                    return
            time.sleep(min(delay, 5))


def _period_days(period: str) -> int:
    n, unit = int(period[:-1]), period[-1]
    return n * 365 if unit == "y" else n * 30 if unit == "o" else n


def _month_chunks(start: date, end: date):
    d = date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        yield d, nxt - timedelta(days=1)
        d = nxt


def _decade_chunks(start: date, end: date):
    y = start.year // 10 * 10
    while y <= end.year:
        yield date(y, 1, 1), date(y + 9, 12, 31)
        y += 10


def _to_frame(candles: list) -> pd.DataFrame:
    if not candles:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(candles).iloc[:, :6]
    df.columns = ["ts", "open", "high", "low", "close", "volume"]
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("ts"), utc=True)).tz_convert(IST)
    return df.astype(float).sort_index()


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Build 15m / 1h candles from 5m candles, aligned to the 09:15 session open."""
    if df.empty:
        return df
    offset = "15min" if rule == "1h" else None  # hourly candles run 09:15-10:15, ...
    r = df.resample(rule if rule != "1h" else "60min", offset=offset, label="left", closed="left")
    out = r.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return out.dropna(subset=["close"])


class UpstoxSource:
    """DataSource backed by the Upstox v3 historical + intraday candle APIs."""

    def __init__(self, token: str | None = None, workers: int = 8):
        self.token = token or os.getenv("UPSTOX_ACCESS_TOKEN", "")
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"
        self.limiter = RateLimiter()
        self.workers = workers
        self._keys: dict[str, str] | None = None
        self._mem: dict[str, tuple[float, pd.DataFrame]] = {}
        self._mem_lock = threading.Lock()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ instruments
    def instrument_keys(self) -> dict[str, str]:
        """NSE trading symbol -> Upstox instrument key (refreshed weekly)."""
        if self._keys is not None:
            return self._keys
        fresh = MAP_FILE.exists() and time.time() - MAP_FILE.stat().st_mtime < 7 * 86400
        if not fresh:
            try:
                r = requests.get(INSTRUMENTS_URL, timeout=60)
                r.raise_for_status()
                rows = json.load(gzip.open(io.BytesIO(r.content)))
                keys = {
                    x["trading_symbol"]: x["instrument_key"]
                    for x in rows
                    if x.get("segment") == "NSE_EQ" and x.get("instrument_type") == "EQ"
                }
                MAP_FILE.write_text(json.dumps(keys))
            except Exception as exc:  # noqa: BLE001
                if not MAP_FILE.exists():
                    raise RuntimeError(f"Could not download the Upstox instrument list: {exc}") from exc
                print(f"[upstox] instrument list refresh failed, using cached copy: {exc}")
        self._keys = json.loads(MAP_FILE.read_text())
        return self._keys

    def _key(self, ticker: str) -> str | None:
        if ticker in INDEX_KEYS:
            return INDEX_KEYS[ticker]
        sym = ticker[:-3] if ticker.endswith(".NS") else ticker
        return self.instrument_keys().get(sym)

    # ----------------------------------------------------------------- HTTP
    def _get(self, url: str) -> list:
        for attempt in range(4):
            self.limiter.wait()
            r = self.session.get(url, timeout=30)
            if r.status_code == 429:  # rate limited: back off and retry
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 401:
                raise PermissionError(
                    "Upstox rejected the token. Create an Analytics Token on the Upstox Developer "
                    "Apps page and set UPSTOX_ACCESS_TOKEN in backend/.env"
                )
            if r.status_code >= 400:
                return []  # e.g. dates before the instrument existed
            return r.json().get("data", {}).get("candles", []) or []
        return []

    def _chunk(self, key: str, unit: str, interval: int, start: date, end: date, today: date) -> pd.DataFrame:
        """One calendar-aligned history chunk; finished chunks are cached on disk."""
        stop = min(end, today - timedelta(days=1))
        if stop < start:
            return _to_frame([])
        complete = end < today
        path = CACHE_DIR / f"{key.replace('|', '_').replace(' ', '_')}_{unit}{interval}_{start}_{end}.json"
        if complete and path.exists():
            return _to_frame(json.loads(path.read_text()))
        url = f"{BASE}/{quote(key, safe='')}/{unit}/{interval}/{stop}/{start}"
        candles = self._get(url)
        if complete:
            path.write_text(json.dumps(candles))
        return _to_frame(candles)

    def _intraday(self, key: str, unit: str, interval: int) -> pd.DataFrame:
        cache_key = f"{key}|{unit}|{interval}"
        with self._mem_lock:
            hit = self._mem.get(cache_key)
            if hit and time.time() - hit[0] < 30:
                return hit[1]
        df = _to_frame(self._get(f"{BASE}/intraday/{quote(key, safe='')}/{unit}/{interval}"))
        with self._mem_lock:
            self._mem[cache_key] = (time.time(), df)
        return df

    def _history(self, key: str, native: str, days: int) -> pd.DataFrame:
        today = datetime.now(IST).date()
        start = today - timedelta(days=days)
        if native == "5m":
            unit, iv, chunks = "minutes", 5, _month_chunks(start, today)
        else:
            unit, iv, chunks = "days", 1, _decade_chunks(start, today)
        parts = [self._chunk(key, unit, iv, a, b, today) for a, b in chunks]
        parts.append(self._intraday(key, unit, iv))
        parts = [p for p in parts if not p.empty]
        if not parts:
            return _to_frame([])
        df = pd.concat(parts)
        df = df[~df.index.duplicated(keep="last")].sort_index()
        cutoff = pd.Timestamp(datetime.combine(start, datetime.min.time()), tz=IST)
        return df[df.index >= cutoff]

    # ----------------------------------------------------------- DataSource
    def download(self, tickers: list[str], period: str, interval: str) -> dict[str, pd.DataFrame]:
        native = "1d" if interval == "1d" else "5m"
        days = _period_days(period)

        def one(t: str):
            key = self._key(t)
            if key is None:
                return t, None
            try:
                df = self._history(key, native, days)
            except PermissionError:
                raise
            except Exception as exc:  # noqa: BLE001
                print(f"[upstox] {t}: {exc}")
                return t, None
            if interval in ("15m", "1h") and not df.empty:
                df = resample(df, "15min" if interval == "15m" else "1h")
            return t, df

        self.instrument_keys()  # load once before threading
        out: dict[str, pd.DataFrame] = {}
        missing = []
        with ThreadPoolExecutor(self.workers) as pool:
            for t, df in pool.map(one, tickers):
                if df is not None and len(df):
                    out[t] = df
                else:
                    missing.append(t)
        if missing:
            print(f"[upstox] no data for {len(missing)} symbols: {', '.join(missing[:8])}{' …' if len(missing) > 8 else ''}")
        return out


if __name__ == "__main__":  # quick connectivity check:  python -m app.upstox
    src = UpstoxSource()
    print("token set:", bool(src.token))
    keys = src.instrument_keys()
    print(f"instrument list: {len(keys)} NSE equities (RELIANCE -> {keys.get('RELIANCE')})")
    for iv, period in (("5m", "5d"), ("15m", "5d"), ("1d", "30d")):
        data = src.download(["RELIANCE.NS", "^NSEI"], period, iv)
        for t, df in data.items():
            print(f"\n{t} {iv}: {len(df)} candles, {df.index.min()} -> {df.index.max()}")
            print(df.tail(3).to_string())
