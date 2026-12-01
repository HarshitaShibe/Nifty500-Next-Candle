import { useMemo, useState } from "react";
import { fmt } from "../api";
import type { Interval, ScanRow, ScanSnapshot, TrendPair } from "../types";
import { Down, Search, Up } from "./icons";
import Pagination from "./Pagination";
import { GradeBadge, useFundamentals } from "./useFundamentals";

/* "When to buy": SMA 5/20 (short-term) and SMA 50/200 (long-term) crossovers on the chosen
   timeframe, counted only when the crossover candle's volume confirms it. */

type Show = "buy" | "sell" | "fresh" | "golden" | "all";
const PAGE = 25;
const NAME: Record<Interval, string> = { "5m": "5 minute", "15m": "15 minute", "1h": "1 hour", "1d": "daily" };

function TrendCell({ t, label }: { t: TrendPair; label: string }) {
  if (!t.trend) return <span className="faint">not enough history</span>;
  const c = t.cross;
  return (
    <span className="trend-cell">
      <span className={`signal ${t.trend === "up" ? "BUY" : "SELL"}`}>
        {t.trend === "up" ? <Up size={13} /> : <Down size={13} />}
        {t.trend === "up" ? "Up" : "Down"}
      </span>
      <small>
        {c
          ? `${label} crossed ${c.direction} ${c.bars_ago === 0 ? "on the last candle" : `${c.bars_ago} candle${c.bars_ago > 1 ? "s" : ""} ago`}`
          : `${label}, no recent cross`}
      </small>
    </span>
  );
}

function VolumeCell({ r }: { r: ScanRow }) {
  const c = r.tech?.short.cross;
  const ratio = c?.volume_ratio ?? r.tech?.volume_ratio;
  if (ratio == null) return <span className="faint">–</span>;
  return (
    <span className={`vol ${c?.confirmed ? "ok" : ""}`} title={c ? "Volume on the crossover candle vs its 20-candle average" : "Latest candle volume vs 20-candle average"}>
      <b className="num">{ratio.toFixed(1)}×</b>
      {c && <small>{c.confirmed ? "confirmed" : "not confirmed"}</small>}
    </span>
  );
}

const VERDICT: Record<string, { word: string; cls: string }> = {
  buy: { word: "Buy setup", cls: "BUY" },
  sell: { word: "Sell setup", cls: "SELL" },
  counter: { word: "Against the trend", cls: "NEUTRAL" },
  unconfirmed: { word: "Weak volume", cls: "NEUTRAL" },
};

interface Props {
  snap: ScanSnapshot | null;
  interval: Interval;
  onSelect: (s: string) => void;
}

