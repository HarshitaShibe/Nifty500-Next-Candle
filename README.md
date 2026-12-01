# Nifty 500 Live Predictor

Predicts the **direction of the next candle** for all 500 stocks in the Nifty 500 on
**5-minute, 15-minute, 1-hour and 1-day** timeframes, live during market hours. You don't
need to look at a candlestick chart or an indicator: the models read them and the
dashboard tells you, per stock, whether the next candle is likely to close **up, down or
flat**, how confident the model is, and how its recent calls on that stock turned out.

**Stack:** Python · scikit-learn · FastAPI · React + TypeScript (Vite) · Yahoo Finance (NSE data)

---

## Features

- **Live scanner for the whole Nifty 500.** One table, sortable and filterable by signal and
  sector, refreshed automatically (every 1 min on 5m, 2 min on 15m, 5 min on 1h, 15 min on 1d).
- **Four timeframes:** 5m, 15m, 1h and 1d, each with its own model trained on all 500 stocks pooled.
- **Multi-timeframe consensus.** Click any stock to see all four predictions side by side
  and an overall verdict.
- **"What the model sees":** indicators translated into plain language (RSI, trend, MACD,
  Bollinger, volume, volatility, candle shape, strength vs Nifty), so there's no chart to read.
- **Honest track record.** Each stock shows its recent calls as hit/miss dots. Only bars after
  the training cut-off count toward the score.
- **Live-market aware.** Uses closed candles only, predicts the candle currently forming,
  and handles session boundaries (15:30 close → 09:15 next trading day).
- **Live track record.** Every prediction is saved to SQLite *before* its candle closes and
  scored afterwards, so the dashboard shows real live accuracy ("today: 312 calls, 55% right").
- **Backtest after costs.** Equity curves on the unseen hold-out period for the model's calls,
  the ranking strategy and buy & hold, before and after brokerage/STT costs.
- **Top picks, watchlist and alerts.** Top 5 bullish/bearish stocks, a starred watchlist pinned to
  the top, and browser notifications for strong calls or watchlist signals.
- **Always running.** A background scheduler keeps all four timeframes fresh (and the live log
  growing) even when nobody has the dashboard open.
- **Official NSE data via Upstox.** Optional broker data source: 5-minute candles back to 2022
  instead of Yahoo's 60 days, cached on disk and rate-limited automatically.
- **Retrains itself every day.** After market close (16:15 IST by default) all models are retrained
  on the latest data in the background; the API picks up the new models automatically.
- **Thresholds tuned per timeframe.** Each timeframe gets its own UP/DOWN cut-off, chosen on a
  validation slice for the best return after costs.
- **Dark and light themes.**

## Architecture

```mermaid
flowchart LR
    NSE[(NSE list<br/>Nifty 500)] --> U[universe.py]
    Y[(Yahoo Finance<br/>yfinance)] --> D[data.py<br/>batch download + TTL cache]
    U --> D
    D --> F[features.py<br/>40+ scale-free features]
    F --> T[train.py / model.py<br/>pooled HistGradientBoosting<br/>per timeframe]
    T --> M[(models/*.joblib)]
    M --> P[predictor.py<br/>live scan + explain]
    D --> P
    P --> A[FastAPI<br/>/api/scan, /api/stock]
    A --> W[React + TS dashboard]
```

## How the prediction works

| Step | What happens |
|---|---|
| **Target** | `1` if the next candle closes above the current close, else `0` (unchanged closes are left out). The direction model trains only on **meaningful moves** (≥ 0.25 × ATR), because tiny moves are mostly noise; it is still evaluated on every candle. |
| **Ranking** | A second model predicts each stock's next-candle return **relative to the average stock**, which ranks stocks against each other ("vs market", top picks, top-vs-bottom 10% strategy). |
| **Features** | Returns over 1–20 bars, volatility-scaled returns, distance from SMA20/50, MACD, RSI(7/14), Bollinger %B and width, stochastic, ATR%, candle body/wick ratios, gaps, volume z-score and trend, time of day, day of week, and market context from the Nifty 50 index (index returns, relative strength, rolling beta).<br>**Higher-timeframe context:** 1-hour, 1-day and 5-day trend behind each intraday candle, plus today's session (return since open, position in today's range, gap, distance from VWAP); 60-day trend and 52-week range for daily candles.<br>**Market-wide context:** breadth (share of the 500 stocks rising), average move and dispersion across all stocks, the stock's sector strength and its rank vs every other stock at that moment.<br>All features are ratios, ranks or z-scores, so one model per timeframe can learn from all 500 stocks at once. |
| **Model** | `HistGradientBoostingClassifier` (direction) + `HistGradientBoostingRegressor` (expected move), with early stopping and L2 regularisation. |
| **Validation** | **Chronological** hold-out: the last 20% of time is never seen during training. Reported: accuracy vs majority-class baseline, AUC, accuracy on BUY/SELL signals only, signal coverage and average return per signal. The final model is then refit on all data. |
| **Signals** | P(up) ≥ t → **UP**, P(up) ≤ 1 − t → **DOWN**, otherwise **FLAT** (no edge). **t is tuned per timeframe**: the last 15% of the training period is held back, and the t with the highest net return after costs is chosen (if no t beats costs, the most accurate t that still calls ≥ 15% of candles). The test period is never used for tuning. |
| **Live use** | A candle that is still forming is dropped, features are computed on closed candles, and the model predicts the forming candle. |

