"""Live prediction log (SQLite).

Every scan records each stock's prediction for the candle that is forming. Once that
candle has closed, a later scan fills in what actually happened. This gives a genuine
live track record: predictions are stored before the outcome exists.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import IST

SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
    interval     TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    last_bar     TEXT NOT NULL,   -- last closed candle the prediction was made from
    target_start TEXT NOT NULL,   -- candle being predicted
    created_at   TEXT NOT NULL,
    last_close   REAL,
    prob_up      REAL,
    signal       TEXT,
    vs_market    REAL,
    actual_ret   REAL,            -- filled in once the candle closes
    hit          INTEGER,         -- 1 right, 0 wrong, NULL for FLAT calls / unchanged close
    resolved_at  TEXT,
    PRIMARY KEY (interval, symbol, last_bar)
);
CREATE INDEX IF NOT EXISTS idx_pred_open ON predictions(interval, resolved_at);
CREATE INDEX IF NOT EXISTS idx_pred_target ON predictions(interval, target_start);
"""


class PredictionLog:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()

    def record(self, interval: str, rows: list[dict]) -> None:
        now = datetime.now(IST).isoformat(timespec="seconds")
        vals = [
            (interval, r["symbol"], r["last_bar"], r["target_bar_start"], now, r["last_price"],
             r["prob_up"], r["signal"], r.get("expected_move_pct"))
            for r in rows
        ]
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR IGNORE INTO predictions (interval, symbol, last_bar, target_start, created_at,"
                " last_close, prob_up, signal, vs_market) VALUES (?,?,?,?,?,?,?,?,?)",
                vals,
            )

    def resolve(self, interval: str, closed_bars: dict[str, pd.DataFrame]) -> int:
        """Fill in outcomes for predictions whose candle has now closed."""
        with self._lock:
            open_rows = self._db.execute(
                "SELECT symbol, last_bar, last_close, signal FROM predictions"
                " WHERE interval=? AND resolved_at IS NULL",
                (interval,),
            ).fetchall()
        updates = []
        now = datetime.now(IST).isoformat(timespec="seconds")
        for sym, last_bar, last_close, signal in open_rows:
            df = closed_bars.get(sym)
            if df is None or not last_close:
                continue
            ts = pd.Timestamp(last_bar)
            pos = df.index.searchsorted(ts)
            if pos >= len(df) or df.index[pos] != ts or pos + 1 >= len(df):
                continue  # predicted candle not closed yet
            ret = float(df["close"].iloc[pos + 1] / last_close - 1)
            hit = None if signal == "NEUTRAL" or ret == 0 else int((signal == "BUY") == (ret > 0))
            updates.append((ret, hit, now, interval, sym, last_bar))
        if updates:
            with self._lock, self._db:
                self._db.executemany(
                    "UPDATE predictions SET actual_ret=?, hit=?, resolved_at=?"
                    " WHERE interval=? AND symbol=? AND last_bar=?",
                    updates,
                )
        return len(updates)

    def _score(self, where: str, args: tuple) -> dict:
        with self._lock:
            calls, hits, pending, avg = self._db.execute(
                "SELECT"
                " SUM(CASE WHEN hit IS NOT NULL THEN 1 ELSE 0 END),"
                " SUM(CASE WHEN hit = 1 THEN 1 ELSE 0 END),"
                " SUM(CASE WHEN resolved_at IS NULL AND signal != 'NEUTRAL' THEN 1 ELSE 0 END),"
                " AVG(CASE WHEN hit IS NOT NULL THEN (CASE WHEN signal='BUY' THEN actual_ret ELSE -actual_ret END) END)"
                f" FROM predictions WHERE {where}",
                args,
            ).fetchone()
        calls, hits, pending = calls or 0, hits or 0, pending or 0
        return {
            "calls": calls,
            "hits": hits,
            "hit_rate": hits / calls if calls else None,
            "avg_return_bps": avg * 1e4 if avg is not None else None,
            "pending": pending,
        }

    def stats(self, interval: str, recent: int = 15) -> dict:
        today = datetime.now(IST).date().isoformat()
        with self._lock:
            first = self._db.execute(
                "SELECT MIN(created_at) FROM predictions WHERE interval=?", (interval,)
            ).fetchone()[0]
            rows = self._db.execute(
                "SELECT symbol, signal, prob_up, actual_ret, hit, target_start FROM predictions"
                " WHERE interval=? AND hit IS NOT NULL ORDER BY target_start DESC, prob_up DESC LIMIT ?",
                (interval, recent),
            ).fetchall()
        return {
            "interval": interval,
            "logging_since": first,
            "today": self._score("interval=? AND target_start LIKE ?", (interval, f"{today}%")),
            "all_time": self._score("interval=?", (interval,)),
            "recent": [
                {"symbol": s, "signal": sg, "prob_up": p, "actual_move_pct": (r or 0) * 100,
                 "hit": bool(h), "target_start": t}
                for s, sg, p, r, h, t in rows
            ],
        }
