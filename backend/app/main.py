"""FastAPI app.

    uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .config import (
    AUTO_RETRAIN, BASE_DIR, BUY_THRESHOLD, DATA_DIR, FUNDAMENTALS_AUTO, INTERVALS, IST, RETRAIN_AT, SELL_THRESHOLD,
    SHORT_CROSS_FRESH, LONG_CROSS_FRESH, VOLUME_CONFIRM,
)
from .fundamentals import FundamentalsStore
from .data import market_status
from .predictor import Predictor

app = FastAPI(title="Nifty 500 Live Predictor", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_methods=["GET"],
    allow_headers=["*"],
)

_predictor: Predictor | None = None
_fundamentals: FundamentalsStore | None = None


def predictor() -> Predictor:
    global _predictor
    if _predictor is None:
        _predictor = Predictor(universe=os.getenv("UNIVERSE", "nifty500"))
    return _predictor


def fundamentals() -> FundamentalsStore:
    global _fundamentals
    if _fundamentals is None:
        _fundamentals = FundamentalsStore(predictor().universe)
    return _fundamentals


def set_predictor(p: Predictor) -> None:
    """Used by tests to inject an offline data source."""
    global _predictor
    _predictor = p


@app.on_event("startup")
def _start_scheduler() -> None:
    """Pre-load all four timeframes, then keep them fresh in the background so
    switching tabs is instant and every live prediction gets logged."""
    if os.getenv("DISABLE_SCHEDULER") == "1":
        return
    order = ["15m", "5m", "1h", "1d"]
    threading.Thread(target=lambda: predictor().run_forever(order), daemon=True).start()
    if AUTO_RETRAIN:
        threading.Thread(target=_retrain_loop, daemon=True).start()
    if FUNDAMENTALS_AUTO:
        threading.Thread(target=lambda: fundamentals().refresh(), daemon=True).start()


RETRAIN_STATUS: dict = {"enabled": AUTO_RETRAIN, "at": RETRAIN_AT, "last_run": None, "ok": None, "running": False}


def run_retrain() -> None:
    """Retrain every timeframe in a separate process (keeps the API responsive and its
    memory low). The API hot-reloads the new models as soon as the files change."""
    RETRAIN_STATUS["running"] = True
    t0 = time.time()
    log = DATA_DIR / "retrain.log"
    cmd = [sys.executable, "-m", "app.train", "--universe", os.getenv("UNIVERSE", "nifty500")]
    with open(log, "w", encoding="utf-8") as fh:
        rc = subprocess.run(cmd, cwd=BASE_DIR, stdout=fh, stderr=subprocess.STDOUT).returncode
    RETRAIN_STATUS.update(
        running=False, ok=rc == 0, last_run=datetime.now(IST).isoformat(timespec="seconds"),
        minutes=round((time.time() - t0) / 60, 1), log=str(log),
    )


def _models_fresh(now: datetime) -> bool:
    from .config import MODELS_DIR

    close = now.replace(hour=15, minute=30, second=0, microsecond=0).timestamp()
    files = [MODELS_DIR / f"model_{iv}.joblib" for iv in INTERVALS]
    return all(f.exists() and f.stat().st_mtime >= close for f in files)


def _retrain_loop() -> None:
    """Retrain once per weekday after market close (RETRAIN_AT, IST)."""
    hh, mm = (int(x) for x in RETRAIN_AT.split(":"))
    done_for = None
    while True:
        now = datetime.now(IST)
        due = now.weekday() < 5 and (now.hour, now.minute) >= (hh, mm)
        if due and done_for != now.date():
            done_for = now.date()
            if _models_fresh(now):
                continue  # already trained after today's close (e.g. by hand)
            try:
                run_retrain()
            except Exception as exc:  # noqa: BLE001
                RETRAIN_STATUS.update(running=False, ok=False, error=str(exc))
        time.sleep(60)


def json_safe(obj):
    """Replace NaN/inf (not valid JSON) with null, recursively."""
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else obj
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    return obj


def _check_interval(interval: str) -> str:
    if interval not in INTERVALS:
        raise HTTPException(400, f"interval must be one of {list(INTERVALS)}")
    return interval


@app.get("/api/health")
def health():
    from .config import DATA_SOURCE

    return {"ok": True, "market": market_status(), "data_source": DATA_SOURCE, "retrain": RETRAIN_STATUS}


@app.get("/api/config")
def config():
    return {
        "intervals": list(INTERVALS),
        "refresh_seconds": {k: v.refresh_seconds for k, v in INTERVALS.items()},
        "buy_threshold": BUY_THRESHOLD,
        "sell_threshold": SELL_THRESHOLD,
        "screener": {"short_fresh": SHORT_CROSS_FRESH, "long_fresh": LONG_CROSS_FRESH, "volume_confirm": VOLUME_CONFIRM},
    }


@app.get("/api/universe")
def universe():
    u = predictor().universe
    return {"count": len(u), "symbols": u.to_dict("records")}


@app.get("/api/models")
def models():
    return json_safe(predictor().models.summary())


@app.get("/api/scan")
def scan(interval: str = Query("15m")):
    return json_safe(predictor().get_scan(_check_interval(interval)))


@app.get("/api/live")
def live(interval: str = Query("15m")):
    """Live track record: predictions logged before the candle closed, and how they turned out."""
    return json_safe(predictor().live_stats(_check_interval(interval)))


@app.get("/api/backtest")
def backtest(interval: str = Query("15m")):
    """Hold-out backtest (after trading costs) stored at training time."""
    bt = predictor().models.backtest(_check_interval(interval))
    if bt is None:
        raise HTTPException(404, f"No model for {interval}")
    return json_safe(bt)


@app.get("/api/fundamentals")
def fundamentals_list():
    """'What to buy': every stock's fundamental checks and score (fills in while fetching)."""
    f = fundamentals()
    return json_safe({**f.summary(), "rows": f.rows()})


@app.get("/api/fundamentals/{symbol}")
def fundamentals_one(symbol: str):
    d = fundamentals().detail(symbol.upper())
    if d is None:
        raise HTTPException(404, f"No fundamentals for {symbol} yet")
    return json_safe(d)


@app.get("/api/stock/{symbol}")
def stock(symbol: str, history: int = Query(30, ge=5, le=200)):
    p = predictor()
    if symbol.upper() not in p.meta:
        raise HTTPException(404, f"{symbol} is not in the universe")
    return json_safe(p.explain(symbol, history))
