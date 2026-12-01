"""Offline end-to-end tests. A synthetic data source stands in for Yahoo Finance,
so these run without internet. Synthetic prices carry a weak mean-reversion
effect, so a working pipeline should beat 50% accuracy on them."""
from __future__ import annotations

from datetime import datetime, time as dtime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import config, model as model_mod, predictor as pred_mod
from app.config import IST
from app.data import CachedFetcher, drop_incomplete_bar, next_bar_window

SYMS = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ITC", "SBIN"]


def _sessions(days: int, freq_min: int, end: pd.Timestamp) -> pd.DatetimeIndex:
    bdays = pd.bdate_range(end=end.normalize().tz_localize(None), periods=days)
    out = []
    for d in bdays:
        t = pd.Timestamp(datetime.combine(d.date(), dtime(9, 15)), tz=IST)
        close = t.normalize() + pd.Timedelta(hours=15, minutes=30)
        while t < close:
            out.append(t)
            t += pd.Timedelta(minutes=freq_min)
    return pd.DatetimeIndex(out)


def _series(idx: pd.DatetimeIndex, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = len(idx)
    r = np.zeros(n)
    eps = rng.standard_normal(n) * 0.002
    for i in range(1, n):
        r[i] = -0.25 * r[i - 1] + eps[i]  # mean reversion -> learnable
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(rng.standard_normal(n)) * 0.001)
    lo = np.minimum(o, c) * (1 - np.abs(rng.standard_normal(n)) * 0.001)
    v = rng.integers(1_000, 50_000, n).astype(float)
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=idx)


class SyntheticSource:
    END = pd.Timestamp("2026-11-27 15:30", tz=IST)  # a Friday

    def download(self, tickers, period, interval):
        spec = config.INTERVALS[interval]
        days = 40 if spec.intraday else 400
        if spec.intraday:
            idx = _sessions(days, 60 if interval == "1h" else spec.minutes, self.END)
        else:
            idx = pd.DatetimeIndex(
                [pd.Timestamp(d, tz=IST) for d in pd.bdate_range(end="2026-11-27", periods=days)]
            )
        return {t: _series(idx, abs(hash((t, interval))) % 2**32) for t in tickers}


