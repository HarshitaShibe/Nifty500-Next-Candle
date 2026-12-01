"""Live inference: scan the whole universe and explain single stocks."""
from __future__ import annotations

import math
import threading
import time
from datetime import datetime

import numpy as np
import pandas as pd

from pathlib import Path

from .config import (
    BUY_THRESHOLD, CLOSED_REFRESH_SECONDS, DB_PATH, INTERVALS, IST, MODELS_DIR, SELL_THRESHOLD, WARMUP_BARS,
)
from .data import CachedFetcher, drop_incomplete_bar, market_status, next_bar_window
from .features import apply_cross_section, build_features, cross_section
from .livelog import PredictionLog
from .technicals import trend_signals
from .model import TrainedModel, load_model
from .universe import from_yahoo, load_universe, to_yahoo


# Longest feature window is ~5 trading days of 5m candles (375) plus warm-up,
# so a live scan only needs this many recent candles per stock.
FEATURE_LOOKBACK = 450


def signal_of(p: float, buy: float = BUY_THRESHOLD, sell: float = SELL_THRESHOLD) -> str:
    return "BUY" if p >= buy else "SELL" if p <= sell else "NEUTRAL"


def thresholds(model) -> tuple[float, float]:
    """Per-timeframe thresholds tuned at training (older models fall back to 55/45)."""
    return getattr(model, "buy_threshold", BUY_THRESHOLD), getattr(model, "sell_threshold", SELL_THRESHOLD)