Data limits from Yahoo Finance: 5m and 15m bars go back 60 days, 1h bars 730 days, and 1d bars for years.

## Getting started

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# download the official Nifty 500 constituent list (falls back to Nifty 50 if NSE blocks it)
python -m app.universe --refresh

# quick first run: 50 stocks, all four timeframes (a few minutes)
python -m app.train --universe nifty50

# full run: all 500 stocks (takes longer, mostly downloading)
python -m app.train

# start the API
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev        # opens http://localhost:5173 (proxies /api to :8000)
```

The first scan for a timeframe takes a little while (it downloads bars for every stock).
After that it refreshes in the background.

### 3. Tests

```bash
cd backend
pytest -q
```

The tests run offline against a synthetic data source and cover the full path from
training to the scan and the API.

## Methodology: how the results are tested

A single good backtest can be luck. The model is checked in three independent ways, all of
them on data it has never seen and always in time order (no shuffling, no peeking).

1. **Walk-forward over five periods.** The timeline is cut into six equal slices. Each slice
   after the first is predicted by a model trained only on the slices before it, with its UP/DOWN
   cut-off tuned on the last 15% of that training window. This is exactly how the model runs
   live, repeated five times in different market conditions. The **Track record** page shows
   each period's call accuracy against guessing, and the return per call after costs.
2. **Calibration.** Predictions are grouped into ten equal bins and the average predicted
   chance of a rise is compared with how often stocks actually rose. If the model says 60%,
   about 60% should rise. Reported with the Brier score against always predicting the average.
3. **Live log.** Every UP or DOWN call is written to SQLite before its candle closes and scored
   afterwards (`backend/app/livelog.py`), so the live accuracy cannot be adjusted after the fact.

**What a good result looks like.** Next-candle direction is mostly noise. Professional
quantitative strategies run on edges of a few percentage points. A model whose calls are right
55–60% of the time against a ~52% baseline, consistently across periods and positive after
trading costs, has a real edge. A claim of 90% next-candle accuracy would point to a bug or to
future data leaking into the model.

**Where the edge could grow next.** More history from Upstox (years of 5-minute candles
instead of 60 days), order-book depth from Upstox's live feed, and news sentiment are the
most promising additions for the intraday timeframes.

Training with walk-forward takes a few times longer. To skip it while experimenting, set
`WALK_FORWARD_FOLDS=0` in `backend/.env`.

## Data sources

| | Yahoo Finance (default) | Upstox (optional) |
|---|---|---|
| Data | Unofficial (via `yfinance`) | Official NSE data through a broker API |
| 5m / 15m history | 60 days | Since January 2022 |
| Account needed | No | Free Upstox account + Analytics Token |
| Limits | Unpublished, may block | 50/s, 500/min, 2000/30 min (handled automatically) |
| Best for | Live scanning of all 500 stocks | Training data; live scanning of the Nifty 50 |

**Set up Upstox**
1. Open an Upstox account, open the Upstox Developer Apps page, go to the **Analytics** tab and generate an **Analytics Token** (read-only, valid 1 year; see the [Analytics Token docs](https://upstox.com/developer/api-documentation/analytics-token/)).
2. Copy `backend/.env.example` to `backend/.env`, paste the token into `UPSTOX_ACCESS_TOKEN` and set `TRAIN_SOURCE=upstox`.
3. Check the connection: `python -m app.upstox` (prints recent RELIANCE and Nifty 50 candles).
4. Train: `python -m app.train`. The first Upstox download takes a while because of the rate limits
   (about 45 minutes for 120 days of 5m candles for 500 stocks); finished months are cached in
   `backend/data/upstox_cache/`, so later runs only download the latest days.

Upstox prices are not adjusted for splits and bonuses; candles with a >20% one-candle move are
dropped from training for that reason.

## Automatic retraining

With `AUTO_RETRAIN=1` (default) the API retrains every weekday at `RETRAIN_AT` (16:15 IST) in a
separate process, writes the log to `backend/data/retrain.log`, and hot-reloads the new models.
It skips the run if the models were already trained after that day's close. Status is shown at
`GET /api/health`.

## API

| Endpoint | Description |
|---|---|
| `GET /api/health` | Health, market status, data source and auto-retrain status |
| `GET /api/config` | Timeframes, refresh rates, signal thresholds |
| `GET /api/universe` | The stock list |
| `GET /api/models` | Training date and hold-out metrics for every timeframe |
| `GET /api/scan?interval=5m\|15m\|1h\|1d` | Live predictions for the whole universe |
| `GET /api/stock/{SYMBOL}` | All four timeframes, readings, track record and consensus for one stock |
| `GET /api/live?interval=…` | Live track record: logged predictions and how they turned out |
| `GET /api/backtest?interval=…` | Hold-out backtest curves and summaries, before and after costs |

Interactive docs: `http://localhost:8000/docs`

