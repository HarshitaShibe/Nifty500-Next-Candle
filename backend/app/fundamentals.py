"""'What to buy': fundamental quality checks at a glance, for every stock.

Source: Yahoo Finance via yfinance (annual income statement, balance sheet, cash flow,
and key ratios / ownership). Results are cached in backend/data/fundamentals.json and
refreshed weekly. Fetching is slow on purpose (one stock at a time, with back-off) so it
never gets the connection rate-limited.

    python -m app.fundamentals            # fetch / refresh everything now
    python -m app.fundamentals RELIANCE   # one stock, printed

Checks (thresholds in config.FUND_RULES):
  a) Profitability & capital efficiency: ROE, ROCE, operating + net margin every year
  b) Growth: revenue CAGR, EPS CAGR
  c) Balance sheet & cash flow: operating cash flow, debt-to-equity, interest cover, FCF
  d) Valuation & ownership: P/E, PEG, promoter/insider holding, institutional holding
Banks and NBFCs ("Financial Services") skip ROCE, margins, D/E, interest cover and FCF:
those ratios are not meaningful for lenders.
"""
from __future__ import annotations

import json
import math
import sys
import threading
import time
from datetime import datetime

import pandas as pd

from .config import FUND_RULES, FUNDAMENTALS_FILE, FUNDAMENTALS_MAX_AGE_DAYS, IST
from .universe import load_universe, to_yahoo

FINANCIAL = {"Financial Services"}

CHECKS = [
    # key, group, label
    ("roe", "a", "Return on equity"),
    ("roce", "a", "Return on capital employed"),
    ("margins", "a", "Operating and net margins, every year"),
    ("revenue_cagr", "b", "Revenue growth (CAGR)"),
    ("eps_cagr", "b", "EPS growth (CAGR)"),
    ("ocf", "c", "Operating cash flow, every year"),
    ("de", "c", "Debt to equity"),
    ("icr", "c", "Interest coverage"),
    ("fcf", "c", "Free cash flow, latest year"),
    ("pe", "d", "P/E"),
    ("peg", "d", "PEG"),
    ("promoter", "d", "Promoter / insider holding"),
    ("institutions", "d", "Institutional holding"),
]
GROUPS = {
    "a": "Profitability and capital efficiency",
    "b": "Revenue and earnings growth",
    "c": "Balance sheet and cash flow",
    "d": "Valuation and ownership",
}


