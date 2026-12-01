"""Central configuration: timeframes, data windows, thresholds and paths."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent

# Settings and secrets (e.g. UPSTOX_ACCESS_TOKEN) can live in backend/.env
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:  # python-dotenv is optional
    pass
MODELS_DIR = BASE_DIR / "models"
DATA_DIR = BASE_DIR / "data"
MODELS_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

IST = ZoneInfo("Asia/Kolkata")
MARKET_INDEX = "^NSEI"  # Nifty 50 index, used as market-context feature


@dataclass(frozen=True)
class IntervalSpec:
    name: str            # yfinance interval string
    minutes: int         # bar length in minutes (1 day = 375 trading minutes)
    train_period: str    # how much history to pull for training (yfinance limits)
    live_period: str     # how much history to pull for live inference
    refresh_seconds: int # how often the live scanner refreshes
    intraday: bool


# yfinance limits: 5m/15m -> last 60 days, 1h -> last 730 days, 1d -> unlimited
# live_period is long enough for the multi-day context features (5-day trend etc.)
INTERVALS: dict[str, IntervalSpec] = {
    "5m": IntervalSpec("5m", 5, "60d", "15d", 60, True),
    "15m": IntervalSpec("15m", 15, "60d", "20d", 120, True),
    "1h": IntervalSpec("1h", 60, "730d", "90d", 300, True),
    "1d": IntervalSpec("1d", 375, "10y", "2y", 900, False),
}

# bars in one trading session (09:15-15:30) and in one hour, per timeframe
BARS_PER_DAY = {"5m": 75, "15m": 25, "1h": 7, "1d": 1}
BARS_PER_HOUR = {"5m": 12, "15m": 4, "1h": 1, "1d": 1}

# Train the direction model only on moves bigger than MOVE_K x ATR: tiny moves are noise
MOVE_K = 0.25

# Round-trip trading cost per position used in the backtest (basis points).
# Intraday equity ~5 bps (brokerage + STT on sell + charges); delivery ~20 bps (STT both sides).
COST_BPS = {"5m": 5.0, "15m": 5.0, "1h": 5.0, "1d": 20.0}

# Off-market-hours refresh interval for the background scanner (seconds)
CLOSED_REFRESH_SECONDS = 900

# SQLite file that logs every live prediction and its outcome
DB_PATH = DATA_DIR / "predictions.db"

# ---- data sources -------------------------------------------------------------
# Live scanning source: "yahoo" (default, all 500 stocks) or "upstox". Upstox allows
# ~500 requests/minute (one request per stock), so for live use pair it with UNIVERSE=nifty50.
DATA_SOURCE = os.getenv("DATA_SOURCE", "yahoo").lower()
# Training source: "upstox" gives far more 5m/15m history than Yahoo (60 days)
TRAIN_SOURCE = os.getenv("TRAIN_SOURCE", "yahoo").lower()
# Timeframes that come from Upstox when TRAIN_SOURCE=upstox (others keep using Yahoo,
# which already has 2 years of 1h and 10 years of daily candles)
UPSTOX_INTERVALS = [x.strip() for x in os.getenv("UPSTOX_INTERVALS", "5m,15m").split(",") if x.strip()]
# How much history to pull from Upstox for training (5m candles exist from Jan 2022).
# First download takes a while (rate limits); afterwards finished months come from the disk cache.
UPSTOX_TRAIN_PERIOD = {
    "5m": os.getenv("UPSTOX_PERIOD_5M", "120d"),
    "15m": os.getenv("UPSTOX_PERIOD_15M", "120d"),  # same 5m download as above, so no extra requests
    "1h": os.getenv("UPSTOX_PERIOD_1H", "365d"),
    "1d": "10y",
}

# ---- automatic retraining -------------------------------------------------------
AUTO_RETRAIN = os.getenv("AUTO_RETRAIN", "1") == "1"
RETRAIN_AT = os.getenv("RETRAIN_AT", "16:15")  # IST, weekdays, after market close

# ---- signal thresholds ----------------------------------------------------------
# Candidate thresholds tried for each timeframe during training (UP if P(up) >= t,
# DOWN if P(up) <= 1 - t). The best one on a validation slice is stored with the model.
THRESHOLD_GRID = [0.51, 0.52, 0.53, 0.54, 0.55, 0.56, 0.57, 0.58, 0.6, 0.62, 0.65]
MIN_SIGNAL_COVERAGE = 0.05  # a threshold must still produce calls on >= 5% of candles

# ---- "when to buy": moving-average crossovers --------------------------------
# A crossover counts as fresh if it happened within this many candles
SHORT_CROSS_FRESH = int(os.getenv("SHORT_CROSS_FRESH", "3"))   # SMA 5 / SMA 20
LONG_CROSS_FRESH = int(os.getenv("LONG_CROSS_FRESH", "10"))    # SMA 50 / SMA 200
# Volume confirmation: crossover candle volume >= this x the previous 20-candle average
VOLUME_CONFIRM = float(os.getenv("VOLUME_CONFIRM", "1.5"))

# ---- "what to buy": fundamental checks --------------------------------------------
FUNDAMENTALS_FILE = DATA_DIR / "fundamentals.json"
FUNDAMENTALS_MAX_AGE_DAYS = 7      # results change quarterly; refresh weekly
FUNDAMENTALS_AUTO = os.getenv("FUNDAMENTALS_AUTO", "1") == "1"  # fetch in the background on startup
FUND_RULES = {
    "roe_min": float(os.getenv("FUND_ROE_MIN", "15")),            # %
    "roce_min": float(os.getenv("FUND_ROCE_MIN", "15")),          # %
    "op_margin_min": float(os.getenv("FUND_OPM_MIN", "10")),      # % every year
    "revenue_cagr_min": float(os.getenv("FUND_REV_CAGR_MIN", "10")),  # %
    "eps_cagr_min": float(os.getenv("FUND_EPS_CAGR_MIN", "10")),  # %
    "de_max": float(os.getenv("FUND_DE_MAX", "1.0")),             # x
    "icr_min": float(os.getenv("FUND_ICR_MIN", "3")),             # x
    "pe_max": float(os.getenv("FUND_PE_MAX", "40")),
    "peg_max": float(os.getenv("FUND_PEG_MAX", "1.5")),
    "promoter_min": float(os.getenv("FUND_PROMOTER_MIN", "50")),  # %
    "institutions_min": float(os.getenv("FUND_INST_MIN", "10")),  # %
}

# ---- validation ---------------------------------------------------------------
# Walk-forward test: the timeline is cut into WALK_FORWARD_FOLDS + 1 equal slices; each
# slice after the first is predicted by a model trained only on the slices before it.
# Set to 0 to skip (faster training, e.g. while experimenting).
WALK_FORWARD_FOLDS = int(os.getenv("WALK_FORWARD_FOLDS", "5"))

# Signal thresholds on P(next bar closes higher)
BUY_THRESHOLD = 0.55
SELL_THRESHOLD = 0.45

# Bars of history needed before features are valid (longest rolling window + buffer)
WARMUP_BARS = 60

# Download batching for yfinance
DOWNLOAD_BATCH = 50