## Results

Chronological hold-out (the most recent 20% of time, never seen in training), full Nifty 500,
Yahoo Finance data. Full details in `backend/models/model_<interval>.json` and the **Performance** tab.

| Timeframe | Stocks | Accuracy | Baseline | AUC | Right on UP/DOWN calls | Call coverage | UP/DOWN cut-off |
|---|---|---|---|---|---|---|---|
| 5m | 498 | 54.9% | 52.0% | 0.563 | 59.2% | 24% | 62% / 38% |
| 15m | 497 | 53.4% | 52.6% | 0.538 | 57.0% | 15% | 65% / 35% |
| 1h | 476 | 53.5% | 52.4% | 0.539 | 55.2% | 52% | 55% / 45% |
| 1d | 499 | 50.4% | 51.3% | 0.512 | 53.1% | 26% | 62% / 38% |

**Backtest of the model's UP/DOWN calls on the hold-out period** (equal weight, exit at the next close):

| Timeframe | Before costs | After costs | Buy & hold |
|---|---|---|---|
| 5m | +24.5% | −19.6% | −0.4% |
| 15m | +8.8% | −2.0% | −0.2% |
| 1h | +72.1% | **+24.7%** | +1.9% |
| 1d | +154.3% | **+82.1%** | +19.9% |

What this shows:
- The calls carry real signal on every timeframe (right 53–59% of the time on unseen data).
- On 5m and 15m the edge per trade (~3 bps) is smaller than trading costs (~5 bps), so they are
  useful as signals but not as a standalone strategy. 1h and 1d stay profitable after costs.
- 1d's overall accuracy is below its baseline; its value is in the confident calls only.
- One hold-out period is not proof. The live track record in the dashboard is the real test.

## Project structure

```
backend/
  app/
    config.py      timeframes, thresholds, paths
    universe.py    Nifty 500 list (NSE) with Nifty 50 fallback
    data.py        yfinance batch download, caching, live-candle handling
    features.py    feature engineering + labels
    model.py       dataset, chronological validation, ranking model, backtest, persistence
    train.py       training CLI
    predictor.py   live scan, background scheduler, per-stock explanation, track record
    livelog.py     SQLite log of live predictions and their outcomes
    upstox.py      Upstox data source (cached, rate-limited); run it to test the connection
    main.py        FastAPI routes
  tests/           offline end-to-end tests
  models/          trained models (committed so deployment works)
frontend/
  src/
    App.tsx, api.ts, types.ts, styles.css
    components/    Header, SummaryStrip, TopPicks, ScannerTable, StockPanel, PerformanceView
render.yaml        backend deployment (Render)
start.bat          one-click local start on Windows
```

## Deploy (live link)

**Backend on Render**
1. Push the repo to GitHub (the trained models in `backend/models/` are committed).
2. On [render.com](https://render.com): **New → Blueprint**, pick the repo. `render.yaml` sets everything up.
3. After the frontend is live, set the `CORS_ORIGINS` environment variable to the Vercel URL.

**Frontend on Vercel**
1. On [vercel.com](https://vercel.com): **Add New → Project**, pick the repo, set **Root Directory** to `frontend`.
2. Add the environment variable `VITE_API_BASE` = your Render URL (e.g. `https://nifty500-predictor-api.onrender.com`).
3. Deploy.

Notes: Render's free plan sleeps when idle and resets its disk on each deploy, so the live track
record starts fresh after a redeploy. Yahoo Finance may rate-limit cloud servers; for a demo,
running locally is the most reliable.

## Extending

- **Other brokers (Zerodha Kite, Angel One):** implement the `DataSource` protocol
  (`download(tickers, period, interval) -> {ticker: OHLCV DataFrame}`) like `upstox.py` does and
  add it to `make_source()` in `data.py`. Nothing else changes.
- **More timeframes:** add an entry to `INTERVALS` in `config.py` and retrain.
- **Smarter costs:** the backtest uses flat costs from `COST_BPS` in `config.py`; tune them to your broker.
- **Live streaming:** Upstox's WebSocket feed could replace polling for real-time candles.

## Disclaimer

This is a research and learning project. Predictions are statistical estimates, not
investment advice.

---

Designed & developed by [Harshita Shibe](https://www.linkedin.com/in/harshita-shibe-a53488327/)
