import { useEffect, useMemo, useRef, useState } from "react";
import { fmt, lean, store, targetLabel } from "../api";
import type { Interval, ScanRow, ScanSnapshot, Signal } from "../types";
import { Search, SignalIcon, Star } from "./icons";
import Pagination from "./Pagination";

/* The ledger: every stock, sortable and filterable, a page at a time. */

type SortKey = "confidence" | "prob_up" | "symbol" | "bar_change_pct" | "expected_move_pct" | "last_price";
type Filter = Signal | "ALL" | "WATCH";

const PAGE_SIZES = [25, 50, 100];
const SIGNAL_WORD: Record<Signal, string> = { BUY: "Up", SELL: "Down", NEUTRAL: "Flat" };

export function SignalBadge({ s }: { s: Signal }) {
  return (
    <span className={`signal ${s}`}>
      <SignalIcon s={s} />
      {SIGNAL_WORD[s]}
    </span>
  );
}

export function ProbBar({ p }: { p: number }) {
  const width = lean(p) * 50;
  const left = p >= 0.5 ? 50 : 50 - width;
  return (
    <div className="meter" title={`Chance of closing higher: ${(p * 100).toFixed(1)}%`}>
      <i className={p >= 0.5 ? "u" : "d"} style={{ left: `${left}%`, width: `${width}%` }} />
    </div>
  );
}

interface Props {
  snap: ScanSnapshot | null;
  interval: Interval;
  selected: string | null;
  onSelect: (s: string) => void;
  watch: Set<string>;
  onToggleWatch: (s: string) => void;
}