def _f(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else x


def _row(df: pd.DataFrame | None, *names: str) -> pd.Series:
    """First matching statement line, oldest year first, without gaps."""
    if df is None or df.empty:
        return pd.Series(dtype=float)
    for n in names:
        if n in df.index:
            s = pd.to_numeric(df.loc[n], errors="coerce").dropna()
            return s.sort_index()
    return pd.Series(dtype=float)


def _cagr(s: pd.Series) -> float | None:
    if len(s) < 2 or s.iloc[0] <= 0 or s.iloc[-1] <= 0:
        return None
    years = max(1.0, (s.index[-1] - s.index[0]).days / 365.25)
    return (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1


def _years(s: pd.Series, scale: float = 1.0) -> list[dict]:
    return [{"year": int(pd.Timestamp(i).year), "value": round(float(v) * scale, 2)} for i, v in s.items()]


# --------------------------------------------------------------------------- fetch
def fetch_raw(symbol: str) -> dict:
    """Download and compute the raw numbers for one NSE symbol."""
    import yfinance as yf

    from .data import _YF_LOCK

    t = yf.Ticker(to_yahoo(symbol))
    with _YF_LOCK:
        info = t.info or {}
    with _YF_LOCK:
        inc = t.income_stmt
    with _YF_LOCK:
        bs = t.balance_sheet
    with _YF_LOCK:
        cf = t.cashflow

    revenue = _row(inc, "Total Revenue", "Operating Revenue")
    op_inc = _row(inc, "Operating Income", "EBIT")
    net_inc = _row(inc, "Net Income", "Net Income Common Stockholders")
    ebit = _row(inc, "EBIT", "Operating Income")
    interest = _row(inc, "Interest Expense", "Interest Expense Non Operating")
    eps = _row(inc, "Diluted EPS", "Basic EPS")
    assets = _row(bs, "Total Assets")
    cur_liab = _row(bs, "Current Liabilities")
    equity = _row(bs, "Stockholders Equity", "Common Stock Equity")
    debt = _row(bs, "Total Debt")
    ocf = _row(cf, "Operating Cash Flow")
    fcf = _row(cf, "Free Cash Flow")

    op_margin = (op_inc / revenue).dropna() if len(revenue) else pd.Series(dtype=float)
    net_margin = (net_inc / revenue).dropna() if len(revenue) else pd.Series(dtype=float)
    cap_employed = (assets - cur_liab).dropna()
    roce = _f(ebit.iloc[-1] / cap_employed.reindex(ebit.index).iloc[-1]) if len(ebit) and len(cap_employed) else None
    roe = _f(info.get("returnOnEquity"))
    if roe is None and len(net_inc) and len(equity):
        roe = _f(net_inc.iloc[-1] / equity.reindex(net_inc.index).iloc[-1])
    de = _f(info.get("debtToEquity"))
    de = de / 100 if de is not None else (_f(debt.iloc[-1] / equity.iloc[-1]) if len(debt) and len(equity) else None)
    icr = None
    if len(ebit) and len(interest):
        last_int = abs(interest.reindex(ebit.index).iloc[-1]) if ebit.index[-1] in interest.index else None
        icr = _f(ebit.iloc[-1] / last_int) if last_int else None
    pe = _f(info.get("trailingPE"))
    eps_cagr = _cagr(eps)
    peg = _f(info.get("trailingPegRatio")) or _f(info.get("pegRatio"))
    if peg is None and pe and eps_cagr and eps_cagr > 0:
        peg = pe / (eps_cagr * 100)

    return {
        "symbol": symbol,
        "fetched_at": datetime.now(IST).isoformat(timespec="seconds"),
        "years": len(revenue),
        "market_cap_cr": round(_f(info.get("marketCap")) / 1e7, 0) if _f(info.get("marketCap")) else None,
        "roe": roe,
        "roce": roce,
        "op_margin": _years(op_margin, 100),
        "net_margin": _years(net_margin, 100),
        "revenue_cagr": _cagr(revenue),
        "revenue": _years(revenue, 1e-7),  # ₹ crore
        "eps_cagr": eps_cagr,
        "eps": _years(eps),
        "ocf": _years(ocf, 1e-7),
        "fcf": _years(fcf, 1e-7),
        "de": de,
        "icr": icr,
        "pe": pe,
        "peg": peg,
        "promoter": _f(info.get("heldPercentInsiders")),
        "institutions": _f(info.get("heldPercentInstitutions")),
    }


# --------------------------------------------------------------------------- checks
def evaluate(raw: dict, industry: str = "") -> dict:
    """Pass / fail / not applicable for every check, plus an overall score."""
    R = FUND_RULES
    fin = industry in FINANCIAL
    checks: dict[str, dict] = {}

    def put(key, value, ok, rule, applicable=True):
        if not applicable:
            checks[key] = {"value": value, "pass": None, "rule": "not meaningful for lenders"}
        elif ok is None:
            checks[key] = {"value": value, "pass": None, "rule": rule + " (no data)"}
        else:
            checks[key] = {"value": value, "pass": bool(ok), "rule": rule}

    pct = lambda x: None if x is None else round(x * 100, 1)  # noqa: E731
    roe, roce = pct(raw.get("roe")), pct(raw.get("roce"))
    put("roe", roe, None if roe is None else roe > R["roe_min"], f"above {R['roe_min']:.0f}%")
    put("roce", roce, None if roce is None else roce > R["roce_min"], f"above {R['roce_min']:.0f}%", not fin)

    opm = [y["value"] for y in raw.get("op_margin", [])]
    npm = [y["value"] for y in raw.get("net_margin", [])]
    m_ok = None if not opm or not npm else (min(opm) >= R["op_margin_min"] and min(npm) > 0)
    m_val = None if not opm else f"{min(opm):.1f}% to {max(opm):.1f}% operating"
    put("margins", m_val, m_ok, f"operating ≥ {R['op_margin_min']:.0f}% and net > 0 in all {len(opm)} years", not fin)

    rc, ec = pct(raw.get("revenue_cagr")), pct(raw.get("eps_cagr"))
    put("revenue_cagr", rc, None if rc is None else rc >= R["revenue_cagr_min"], f"at least {R['revenue_cagr_min']:.0f}% a year")
    put("eps_cagr", ec, None if ec is None else ec >= R["eps_cagr_min"], f"at least {R['eps_cagr_min']:.0f}% a year")

    ocf = [y["value"] for y in raw.get("ocf", [])]
    put("ocf", f"{sum(v > 0 for v in ocf)} of {len(ocf)} years positive" if ocf else None,
        None if not ocf else all(v > 0 for v in ocf), "positive every year", not fin)
    de = raw.get("de")
    put("de", None if de is None else round(de, 2), None if de is None else de < R["de_max"], f"below {R['de_max']:.1f}", not fin)
    icr = raw.get("icr")
    put("icr", None if icr is None else round(icr, 1), None if icr is None else icr > R["icr_min"], f"above {R['icr_min']:.0f}x", not fin)
    fcf = raw.get("fcf") or []
    put("fcf", fcf[-1]["value"] if fcf else None, None if not fcf else fcf[-1]["value"] > 0, "positive (₹ crore)", not fin)

    pe, peg = raw.get("pe"), raw.get("peg")
    put("pe", None if pe is None else round(pe, 1), None if pe is None else 0 < pe < R["pe_max"], f"between 0 and {R['pe_max']:.0f}")
    put("peg", None if peg is None else round(peg, 2), None if peg is None else 0 < peg < R["peg_max"], f"below {R['peg_max']}")
    pr, ins = pct(raw.get("promoter")), pct(raw.get("institutions"))
    put("promoter", pr, None if pr is None else pr >= R["promoter_min"], f"at least {R['promoter_min']:.0f}%")
    put("institutions", ins, None if ins is None else ins >= R["institutions_min"], f"at least {R['institutions_min']:.0f}%")

    judged = [c for c in checks.values() if c["pass"] is not None]
    passed = sum(c["pass"] for c in judged)
    score = passed / len(judged) if judged else None
    grade = None if score is None else "A" if score >= 0.8 else "B" if score >= 0.6 else "C" if score >= 0.4 else "D"
    groups = {}
    for key, g, _ in CHECKS:
        c = checks[key]
        if c["pass"] is not None:
            groups.setdefault(g, [0, 0])
            groups[g][0] += c["pass"]
            groups[g][1] += 1
    return {"checks": checks, "passed": passed, "judged": len(judged), "score": score, "grade": grade,
            "groups": {g: {"passed": p, "judged": n} for g, (p, n) in groups.items()}}


# --------------------------------------------------------------------------- store
class FundamentalsStore:
    """Cached fundamentals for the whole universe, refreshed slowly in the background."""

    def __init__(self, universe: pd.DataFrame):
        self.universe = universe
        self.meta = universe.set_index("symbol")[["name", "industry"]].to_dict("index")
        self.raw: dict[str, dict] = {}
        self.status = {"running": False, "done": 0, "total": len(universe), "errors": 0, "started_at": None}
        self._lock = threading.Lock()
        if FUNDAMENTALS_FILE.exists():
            try:
                self.raw = json.loads(FUNDAMENTALS_FILE.read_text()).get("stocks", {})
            except Exception:  # noqa: BLE001
                self.raw = {}

    def _stale(self, sym: str) -> bool:
        r = self.raw.get(sym)
        if not r or not r.get("fetched_at"):
            return True
        age = (datetime.now(IST) - datetime.fromisoformat(r["fetched_at"])).days
        return age >= FUNDAMENTALS_MAX_AGE_DAYS

    def _save(self) -> None:
        with self._lock:
            data = {"saved_at": datetime.now(IST).isoformat(timespec="seconds"), "stocks": self.raw}
        tmp = FUNDAMENTALS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(FUNDAMENTALS_FILE)

    def refresh(self, pause: float = 0.6) -> None:
        """Fetch every stale stock, one at a time, saving progress as it goes."""
        if self.status["running"]:
            return
        todo = [s for s in self.universe["symbol"] if self._stale(s)]
        self.status.update(running=True, done=self.status["total"] - len(todo), errors=0,
                           started_at=datetime.now(IST).isoformat(timespec="seconds"))
        backoff = 0
        try:
            for i, sym in enumerate(todo):
                for attempt in range(3):
                    try:
                        raw = fetch_raw(sym)
                        with self._lock:
                            self.raw[sym] = raw
                        backoff = 0
                        break
                    except Exception as exc:  # noqa: BLE001
                        msg = str(exc).lower()
                        if "rate" in msg or "too many" in msg or "429" in msg:
                            backoff = min(300, (backoff or 30) * 2)  # rate-limited: wait it out
                            print(f"[fundamentals] rate-limited, waiting {backoff}s")
                            time.sleep(backoff)
                        elif attempt == 2:
                            self.status["errors"] += 1
                            print(f"[fundamentals] {sym}: {exc}")
                self.status["done"] += 1
                if i % 20 == 19:
                    self._save()
                time.sleep(pause)
        finally:
            self._save()
            self.status["running"] = False

    def rows(self) -> list[dict]:
        out = []
        with self._lock:
            items = list(self.raw.items())
        for sym, raw in items:
            meta = self.meta.get(sym, {})
            ev = evaluate(raw, meta.get("industry") or "")
            out.append({
                "symbol": sym,
                "name": meta.get("name", sym),
                "industry": meta.get("industry", ""),
                "market_cap_cr": raw.get("market_cap_cr"),
                "years": raw.get("years"),
                "fetched_at": raw.get("fetched_at"),
                **ev,
            })
        out.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -(r["passed"] or 0)))
        return out

    def detail(self, sym: str) -> dict | None:
        raw = self.raw.get(sym)
        if raw is None:
            return None
        meta = self.meta.get(sym, {})
        return {**raw, **meta, **evaluate(raw, meta.get("industry") or "")}

    def summary(self) -> dict:
        return {
            "status": self.status,
            "rules": FUND_RULES,
            "checks": [{"key": k, "group": g, "label": lbl} for k, g, lbl in CHECKS],
            "groups": GROUPS,
        }


if __name__ == "__main__":
    uni = load_universe()
    if len(sys.argv) > 1:
        sym = sys.argv[1].upper()
        raw = fetch_raw(sym)
        ind = uni.set_index("symbol").get("industry", pd.Series()).get(sym, "")
        print(json.dumps({**raw, **evaluate(raw, ind)}, indent=2, default=str))
    else:
        store = FundamentalsStore(uni)
        print(f"{sum(store._stale(s) for s in uni['symbol'])} of {len(uni)} stocks need fetching…")
        store.refresh()
        print(f"done, {store.status['errors']} errors; saved to {FUNDAMENTALS_FILE}")
