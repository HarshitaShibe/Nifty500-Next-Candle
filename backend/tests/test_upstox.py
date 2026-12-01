"""Offline tests for the Upstox data source. HTTP is mocked with responses in the format
documented at upstox.com/developer/api-documentation/v3/get-historical-candle-data."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app import upstox
from app.config import IST


def _candles(day: date, n: int = 75, start_price: float = 100.0) -> list:
    t = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    out, p = [], start_price
    for i in range(n):
        out.append([(t + timedelta(minutes=5 * i)).isoformat(), p, p + 1, p - 1, p + 0.5, 1000, 0])
        p += 0.5
    return out[::-1]  # Upstox returns newest first


class FakeResp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status

    def json(self):
        return self._p


@pytest.fixture()
def src(tmp_path, monkeypatch):
    monkeypatch.setattr(upstox, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(upstox, "MAP_FILE", tmp_path / "map.json")
    (tmp_path / "map.json").write_text(json.dumps({"RELIANCE": "NSE_EQ|INE002A01018"}))
    s = upstox.UpstoxSource(token="TEST")
    s.limiter = upstox.RateLimiter(limits=((1, 10_000),))
    calls = []

    def fake_get(url, timeout=30):
        calls.append(url)
        if "/intraday/" in url:
            return FakeResp({"status": "success", "data": {"candles": []}})
        to_date = date.fromisoformat(url.split("/")[-2])
        return FakeResp({"status": "success", "data": {"candles": _candles(to_date)}})

    s.session.get = fake_get
    s.calls = calls
    return s


def test_url_format_auth_and_disk_cache(src):
    assert src.session.headers["Authorization"] == "Bearer TEST"
    out = src.download(["RELIANCE.NS", "UNKNOWN.NS"], "40d", "5m")
    assert "RELIANCE.NS" in out and "UNKNOWN.NS" not in out
    df = out["RELIANCE.NS"]
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert df.index.is_monotonic_increasing and str(df.index.tz) == "Asia/Kolkata"
    hist = [u for u in src.calls if "/intraday/" not in u]
    assert all("NSE_EQ%7CINE002A01018/minutes/5/" in u for u in hist)
    to_d, from_d = hist[0].split("/")[-2:]
    assert to_d >= from_d  # Upstox puts to_date before from_date
    n_first = len(src.calls)
    src._mem.clear()
    src.download(["RELIANCE.NS"], "40d", "5m")
    # finished months come from disk: only the current month + intraday are fetched again
    assert len(src.calls) - n_first <= 2


def test_resample_aligns_to_session_open():
    idx = pd.date_range("2026-11-27 09:15", "2026-11-27 15:25", freq="5min", tz=IST)
    df = pd.DataFrame({"open": 1.0, "high": 2.0, "low": 0.5, "close": np.arange(len(idx), dtype=float), "volume": 10.0}, index=idx)
    m15 = upstox.resample(df, "15min")
    h1 = upstox.resample(df, "1h")
    assert m15.index[0].strftime("%H:%M") == "09:15" and len(m15) == 25
    assert [t.strftime("%H:%M") for t in h1.index] == ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"]
    assert h1["volume"].iloc[0] == 120 and h1["close"].iloc[0] == 11  # 12 x 5m candles


def test_index_key_and_401(src):
    assert src._key("^NSEI") == "NSE_INDEX|Nifty 50"
    src.session.get = lambda url, timeout=30: FakeResp({}, 401)
    with pytest.raises(PermissionError):
        src._get("https://x")


def test_rate_limiter_spaces_calls():
    rl = upstox.RateLimiter(limits=((1, 2),))
    t0 = __import__("time").time()
    for _ in range(3):
        rl.wait()
    assert __import__("time").time() - t0 >= 0.9


def test_threshold_tuning_prefers_profitable_cut():
    from app.model import tune_threshold

    rng = np.random.default_rng(0)
    prob = rng.uniform(0.3, 0.7, 20_000)
    fwd = (prob - 0.5) * 0.004 + rng.normal(0, 0.002, prob.size)  # stronger calls = bigger edge
    t, rule, grid = tune_threshold(prob, fwd, "1h")
    assert 0.51 <= t <= 0.65 and grid and "net" in rule