export default function ScannerTable({ snap, interval, selected, onSelect, watch, onToggleWatch }: Props) {
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("ALL");
  const [sector, setSector] = useState("ALL");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "confidence", dir: -1 });
  const [pageSize, setPageSize] = useState<number>(() => store.get("pageSize", 25));
  const [page, setPage] = useState(1);
  const topRef = useRef<HTMLElement>(null);

  const rows = snap?.rows ?? [];
  const sectors = useMemo(() => Array.from(new Set(rows.map((r) => r.industry).filter(Boolean))).sort(), [rows]);

  // remember each stock's call so a change can be pointed out when the scan refreshes
  const prev = useRef<Map<string, Signal>>(new Map());
  const [changed, setChanged] = useState<Set<string>>(new Set());
  useEffect(() => {
    const next = new Map(rows.map((r) => [r.symbol, r.signal] as const));
    const diff = new Set<string>();
    if (prev.current.size) rows.forEach((r) => prev.current.get(r.symbol) && prev.current.get(r.symbol) !== r.signal && diff.add(r.symbol));
    prev.current = next;
    if (!diff.size) return;
    setChanged(diff);
    const t = window.setTimeout(() => setChanged(new Set()), 1700);
    return () => window.clearTimeout(t);
  }, [rows]);
  useEffect(() => {
    prev.current = new Map(); // a new timeframe is a new list, not a change
  }, [interval]);

  const counts = useMemo(() => {
    const c = { ALL: rows.length, WATCH: 0, BUY: 0, SELL: 0, NEUTRAL: 0 } as Record<Filter, number>;
    rows.forEach((r) => {
      c[r.signal] += 1;
      if (watch.has(r.symbol)) c.WATCH += 1;
    });
    return c;
  }, [rows, watch]);

  const view = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const out = rows.filter(
      (r) =>
        (filter === "ALL" || (filter === "WATCH" ? watch.has(r.symbol) : r.signal === filter)) &&
        (sector === "ALL" || r.industry === sector) &&
        (!needle || r.symbol.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle)),
    );
    const k = sort.key;
    return out.sort((a, b) => {
      const pin = Number(watch.has(b.symbol)) - Number(watch.has(a.symbol)); // watchlist pinned on top
      if (pin) return pin;
      const av = a[k] as number | string | null;
      const bv = b[k] as number | string | null;
      if (av == null) return 1;
      if (bv == null) return -1;
      return (av > bv ? 1 : av < bv ? -1 : 0) * sort.dir;
    });
  }, [rows, q, filter, sector, sort, watch]);

  // back to page 1 whenever the list itself changes (not on the background refresh)
  useEffect(() => setPage(1), [q, filter, sector, sort, interval, pageSize]);
  const pages = Math.max(1, Math.ceil(view.length / pageSize));
  const current = Math.min(page, pages);
  const first = (current - 1) * pageSize;
  const pageRows = view.slice(first, first + pageSize);

  const goTo = (p: number) => {
    setPage(p);
    const top = topRef.current?.getBoundingClientRect().top ?? 0;
    if (top < 0) topRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const th = (key: SortKey, label: string, cls = "") => {
    const active = sort.key === key;
    return (
      <th className={`sortable ${cls}`} aria-sort={active ? (sort.dir === -1 ? "descending" : "ascending") : undefined}>
        <button onClick={() => setSort((s) => ({ key, dir: s.key === key ? ((-s.dir) as 1 | -1) : -1 }))}>
          {label}
          <span className="sort-mark" aria-hidden>
            {active ? (sort.dir === -1 ? "↓" : "↑") : ""}
          </span>
        </button>
      </th>
    );
  };

  const target = rows[0] ? targetLabel(interval, rows[0].target_bar_start, rows[0].target_bar_end) : null;
  const FILTERS: { id: Filter; label: string }[] = [
    { id: "ALL", label: "All" },
    { id: "BUY", label: "Up" },
    { id: "SELL", label: "Down" },
    { id: "NEUTRAL", label: "Flat" },
    { id: "WATCH", label: "Watchlist" },
  ];

  return (
    <section className="ledger" ref={topRef} aria-labelledby="ledger-title">
      <div className="ledger-head">
        <div>
          <h2 id="ledger-title">Every stock</h2>
          <p>
            {target ? `Forecasts for the ${target} ${interval === "1d" ? "session" : "candle"}, strongest conviction first.` : "Forecasts appear here once the scan finishes."}
          </p>
        </div>
      </div>

      <div className="controls">
        <label className="search">
          <Search />
          <span className="sr-only">Search stocks</span>
          <input placeholder="Find a stock or company" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <div className="filters" role="group" aria-label="Show">
          {FILTERS.map((f) => (
            <button key={f.id} className="filter" aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>
              {f.label}
              <em className="num">{counts[f.id]}</em>
            </button>
          ))}
        </div>
        <select className="select" value={sector} onChange={(e) => setSector(e.target.value)} aria-label="Sector">
          <option value="ALL">All sectors</option>
          {sectors.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      </div>

      {snap?.status !== "ready" ? (
        <div className="loading-rows" aria-hidden>
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <i key={i} style={{ animationDelay: `${i * 0.1}s`, width: `${90 - i * 6}%` }} />
          ))}
        </div>
      ) : (
        <>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th style={{ width: 40 }}>
                    <span className="sr-only">Watchlist</span>
                  </th>
                  <th className="r hide-sm">#</th>
                  {th("symbol", "Stock")}
                  <th className="hide-md">Sector</th>
                  {th("last_price", "Price", "r")}
                  {th("bar_change_pct", "Last candle", "r")}
                  <th>Next candle</th>
                  {th("prob_up", "Chance up", "r")}
                  {th("confidence", "Conviction", "hide-sm")}
                  {th("expected_move_pct", "vs market", "r")}
                </tr>
              </thead>
              <tbody>
                {pageRows.map((r: ScanRow, i) => (
                  <tr
                    key={r.symbol}
                    className={`${selected === r.symbol ? "is-picked" : ""} ${changed.has(r.symbol) ? "changed" : ""}`}
                    onClick={() => onSelect(r.symbol)}
                  >
                    <td>
                      <button
                        className="star"
                        aria-pressed={watch.has(r.symbol)}
                        aria-label={watch.has(r.symbol) ? `Remove ${r.symbol} from watchlist` : `Add ${r.symbol} to watchlist`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleWatch(r.symbol);
                        }}
                      >
                        <Star size={15} filled={watch.has(r.symbol)} />
                      </button>
                    </td>
                    <td className="r rank num hide-sm">{first + i + 1}</td>
                    <td className="stock-cell">
                      <button
                        className="sym"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(r.symbol);
                        }}
                      >
                        {r.symbol}
                      </button>
                      <div className="co">{r.name}</div>
                    </td>
                    <td className="sector-cell hide-md">{r.industry}</td>
                    <td className="r num">{fmt.price(r.last_price)}</td>
                    <td className={`r num ${(r.bar_change_pct ?? 0) >= 0 ? "up" : "down"}`}>{fmt.pct(r.bar_change_pct)}</td>
                    <td className="sig-cell">
                      <SignalBadge s={r.signal} />
                    </td>
                    <td className="r num">{fmt.prob(r.prob_up)}</td>
                    <td className="meter-cell hide-sm">
                      <ProbBar p={r.prob_up} />
                    </td>
                    <td className={`r num ${(r.expected_move_pct ?? 0) >= 0 ? "up" : "down"}`}>{fmt.pct(r.expected_move_pct, 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {view.length === 0 && (
            <div className="empty-state">
              {filter === "WATCH" && !watch.size ? (
                <>
                  <b>Your watchlist is empty</b>
                  Star a stock to keep it pinned at the top of this list.
                </>
              ) : (
                <>
                  <b>No stocks match</b>
                  Clear the search or pick another filter.
                </>
              )}
            </div>
          )}
          {view.length > 0 && (
            <div className="ledger-foot">
              <span>
                Showing <b className="num">{first + 1}</b> to <b className="num">{Math.min(first + pageSize, view.length)}</b> of{" "}
                <b className="num">{view.length}</b>
              </span>
              <Pagination page={current} pages={pages} onPage={goTo} />
              <label className="page-size">
                Rows
                <select
                  className="select"
                  value={pageSize}
                  onChange={(e) => {
                    const n = Number(e.target.value);
                    setPageSize(n);
                    store.set("pageSize", n);
                  }}
                >
                  {PAGE_SIZES.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
        </>
      )}
    </section>
  );
}
