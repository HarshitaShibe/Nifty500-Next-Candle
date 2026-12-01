"""Nifty 500 symbol universe.

The official constituent list is downloaded from NSE / niftyindices and cached in
backend/data/nifty500.csv. If neither source is reachable, a bundled Nifty 50
list is used so the app still works.

    python -m app.universe --refresh     # re-download the Nifty 500 list
"""
from __future__ import annotations

import argparse
import io

import pandas as pd
import requests

from .config import DATA_DIR

CACHE_FILE = DATA_DIR / "nifty500.csv"
SOURCES = [
    "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/csv,*/*",
}

# Fallback when the official list cannot be downloaded.
NIFTY50_FALLBACK = [
    ("ADANIENT", "Adani Enterprises", "Metals & Mining"),
    ("ADANIPORTS", "Adani Ports & SEZ", "Services"),
    ("APOLLOHOSP", "Apollo Hospitals", "Healthcare"),
    ("ASIANPAINT", "Asian Paints", "Consumer Durables"),
    ("AXISBANK", "Axis Bank", "Financial Services"),
    ("BAJAJ-AUTO", "Bajaj Auto", "Automobile"),
    ("BAJFINANCE", "Bajaj Finance", "Financial Services"),
    ("BAJAJFINSV", "Bajaj Finserv", "Financial Services"),
    ("BEL", "Bharat Electronics", "Capital Goods"),
    ("BHARTIARTL", "Bharti Airtel", "Telecommunication"),
    ("CIPLA", "Cipla", "Healthcare"),
    ("COALINDIA", "Coal India", "Oil Gas & Fuels"),
    ("DRREDDY", "Dr. Reddy's Laboratories", "Healthcare"),
    ("EICHERMOT", "Eicher Motors", "Automobile"),
    ("ETERNAL", "Eternal", "Consumer Services"),
    ("GRASIM", "Grasim Industries", "Construction Materials"),
    ("HCLTECH", "HCL Technologies", "Information Technology"),
    ("HDFCBANK", "HDFC Bank", "Financial Services"),
    ("HDFCLIFE", "HDFC Life Insurance", "Financial Services"),
    ("HINDALCO", "Hindalco Industries", "Metals & Mining"),
    ("HINDUNILVR", "Hindustan Unilever", "FMCG"),
    ("ICICIBANK", "ICICI Bank", "Financial Services"),
    ("INDIGO", "InterGlobe Aviation", "Services"),
    ("INFY", "Infosys", "Information Technology"),
    ("ITC", "ITC", "FMCG"),
    ("JIOFIN", "Jio Financial Services", "Financial Services"),
    ("JSWSTEEL", "JSW Steel", "Metals & Mining"),
    ("KOTAKBANK", "Kotak Mahindra Bank", "Financial Services"),
    ("LT", "Larsen & Toubro", "Construction"),
    ("M&M", "Mahindra & Mahindra", "Automobile"),
    ("MARUTI", "Maruti Suzuki", "Automobile"),
    ("MAXHEALTH", "Max Healthcare", "Healthcare"),
    ("NESTLEIND", "Nestle India", "FMCG"),
    ("NTPC", "NTPC", "Power"),
    ("ONGC", "ONGC", "Oil Gas & Fuels"),
    ("POWERGRID", "Power Grid Corporation", "Power"),
    ("RELIANCE", "Reliance Industries", "Oil Gas & Fuels"),
    ("SBILIFE", "SBI Life Insurance", "Financial Services"),
    ("SBIN", "State Bank of India", "Financial Services"),
    ("SHRIRAMFIN", "Shriram Finance", "Financial Services"),
    ("SUNPHARMA", "Sun Pharmaceutical", "Healthcare"),
    ("TATACONSUM", "Tata Consumer Products", "FMCG"),
    ("TATASTEEL", "Tata Steel", "Metals & Mining"),
    ("TCS", "Tata Consultancy Services", "Information Technology"),
    ("TECHM", "Tech Mahindra", "Information Technology"),
    ("TITAN", "Titan Company", "Consumer Durables"),
    ("TMPV", "Tata Motors Passenger Vehicles", "Automobile"),
    ("TRENT", "Trent", "Consumer Services"),
    ("ULTRACEMCO", "UltraTech Cement", "Construction Materials"),
    ("WIPRO", "Wipro", "Information Technology"),
]


def _fallback() -> pd.DataFrame:
    return pd.DataFrame(NIFTY50_FALLBACK, columns=["symbol", "name", "industry"])


def refresh_universe(timeout: int = 15) -> pd.DataFrame | None:
    """Download the official Nifty 500 list and cache it. Returns None on failure."""
    for url in SOURCES:
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout)
            r.raise_for_status()
            raw = pd.read_csv(io.StringIO(r.text))
            df = raw.rename(
                columns={"Symbol": "symbol", "Company Name": "name", "Industry": "industry"}
            )[["symbol", "name", "industry"]]
            df["symbol"] = df["symbol"].str.strip()
            if len(df) >= 400:
                df.to_csv(CACHE_FILE, index=False)
                return df
        except Exception as exc:  # noqa: BLE001 - try next source
            print(f"[universe] {url} failed: {exc}")
    return None


def load_universe(name: str = "nifty500") -> pd.DataFrame:
    """Return DataFrame[symbol, name, industry] for 'nifty500' or 'nifty50'."""
    if name == "nifty50":
        return _fallback()
    if CACHE_FILE.exists():
        return pd.read_csv(CACHE_FILE)
    df = refresh_universe()
    if df is not None:
        return df
    print("[universe] Using bundled Nifty 50 fallback list")
    return _fallback()


def to_yahoo(symbol: str) -> str:
    return f"{symbol}.NS"


def from_yahoo(ticker: str) -> str:
    return ticker[:-3] if ticker.endswith(".NS") else ticker


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--refresh", action="store_true")
    a = p.parse_args()
    out = refresh_universe() if a.refresh else load_universe()
    print("failed" if out is None else f"{len(out)} symbols")
