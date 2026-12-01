"""Model training, evaluation, backtest and persistence (one pooled model per timeframe).

Two models per timeframe:
  * direction classifier  -> P(next candle closes higher), trained on meaningful
    moves only (|move| >= MOVE_K x ATR), since tiny moves are mostly noise
  * ranking regressor     -> next-candle return *relative to the average stock*,
    used to rank stocks against each other (top picks, "vs market")
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import accuracy_score, roc_auc_score

from .config import (
    BUY_THRESHOLD, COST_BPS, IST, MIN_SIGNAL_COVERAGE, MODELS_DIR, MOVE_K, SELL_THRESHOLD, THRESHOLD_GRID,
    WALK_FORWARD_FOLDS, WARMUP_BARS,
)
from .features import apply_cross_section, build_features, build_labels, cross_section, feature_columns
from .universe import from_yahoo


def make_dataset(
    bars: dict[str, pd.DataFrame],
    interval: str,
    market: pd.DataFrame | None,
    industry: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Stack features + labels for every symbol into one long frame."""
    industry = industry or {}
    cols = feature_columns(interval)
    per_symbol = {}
    for ticker, df in bars.items():
        if len(df) < WARMUP_BARS + 20:
            continue
        per_symbol[from_yahoo(ticker)] = (df, build_features(df, interval, market))
    if not per_symbol:
        raise ValueError("No usable data to build a dataset")

    ctx = cross_section({s: f for s, (_, f) in per_symbol.items()}, industry)
    frames = []
    for sym, (df, f) in per_symbol.items():
        f = apply_cross_section(f, sym, industry.get(sym, ""), ctx).reindex(columns=cols)
        part = pd.concat([f, build_labels(df)], axis=1).iloc[WARMUP_BARS:]
        part = part.dropna(subset=["target", "ret_1", "vol_20"])
        # drop bad ticks / unadjusted splits (a >20% move in one candle is almost never real)
        part = part[(part["ret_1"].abs() < 0.2) & (part["fwd_ret"].abs() < 0.2)]
        part["symbol"] = sym
        part["ts"] = part.index
        frames.append(part)
    data = pd.concat(frames, ignore_index=True).sort_values("ts", kind="stable")
    # return relative to the average stock at the same moment (ranking target)
    data["fwd_excess"] = data["fwd_ret"] - data.groupby("ts")["fwd_ret"].transform("mean")
    return data.reset_index(drop=True)