@pytest.fixture()
def tmp_models(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(model_mod, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(pred_mod, "MODELS_DIR", tmp_path)
    return tmp_path


INDUSTRY = {s: ("IT" if i % 2 else "Banks") for i, s in enumerate(SYMS)}


def _train_all(fetcher):
    for iv in config.INTERVALS:
        bars, mkt = fetcher.get_with_market([f"{s}.NS" for s in SYMS], iv, period="x")
        m = model_mod.train(bars, iv, mkt, INDUSTRY)
        m.save()
        yield iv, m


def test_training_beats_coin_flip_on_learnable_data(tmp_models):
    fetcher = CachedFetcher(SyntheticSource())
    for iv, m in _train_all(fetcher):
        assert m.metrics["n_test"] > 100
        assert m.metrics["accuracy"] > 0.52, (iv, m.metrics)
        assert (tmp_models / f"model_{iv}.joblib").exists()
        assert "rank_spread_bps" in m.metrics and "accuracy_big_moves" in m.metrics
        assert 0.5 < m.buy_threshold <= 0.65 and abs(m.buy_threshold + m.sell_threshold - 1) < 1e-9
        cal = m.metrics["calibration"]
        assert len(cal["bins"]) == 10 and 0 <= cal["mean_gap"] < 0.5 and cal["brier"] < 0.3
        wf = m.metrics.get("walk_forward", [])
        assert wf, iv  # synthetic data is long enough for several periods
        assert all(f["n_calls"] >= 0 and f["start"] < f["end"] for f in wf)
        # periods must not overlap and must move forward in time
        assert all(a["end"] <= b["start"] for a, b in zip(wf, wf[1:]))
        strategies = m.backtest["strategies"]
        assert {"model_long_short_net", "buy_and_hold", "rank_top_vs_bottom_net"} <= set(strategies)
        assert strategies["model_long_short_net"]["curve"]


def test_incomplete_bar_is_dropped():
    idx = _sessions(1, 5, pd.Timestamp("2026-11-27 15:30", tz=IST))
    df = _series(idx, 1)
    now = pd.Timestamp("2026-11-27 10:02", tz=IST).to_pydatetime()
    trimmed = drop_incomplete_bar(df[df.index <= "2026-11-27 10:00+05:30"], "5m", now)
    assert trimmed.index[-1] == pd.Timestamp("2026-11-27 09:55", tz=IST)


def test_next_bar_rolls_to_next_session():
    start, _ = next_bar_window(pd.Timestamp("2026-11-27 15:25", tz=IST), "5m")
    assert start.startswith("2026-11-30T09:15")  # Friday -> Monday


def test_live_log_records_then_resolves(tmp_path):
    from app.livelog import PredictionLog

    log = PredictionLog(tmp_path / "p.db")
    idx = pd.date_range("2026-11-27 09:15", periods=3, freq="5min", tz=IST)
    df = pd.DataFrame({"close": [100.0, 101.0, 100.5]}, index=idx)
    row = {"symbol": "TCS", "last_bar": idx[0].isoformat(), "target_bar_start": idx[1].isoformat(),
           "last_price": 100.0, "prob_up": 0.6, "signal": "BUY", "expected_move_pct": 0.01}
    log.record("5m", [row])
    log.record("5m", [row])  # duplicate is ignored
    assert log.resolve("5m", {"TCS": df.iloc[:1]}) == 0  # predicted candle not closed yet
    assert log.resolve("5m", {"TCS": df}) == 1
    st = log.stats("5m")
    assert st["all_time"]["calls"] == 1 and st["all_time"]["hits"] == 1
    assert st["recent"][0]["hit"] is True


def test_api_end_to_end(tmp_models, monkeypatch):
    from app import main, universe

    fetcher = CachedFetcher(SyntheticSource())
    list(_train_all(fetcher))
    monkeypatch.setattr(
        universe, "load_universe",
        lambda name="nifty500": pd.DataFrame({"symbol": SYMS, "name": SYMS, "industry": "Test"}),
    )
    monkeypatch.setattr(pred_mod, "load_universe", universe.load_universe)
    monkeypatch.setattr(
        universe, "load_universe",
        lambda name="nifty500": pd.DataFrame(
            {"symbol": SYMS, "name": SYMS, "industry": [INDUSTRY[s] for s in SYMS]}
        ),
    )
    monkeypatch.setattr(pred_mod, "load_universe", universe.load_universe)
    p = pred_mod.Predictor(fetcher=fetcher, log_path=tmp_models / "pred.db")
    main.set_predictor(p)
    client = TestClient(main.app)

    assert client.get("/api/health").json()["ok"]
    models = client.get("/api/models").json()
    assert all(models[iv] for iv in config.INTERVALS)

    snap = p.compute_scan("5m")
    assert snap["n_predicted"] == len(SYMS)
    row = snap["rows"][0]
    assert row["signal"] in {"BUY", "SELL", "NEUTRAL"} and 0 <= row["prob_up"] <= 1

    assert snap["live"]["all_time"]["calls"] == 0  # nothing resolved on the first scan
    bt = client.get("/api/backtest?interval=1h").json()
    assert bt["strategies"]["buy_and_hold"]["summary"]["n_bars"] > 0
    assert client.get("/api/live?interval=5m").json()["interval"] == "5m"

    r = client.get("/api/stock/RELIANCE").json()
    assert set(r["timeframes"]) == set(config.INTERVALS)
    tf = r["timeframes"]["15m"]
    assert tf["available"] and tf["readings"] and tf["track_record"]["items"]
    assert client.get("/api/stock/NOTREAL").status_code == 404