export default function WhenToBuy({ snap, interval, onSelect }: Props) {
  const rows = (snap?.status === "ready" ? snap.rows : []).filter((r) => r.tech);
  const { bySymbol, data: fund } = useFundamentals();
  const [show, setShow] = useState<Show>("buy");
  const [quality, setQuality] = useState(false);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);

  const counts = useMemo(() => {
    const c = { buy: 0, sell: 0, fresh: 0, golden: 0, all: rows.length, buyQuality: 0 };
    rows.forEach((r) => {
      const t = r.tech!;
      if (t.setup === "buy") {
        c.buy++;
        const g = bySymbol.get(r.symbol)?.grade;
        if (g === "A" || g === "B") c.buyQuality++;
      }
      if (t.setup === "sell") c.sell++;
      if (t.short.cross?.confirmed) c.fresh++;
      if (t.golden_cross || t.death_cross) c.golden++;
    });
    return c;
  }, [rows, bySymbol]);

  const view = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return rows
      .filter((r) => {
        const t = r.tech!;
        if (show === "buy" && t.setup !== "buy") return false;
        if (show === "sell" && t.setup !== "sell") return false;
        if (show === "fresh" && !t.short.cross?.confirmed) return false;
        if (show === "golden" && !(t.golden_cross || t.death_cross)) return false;
        if (quality) {
          const g = bySymbol.get(r.symbol)?.grade;
          if (g !== "A" && g !== "B") return false;
        }
        return !needle || r.symbol.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle);
      })
      .sort((a, b) => {
        // freshest crossover first, then strongest volume
        const ca = a.tech!.short.cross, cb = b.tech!.short.cross;
        const fa = ca ? ca.bars_ago : 99, fb = cb ? cb.bars_ago : 99;
        if (fa !== fb) return fa - fb;
        return (cb?.volume_ratio ?? 0) - (ca?.volume_ratio ?? 0);
      });
  }, [rows, show, quality, q, bySymbol]);

  const pages = Math.max(1, Math.ceil(view.length / PAGE));
  const cur = Math.min(page, pages);
  const pageRows = view.slice((cur - 1) * PAGE, cur * PAGE);
  const SHOWS: { id: Show; label: string; n: number }[] = [
    { id: "buy", label: "Buy setups", n: counts.buy },
    { id: "sell", label: "Sell setups", n: counts.sell },
    { id: "fresh", label: "All confirmed crosses", n: counts.fresh },
    { id: "golden", label: "Golden / death cross", n: counts.golden },
    { id: "all", label: "Every stock", n: counts.all },
  ];

  return (
    <div className="report">
      <section className="report-lead">
        <div>
          <h2>
            {snap?.status === "ready"
              ? `On the ${NAME[interval]} chart, ${counts.buy} stock${counts.buy === 1 ? "" : "s"} just turned up with volume behind it, in a long-term uptrend.`
              : "Reading the market…"}
          </h2>
          <p>
            A buy setup is a fresh SMA 5 crossing above SMA 20 (within the last few candles), on a candle with at least{" "}
            1.5× its usual volume, while SMA 50 is above SMA 200.
            {fund && counts.buy > 0 && ` ${counts.buyQuality} of them also pass the fundamentals with grade A or B.`}
          </p>
        </div>
        <div>
          <dl>
            <div>
              <dt>Short-term trend</dt>
              <dd>SMA 5 vs SMA 20<small>crossover within 3 candles counts as fresh</small></dd>
            </div>
            <div>
              <dt>Long-term trend</dt>
              <dd>SMA 50 vs SMA 200<small>golden or death cross within 10 candles</small></dd>
            </div>
            <div>
              <dt>Volume confirmation</dt>
              <dd className="num">≥ 1.5×<small>crossover candle vs previous 20</small></dd>
            </div>
            <div>
              <dt>Sell setups</dt>
              <dd className="num">{counts.sell}<small>fresh cross down, confirmed, in a downtrend</small></dd>
            </div>
          </dl>
        </div>
      </section>

      <section className="ledger" style={{ marginTop: 0 }}>
        <div className="controls">
          <label className="search">
            <Search />
            <span className="sr-only">Search stocks</span>
            <input placeholder="Find a stock or company" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </label>
          <div className="filters" role="group" aria-label="Show">
            {SHOWS.map((s) => (
              <button key={s.id} className="filter" aria-pressed={show === s.id} onClick={() => { setShow(s.id); setPage(1); }}>
                {s.label}
                <em className="num">{s.n}</em>
              </button>
            ))}
          </div>
          <button className="filter" aria-pressed={quality} onClick={() => { setQuality(!quality); setPage(1); }} title="Only stocks graded A or B on fundamentals">
            Good fundamentals only
          </button>
        </div>

        {snap?.status !== "ready" ? (
          <div className="loading-rows" aria-hidden>{[0, 1, 2, 3].map((i) => <i key={i} />)}</div>
        ) : view.length === 0 ? (
          <div className="empty-state">
            <b>No stocks match right now</b>
            Fresh crossovers are rare on any single candle. Try another timeframe, or show all confirmed crosses.
          </div>
        ) : (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Stock</th>
                    <th>Short term (5 / 20)</th>
                    <th className="r">Volume</th>
                    <th>Long term (50 / 200)</th>
                    <th>Verdict</th>
                    <th className="r" title="Fundamentals grade from What to buy">Quality</th>
                    <th className="r hide-sm">Next candle up</th>
                    <th className="r hide-md">Price</th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((r) => {
                    const t = r.tech!;
                    const v = t.setup ? VERDICT[t.setup] : null;
                    return (
                      <tr key={r.symbol} onClick={() => onSelect(r.symbol)}>
                        <td className="stock-cell">
                          <button className="sym" onClick={(e) => { e.stopPropagation(); onSelect(r.symbol); }}>{r.symbol}</button>
                          <div className="co">{r.industry}</div>
                        </td>
                        <td><TrendCell t={t.short} label="5/20" /></td>
                        <td className="r"><VolumeCell r={r} /></td>
                        <td>
                          <TrendCell t={t.long} label="50/200" />
                          {t.golden_cross && <span className="tag up">Golden cross</span>}
                          {t.death_cross && <span className="tag down">Death cross</span>}
                        </td>
                        <td>{v ? <span className={`signal ${v.cls}`}>{v.word}</span> : <span className="faint">No fresh cross</span>}</td>
                        <td className="r"><GradeBadge row={bySymbol.get(r.symbol)} /></td>
                        <td className={`r num hide-sm ${r.prob_up >= 0.5 ? "up" : "down"}`}>{fmt.prob(r.prob_up)}</td>
                        <td className="r num hide-md">{fmt.price(r.last_price)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="ledger-foot">
              <span>
                <b className="num">{view.length}</b> stocks
              </span>
              <Pagination page={cur} pages={pages} onPage={setPage} />
              <span className="faint">Freshest crossover first</span>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