@dataclass
class TrainedModel:
    interval: str
    features: list[str]
    clf: HistGradientBoostingClassifier
    reg: HistGradientBoostingRegressor
    metrics: dict = field(default_factory=dict)
    trained_at: str = ""
    trained_until: str = ""  # last bar timestamp seen in training
    backtest: dict = field(default_factory=dict)
    buy_threshold: float = BUY_THRESHOLD    # tuned per timeframe at training time
    sell_threshold: float = SELL_THRESHOLD

    def predict(self, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        X = X.reindex(columns=self.features)
        return self.clf.predict_proba(X)[:, 1], self.reg.predict(X)

    def save(self) -> None:
        joblib.dump(self, MODELS_DIR / f"model_{self.interval}.joblib")
        meta = {
            "interval": self.interval,
            "trained_at": self.trained_at,
            "trained_until": self.trained_until,
            "metrics": self.metrics,
            "backtest_summary": {k: v["summary"] for k, v in self.backtest.get("strategies", {}).items()},
            "n_features": len(self.features),
        }
        (MODELS_DIR / f"model_{self.interval}.json").write_text(json.dumps(meta, indent=2))


def load_model(interval: str) -> TrainedModel | None:
    path = MODELS_DIR / f"model_{interval}.joblib"
    return joblib.load(path) if path.exists() else None


def _new_models(seed: int = 42):
    clf = HistGradientBoostingClassifier(
        max_iter=400, learning_rate=0.04, max_leaf_nodes=31, min_samples_leaf=200,
        l2_regularization=1.0, early_stopping=True, validation_fraction=0.1,
        n_iter_no_change=30, random_state=seed,
    )
    reg = HistGradientBoostingRegressor(
        loss="absolute_error", max_iter=300, learning_rate=0.04, max_leaf_nodes=31,
        min_samples_leaf=200, l2_regularization=1.0, early_stopping=True,
        validation_fraction=0.1, n_iter_no_change=30, random_state=seed,
    )
    return clf, reg


def _big_moves(df: pd.DataFrame) -> pd.Series:
    """Rows whose next move is meaningful relative to the stock's own volatility."""
    return df["fwd_ret"].abs() >= MOVE_K * df["atr_pct"].fillna(0)


def tune_threshold(prob: np.ndarray, fwd: np.ndarray, interval: str) -> tuple[float, str, list]:
    """Pick the UP/DOWN threshold t for one timeframe on a validation slice.
    Rule: the t with the highest net return per candle after costs; if no t is profitable
    after costs (common on 5m), the t with the highest call accuracy that still covers
    >= 15% of candles."""
    cost = COST_BPS[interval] / 1e4
    cands = []
    for t in THRESHOLD_GRID:
        side = np.where(prob >= t, 1, np.where(prob <= 1 - t, -1, 0))
        traded = side != 0
        cov = float(traded.mean())
        if cov < MIN_SIGNAL_COVERAGE:
            continue
        net = float((side[traded] * fwd[traded] - cost).sum() / len(prob))
        acc = float(((side[traded] > 0) == (fwd[traded] > 0)).mean())
        cands.append({"t": t, "net_bps_per_candle": net * 1e4, "accuracy": acc, "coverage": cov})
    if not cands:
        return BUY_THRESHOLD, "default (too few calls at every threshold)", []
    profitable = [c for c in cands if c["net_bps_per_candle"] > 0]
    if profitable:
        best = max(profitable, key=lambda c: c["net_bps_per_candle"])
        return best["t"], "highest net return after costs", cands
    wide = [c for c in cands if c["coverage"] >= 0.15] or cands
    best = max(wide, key=lambda c: c["accuracy"])
    return best["t"], "highest call accuracy (no threshold beat costs)", cands


def evaluate(
    prob: np.ndarray, y: np.ndarray, fwd: np.ndarray, buy: float = BUY_THRESHOLD, sell: float = SELL_THRESHOLD,
) -> dict:
    """Honest out-of-sample metrics on a chronological holdout."""
    pred = (prob > 0.5).astype(int)
    conf = (prob >= buy) | (prob <= sell)
    side = np.where(prob >= buy, 1, np.where(prob <= sell, -1, 0))
    trade_ret = side[conf] * fwd[conf]
    return {
        "n_test": int(len(y)),
        "accuracy": float(accuracy_score(y, pred)),
        "baseline_accuracy": float(max(y.mean(), 1 - y.mean())),
        "auc": float(roc_auc_score(y, prob)) if len(np.unique(y)) > 1 else float("nan"),
        "signal_coverage": float(conf.mean()),
        "signal_accuracy": float(accuracy_score(y[conf], pred[conf])) if conf.any() else float("nan"),
        "avg_signal_return_bps": float(trade_ret.mean() * 1e4) if conf.any() else float("nan"),
        "avg_abs_move_bps": float(np.abs(fwd).mean() * 1e4),
        "n_signals": int(conf.sum()),
    }


def _decile_masks(score: np.ndarray, ts: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """Top / bottom 10% of stocks by score at each timestamp (at least one stock each)."""
    s = pd.Series(score, index=ts.index)
    r = s.groupby(ts).rank(method="first")
    n = s.groupby(ts).transform("count")
    k = np.maximum(1, np.round(0.1 * n))
    return (r > n - k).to_numpy(), (r <= k).to_numpy()


def calibration(prob: np.ndarray, y: np.ndarray, bins: int = 10) -> dict:
    """Do the probabilities mean what they say? Groups predictions into equal-sized bins
    and compares the average predicted P(up) with how often the stock actually rose."""
    order = np.argsort(prob)
    rows = []
    for chunk in np.array_split(order, bins):
        if len(chunk) == 0:
            continue
        rows.append({
            "predicted": float(prob[chunk].mean()),
            "actual": float(y[chunk].mean()),
            "n": int(len(chunk)),
        })
    base = float(y.mean())
    brier = float(np.mean((prob - y) ** 2))
    brier_base = float(np.mean((base - y) ** 2))
    # average gap between what was predicted and what happened, weighted by bin size
    gap = float(sum(abs(r["predicted"] - r["actual"]) * r["n"] for r in rows) / max(1, sum(r["n"] for r in rows)))
    return {"bins": rows, "brier": brier, "brier_baseline": brier_base, "mean_gap": gap}


def walk_forward(data: pd.DataFrame, feats: list[str], interval: str, folds: int = WALK_FORWARD_FOLDS) -> list[dict]:
    """Expanding-window test over several back-to-back periods. For each period the model is
    trained only on what came before it, its UP/DOWN threshold is tuned on the last 15% of that
    training window, and it is then scored on the period it has never seen."""
    if folds <= 0:
        return []
    edges = data["ts"].quantile(np.linspace(0, 1, folds + 2)).to_list()
    cost = COST_BPS[interval] / 1e4
    out = []
    for k in range(1, folds + 1):
        start, end = edges[k], edges[k + 1]
        past = data[data["ts"] < start]
        test = data[(data["ts"] >= start) & ((data["ts"] < end) | (k == folds))]
        if len(past) < 600 or len(test) < 200:  # too little to train or score meaningfully
            continue
        vcut = past["ts"].quantile(0.85)
        fit, val = past[past["ts"] < vcut], past[past["ts"] >= vcut]
        fit_big = fit[_big_moves(fit)]
        # early periods may not have enough history for long-lookback features (e.g. the
        # 52-week range); train each period only on features that actually vary in it
        cols = [c for c in feats if fit_big[c].nunique(dropna=True) > 1]
        try:
            clf, _ = _new_models()
            clf.fit(fit_big[cols], fit_big["target"].astype(int))
        except Exception as exc:  # noqa: BLE001 - one bad period must not stop training
            print(f"[walk-forward] period {k} skipped: {exc}")
            continue
        t, _, _ = tune_threshold(clf.predict_proba(val[cols])[:, 1], val["fwd_ret"].to_numpy(), interval)
        prob = clf.predict_proba(test[cols])[:, 1]
        y, fwd = test["target"].astype(int).to_numpy(), test["fwd_ret"].to_numpy()
        m = evaluate(prob, y, fwd, t, 1 - t)
        side = np.where(prob >= t, 1, np.where(prob <= 1 - t, -1, 0))
        traded = side != 0
        out.append({
            "fold": k,
            "start": str(start),
            "end": str(test["ts"].max()),
            "threshold": t,
            "n_test": m["n_test"],
            "n_calls": m["n_signals"],
            "accuracy": m["accuracy"],
            "signal_accuracy": m["signal_accuracy"],
            "baseline_accuracy": m["baseline_accuracy"],
            "auc": m["auc"],
            "coverage": m["signal_coverage"],
            "net_bps_per_call": float((side[traded] * fwd[traded] - cost).mean() * 1e4) if traded.any() else float("nan"),
        })
    return out


def _curve_summary(r: pd.Series, bars_per_year: float) -> dict:
    eq = r.cumsum()
    dd = eq - eq.cummax()
    return {
        "total_return_pct": float(eq.iloc[-1] * 100) if len(eq) else 0.0,
        "avg_per_bar_bps": float(r.mean() * 1e4) if len(r) else 0.0,
        "win_rate": float((r > 0).mean()) if len(r) else 0.0,
        "max_drawdown_pct": float(dd.min() * 100) if len(dd) else 0.0,
        "sharpe": float(r.mean() / r.std() * np.sqrt(bars_per_year)) if len(r) > 1 and r.std() > 0 else 0.0,
        "n_bars": int(len(r)),
    }


def backtest(
    te: pd.DataFrame, prob: np.ndarray, score: np.ndarray, interval: str,
    buy: float = BUY_THRESHOLD, sell: float = SELL_THRESHOLD,
) -> dict:
    """Bar-by-bar portfolio returns on the holdout period, before and after costs.
    Positions are opened at a candle's close and closed at the next candle's close."""
    cost = COST_BPS[interval] / 1e4
    d = te[["ts", "fwd_ret"]].copy()
    d["side"] = np.where(prob >= buy, 1, np.where(prob <= sell, -1, 0))
    d["pnl"] = d["side"] * d["fwd_ret"]
    is_top, is_bot = _decile_masks(score, d["ts"])
    g = d.groupby("ts")

    traded = d[d["side"] != 0].groupby("ts")["pnl"].mean()
    longs = d[d["side"] == 1].groupby("ts")["fwd_ret"].mean()
    top = d[is_top].groupby("ts")["fwd_ret"].mean()
    bot = d[is_bot].groupby("ts")["fwd_ret"].mean()
    idx = g.size().index
    series = {
        "model_long_short_gross": traded.reindex(idx).fillna(0),
        "model_long_short_net": (traded - cost).reindex(idx).fillna(0),
        "model_long_only_net": (longs - cost).reindex(idx).fillna(0),
        "rank_top_vs_bottom_net": ((top - bot) / 2 - cost).reindex(idx).fillna(0),
        "buy_and_hold": g["fwd_ret"].mean().reindex(idx).fillna(0),
    }
    labels = {
        "model_long_short_gross": "Model UP/DOWN calls (before costs)",
        "model_long_short_net": "Model UP/DOWN calls (after costs)",
        "model_long_only_net": "Model UP calls only (after costs)",
        "rank_top_vs_bottom_net": "Top 10% vs bottom 10% ranking (after costs)",
        "buy_and_hold": "Buy & hold, equal weight (no costs)",
    }
    bars_per_year = {"5m": 75 * 250, "15m": 25 * 250, "1h": 7 * 250, "1d": 250}[interval]
    step = max(1, len(idx) // 300)  # keep the curve light for the UI
    out = {}
    for k, r in series.items():
        eq = r.cumsum() * 100
        out[k] = {
            "label": labels[k],
            "summary": _curve_summary(r, bars_per_year),
            "curve": [[str(t), round(float(v), 4)] for t, v in eq.iloc[::step].items()],
        }
    return {"cost_bps": COST_BPS[interval], "start": str(idx.min()), "end": str(idx.max()), "strategies": out}


def train(
    bars: dict[str, pd.DataFrame],
    interval: str,
    market: pd.DataFrame | None = None,
    industry: dict[str, str] | None = None,
    test_frac: float = 0.2,
    refit: bool = True,
) -> TrainedModel:
    data = make_dataset(bars, interval, market, industry)
    feats = feature_columns(interval)

    # chronological split on timestamp: no future data leaks into training
    cutoff = data["ts"].quantile(1 - test_frac)
    tr, te = data[data["ts"] < cutoff], data[data["ts"] >= cutoff]

    # 1) tune this timeframe's UP/DOWN threshold on the last 15% of the TRAINING period
    #    (the test period stays untouched, so test metrics remain honest)
    vcut = tr["ts"].quantile(0.85)
    fit, val = tr[tr["ts"] < vcut], tr[tr["ts"] >= vcut]
    clf_v, _ = _new_models()
    fit_big = fit[_big_moves(fit)]
    clf_v.fit(fit_big[feats], fit_big["target"].astype(int))
    t, rule, grid = tune_threshold(clf_v.predict_proba(val[feats])[:, 1], val["fwd_ret"].to_numpy(), interval)
    buy, sell = t, round(1 - t, 4)

    # 2) train on the whole training period, evaluate on the untouched test period
    tr_big = tr[_big_moves(tr)]
    clf, reg = _new_models()
    clf.fit(tr_big[feats], tr_big["target"].astype(int))
    reg.fit(tr[feats], tr["fwd_excess"])

    # evaluated on ALL non-flat test candles, not just big moves, so numbers stay honest
    prob = clf.predict_proba(te[feats])[:, 1]
    score = reg.predict(te[feats])
    y, fwd = te["target"].astype(int).to_numpy(), te["fwd_ret"].to_numpy()
    metrics = evaluate(prob, y, fwd, buy, sell)
    metrics.update(buy_threshold=buy, sell_threshold=sell, threshold_rule=rule, threshold_grid=grid)
    metrics["calibration"] = calibration(prob, y)
    big = _big_moves(te).to_numpy()
    metrics["accuracy_big_moves"] = float(accuracy_score(y[big], (prob[big] > 0.5).astype(int))) if big.any() else float("nan")
    bt = backtest(te, prob, score, interval, buy, sell)
    # top-decile minus bottom-decile next-candle return, averaged over time (before costs)
    is_top, is_bot = _decile_masks(score, te["ts"])
    spread = (
        te[is_top].groupby("ts")["fwd_ret"].mean() - te[is_bot].groupby("ts")["fwd_ret"].mean()
    ).dropna()
    metrics["rank_spread_bps"] = float(spread.mean() * 1e4) if len(spread) else float("nan")
    metrics.update(
        n_train=int(len(tr)), n_train_big_moves=int(len(tr_big)), n_symbols=int(data["symbol"].nunique()),
        test_start=str(cutoff), test_end=str(data["ts"].max()),
    )
    wf = walk_forward(data, feats, interval)
    if wf:
        metrics["walk_forward"] = wf
        metrics["walk_forward_beats_baseline"] = int(sum(f["signal_accuracy"] > f["baseline_accuracy"] for f in wf))
    p_corr = te[feats].corrwith(pd.Series(prob, index=te.index)).abs().sort_values(ascending=False)
    metrics["top_features"] = [str(c) for c in p_corr.head(10).index]

    if refit:  # final model uses all data; metrics above remain holdout-based
        clf, reg = _new_models()
        big_all = data[_big_moves(data)]
        clf.fit(big_all[feats], big_all["target"].astype(int))
        reg.fit(data[feats], data["fwd_excess"])

    return TrainedModel(
        interval=interval, features=feats, clf=clf, reg=reg, metrics=metrics,
        trained_at=datetime.now(IST).isoformat(timespec="seconds"),
        trained_until=str(data["ts"].max()), backtest=bt, buy_threshold=buy, sell_threshold=sell,
    )