def _f(x) -> float | None:
    """JSON-safe float."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, 6)


class ModelRegistry:
    """Loads models from disk and hot-reloads them when retrained."""

    def __init__(self):
        self._models: dict[str, tuple[float, TrainedModel]] = {}
        self._lock = threading.Lock()

    def get(self, interval: str) -> TrainedModel | None:
        path = MODELS_DIR / f"model_{interval}.joblib"
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        with self._lock:
            hit = self._models.get(interval)
            if hit and hit[0] == mtime:
                return hit[1]
            model = load_model(interval)
            self._models[interval] = (mtime, model)
            return model

    def summary(self) -> dict:
        out = {}
        for iv in INTERVALS:
            m = self.get(iv)
            out[iv] = None if m is None else {
                "trained_at": m.trained_at, "trained_until": m.trained_until, "metrics": m.metrics,
            }
        return out

    def backtest(self, interval: str) -> dict | None:
        m = self.get(interval)
        if m is None:
            return None
        return {"interval": interval, "metrics": m.metrics, **getattr(m, "backtest", {})}


class Predictor:
    def __init__(
        self, fetcher: CachedFetcher | None = None, universe: str = "nifty500", log_path: Path | None = None,
    ):
        self.fetcher = fetcher or CachedFetcher()
        self.universe = load_universe(universe)
        self.meta = self.universe.set_index("symbol")[["name", "industry"]].to_dict("index")
        self.industry = {s: (m.get("industry") or "") for s, m in self.meta.items()}
        self.models = ModelRegistry()
        self.log = PredictionLog(log_path or DB_PATH)
        self._snapshots: dict[str, dict] = {}
        self._ctx: dict[str, dict | None] = {}  # latest cross-sectional context per timeframe
        self._refreshing: set[str] = set()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ core
    def _predict_symbol(self, sym: str, df: pd.DataFrame, market, interval: str, model: TrainedModel, now=None):
        """Single-stock prediction using the universe context from the latest scan."""
        df = drop_incomplete_bar(df, interval, now)
        if len(df) < WARMUP_BARS + 2:
            return None
        feats = build_features(df, interval, market)
        feats = apply_cross_section(feats, sym, self.industry.get(sym, ""), self._ctx.get(interval))
        prob, exp_ret = model.predict(feats)
        return df, feats, prob, exp_ret

    def _row(self, sym: str, df, prob, exp_ret, interval: str, th: tuple[float, float] = (BUY_THRESHOLD, SELL_THRESHOLD)) -> dict:
        p = float(prob[-1])
        last_t = df.index[-1]
        start, end = next_bar_window(last_t, interval)
        meta = self.meta.get(sym, {})
        return {
            "symbol": sym,
            "name": meta.get("name", sym),
            "industry": meta.get("industry", ""),
            "last_price": _f(df["close"].iloc[-1]),
            "bar_change_pct": _f((df["close"].iloc[-1] / df["close"].iloc[-2] - 1) * 100),
            "prob_up": _f(p),
            "signal": signal_of(p, *th),
            "confidence": _f(abs(p - 0.5) * 2),
            "expected_move_pct": _f(exp_ret[-1] * 100),
            "last_bar": last_t.isoformat(),
            "target_bar_start": start,
            "target_bar_end": end,
        }

    # ------------------------------------------------------------------ scan
    def compute_scan(self, interval: str, now=None) -> dict:
        model = self.models.get(interval)
        if model is None:
            raise RuntimeError(f"No model for {interval}. Run: python -m app.train --interval {interval}")
        t0 = time.time()
        tickers = [to_yahoo(s) for s in self.universe["symbol"]]
        bars, market = self.fetcher.get_with_market(tickers, interval)
        if not bars:
            self.fetcher._cache.clear()  # don't keep the empty result; try again next round
            raise RuntimeError(
                f"No {interval} data came back from {type(self.fetcher.source).__name__.replace('Source', '')}. "
                "The data provider may be rate-limiting this connection or the internet is down. "
                "The app retries automatically."
            )
        if market is not None:
            market = drop_incomplete_bar(market, interval, now)
        closed, feats = {}, {}
        for t, df in bars.items():
            try:
                d = drop_incomplete_bar(df, interval, now).iloc[-FEATURE_LOOKBACK:]
                if len(d) < WARMUP_BARS + 2:
                    continue
                sym = from_yahoo(t)
                closed[sym] = d
                feats[sym] = build_features(d, interval, market)
            except Exception as exc:  # noqa: BLE001
                print(f"[scan] {t}: {exc}")
        ctx = cross_section(feats, self.industry)
        self._ctx[interval] = ctx
        # only the latest closed candle of each stock is needed: predict all stocks in one call
        latest = {
            sym: apply_cross_section(f.iloc[-1:], sym, self.industry.get(sym, ""), ctx)
            for sym, f in feats.items()
        }
        rows = []
        if latest:
            syms = list(latest)
            X = pd.concat([latest[s] for s in syms])
            prob, er = model.predict(X)
            for i, sym in enumerate(syms):
                rows.append(self._row(sym, closed[sym], prob[i : i + 1], er[i : i + 1], interval, thresholds(model)))
        # "when to buy": moving-average crossovers confirmed by volume
        for row in rows:
            try:
                row["tech"] = trend_signals(closed[row["symbol"]])
            except Exception as exc:  # noqa: BLE001
                print(f"[technicals] {row['symbol']}: {exc}")
                row["tech"] = None
        rows.sort(key=lambda r: r["confidence"] or 0, reverse=True)
        try:  # live track record: score earlier calls, then store this round's calls
            self.log.resolve(interval, closed)
            self.log.record(interval, rows)
            live = self.log.stats(interval)
        except Exception as exc:  # noqa: BLE001
            print(f"[livelog] {exc}")
            live = None
        counts = {s: sum(r["signal"] == s for r in rows) for s in ("BUY", "SELL", "NEUTRAL")}
        return {
            "interval": interval,
            "status": "ready",
            "updated_at": datetime.now(IST).isoformat(timespec="seconds"),
            "compute_seconds": round(time.time() - t0, 1),
            "market": market_status(now),
            "universe_size": len(self.universe),
            "n_predicted": len(rows),
            "counts": counts,
            "model": {
                "trained_until": model.trained_until,
                "metrics": model.metrics,
                "buy_threshold": thresholds(model)[0],
                "sell_threshold": thresholds(model)[1],
            },
            "live": live,
            "rows": rows,
        }

    def _refresh(self, interval: str):
        try:
            snap = self.compute_scan(interval)
        except Exception as exc:  # noqa: BLE001
            snap = {
                "interval": interval, "status": "error", "error": str(exc), "rows": [],
                "failed_at": datetime.now(IST).isoformat(timespec="seconds"),
            }
        with self._lock:
            self._snapshots[interval] = snap
            self._refreshing.discard(interval)

    def warm_up(self, order: list[str]) -> None:
        """Compute the first scan for each timeframe one after another (server start)."""
        for iv in order:
            with self._lock:
                if iv in self._refreshing or iv in self._snapshots:
                    continue
                self._refreshing.add(iv)
            self._refresh(iv)

    def _is_stale(self, interval: str) -> bool:
        """Caller must hold self._lock."""
        snap = self._snapshots.get(interval)
        if snap is not None and snap.get("status") == "error" and snap.get("failed_at"):
            # back off for 2 minutes after a failure so a rate-limited provider can recover
            age = (datetime.now(IST) - datetime.fromisoformat(snap["failed_at"])).total_seconds()
            return age > 120
        if snap is None or snap.get("status") == "error" or not snap.get("updated_at"):
            return True
        age = (datetime.now(IST) - datetime.fromisoformat(snap["updated_at"])).total_seconds()
        limit = INTERVALS[interval].refresh_seconds if market_status()["open"] else CLOSED_REFRESH_SECONDS
        return age > limit

    def run_forever(self, order: list[str], poll_seconds: int = 10) -> None:
        """Background scheduler: keeps every timeframe fresh (and the live log growing)
        even when nobody has the dashboard open."""
        while True:
            for iv in order:
                with self._lock:
                    if iv in self._refreshing or not self._is_stale(iv):
                        continue
                    self._refreshing.add(iv)
                self._refresh(iv)
            time.sleep(poll_seconds)

    def live_stats(self, interval: str) -> dict:
        return self.log.stats(interval, recent=40)

    def get_scan(self, interval: str) -> dict:
        """Return the latest snapshot, kicking off a background refresh when stale."""
        with self._lock:
            snap = self._snapshots.get(interval)
            stale = self._is_stale(interval)
            if stale and interval not in self._refreshing:
                self._refreshing.add(interval)
                threading.Thread(target=self._refresh, args=(interval,), daemon=True).start()
            refreshing = interval in self._refreshing
        if snap is None:
            return {"interval": interval, "status": "loading", "rows": [], "refreshing": True}
        return {**snap, "refreshing": refreshing}

    # ---------------------------------------------------------------- detail
    def explain(self, symbol: str, history: int = 30) -> dict:
        """Multi-timeframe prediction, readable indicator snapshot and track record."""
        symbol = symbol.upper()
        ticker = to_yahoo(symbol)
        frames = {}
        for iv in INTERVALS:
            model = self.models.get(iv)
            if model is None:
                frames[iv] = {"available": False, "reason": "model not trained"}
                continue
            bars, market = self.fetcher.get_with_market([ticker], iv)
            df = bars.get(ticker)
            if df is None:
                frames[iv] = {"available": False, "reason": "no data"}
                continue
            if market is not None:
                market = drop_incomplete_bar(market, iv)
            res = self._predict_symbol(symbol, df, market, iv, model)
            if res is None:
                frames[iv] = {"available": False, "reason": "not enough bars"}
                continue
            d, feats, prob, er = res
            row = self._row(symbol, d, prob, er, iv, thresholds(model))
            frames[iv] = {
                "available": True,
                **row,
                "readings": _readings(feats.iloc[-1]),
                "track_record": _track_record(d, prob, model.trained_until, history, thresholds(model)),
                "model_accuracy": _f(model.metrics.get("accuracy")),
                "model_signal_accuracy": _f(model.metrics.get("signal_accuracy")),
            }
        live = [f for f in frames.values() if f.get("available")]
        votes = {s: sum(f["signal"] == s for f in live) for s in ("BUY", "SELL", "NEUTRAL")}
        avg_p = float(np.mean([f["prob_up"] for f in live])) if live else None
        meta = self.meta.get(symbol, {})
        return {
            "symbol": symbol,
            "name": meta.get("name", symbol),
            "industry": meta.get("industry", ""),
            "market": market_status(),
            "timeframes": frames,
            "consensus": {
                "votes": votes,
                "avg_prob_up": _f(avg_p),
                "signal": signal_of(avg_p) if avg_p is not None else None,
            },
        }


def _readings(row: pd.Series) -> list[dict]:
    """Translate indicators into plain language so nobody has to read a chart."""
    out = []
    rsi = row.get("rsi_14")
    if pd.notna(rsi):
        r = rsi * 100
        tone = "overbought" if r > 70 else "oversold" if r < 30 else "bullish momentum" if r > 55 else "bearish momentum" if r < 45 else "neutral"
        out.append({"label": "RSI (14)", "value": f"{r:.0f}", "note": tone})
    d20 = row.get("dist_sma20")
    if pd.notna(d20):
        out.append({"label": "vs 20-bar average", "value": f"{d20 * 100:+.2f}%", "note": "above trend" if d20 > 0 else "below trend"})
    mh = row.get("macd_hist")
    if pd.notna(mh):
        out.append({"label": "MACD histogram", "value": f"{mh * 1e4:+.1f} bps", "note": "momentum rising" if mh > 0 else "momentum falling"})
    bb = row.get("bb_pctb")
    if pd.notna(bb):
        note = "near upper band" if bb > 0.8 else "near lower band" if bb < 0.2 else "mid band"
        out.append({"label": "Bollinger %B", "value": f"{bb:.2f}", "note": note})
    vz = row.get("vol_z")
    if pd.notna(vz):
        out.append({"label": "Volume", "value": f"{vz:+.1f}σ", "note": "unusually high" if vz > 1.5 else "unusually low" if vz < -1.5 else "normal"})
    atr = row.get("atr_pct")
    if pd.notna(atr):
        out.append({"label": "Volatility (ATR)", "value": f"{atr * 100:.2f}%", "note": "typical bar range"})
    body = row.get("body")
    if pd.notna(body):
        note = "strong bullish candle" if body > 0.6 else "strong bearish candle" if body < -0.6 else "indecisive candle"
        out.append({"label": "Last candle", "value": f"{body:+.2f}", "note": note})
    rel = row.get("rel_ret_5")
    if pd.notna(rel):
        out.append({"label": "vs Nifty (5 bars)", "value": f"{rel * 100:+.2f}%", "note": "outperforming" if rel > 0 else "underperforming"})
    d1 = row.get("htf_ret_1d")
    if pd.notna(d1):
        out.append({"label": "1-day trend", "value": f"{d1 * 100:+.2f}%", "note": "higher timeframe up" if d1 > 0 else "higher timeframe down"})
    vw = row.get("vwap_dist")
    if pd.notna(vw):
        out.append({"label": "vs today's VWAP", "value": f"{vw * 100:+.2f}%", "note": "buyers in control" if vw > 0 else "sellers in control"})
    br = row.get("breadth_up")
    if pd.notna(br):
        note = "broad rally" if br > 0.65 else "broad sell-off" if br < 0.35 else "mixed market"
        out.append({"label": "Market breadth", "value": f"{br * 100:.0f}% up", "note": note})
    rs = row.get("rel_sector_5")
    if pd.notna(rs):
        out.append({"label": "vs its sector (5 bars)", "value": f"{rs * 100:+.2f}%", "note": "sector leader" if rs > 0 else "sector laggard"})
    return out


def _track_record(
    df: pd.DataFrame, prob: np.ndarray, trained_until: str, n: int,
    th: tuple[float, float] = (BUY_THRESHOLD, SELL_THRESHOLD),
) -> dict:
    """How past predictions on this stock turned out. Only bars after training count
    toward the score, so the number shown is genuinely out-of-sample."""
    close = df["close"].to_numpy()
    fwd = np.append(close[1:] / close[:-1] - 1, np.nan)
    cut = pd.Timestamp(trained_until) if trained_until else None
    items = []
    start = max(0, len(df) - 1 - n)
    for i in range(start, len(df) - 1):
        p = float(prob[i])
        sig = signal_of(p, *th)
        actual_up = bool(fwd[i] > 0)
        flat_bar = bool(fwd[i] == 0)  # unchanged close: neither right nor wrong
        hit = None if sig == "NEUTRAL" or flat_bar else (sig == "BUY") == actual_up
        ts = df.index[i]
        items.append({
            "time": ts.isoformat(),
            "prob_up": _f(p),
            "signal": sig,
            "actual_move_pct": _f(fwd[i] * 100),
            "hit": hit,
            "in_sample": bool(cut is not None and ts <= cut),
        })
    oos = [x for x in items if not x["in_sample"] and x["hit"] is not None]
    return {
        "items": items,
        "oos_signals": len(oos),
        "oos_hits": sum(x["hit"] for x in oos),
        "oos_hit_rate": _f(sum(x["hit"] for x in oos) / len(oos)) if oos else None,
    }
