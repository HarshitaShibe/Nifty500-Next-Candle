import { useEffect, useMemo, useRef, useState } from "react";
import { fmt, targetLabel } from "../api";
import type { Interval, ScanRow, ScanSnapshot } from "../types";
import { SignalIcon } from "./icons";

/* The forecast hero: one sentence that answers "where is the market leaning",
   and the field: each sector's calls diverging from a centre line, down to the left,
   up to the right, so a sector's balance reads straight off its shape. */

function cellClass(r: ScanRow) {
  if (r.signal === "NEUTRAL") return "f";
  const lvl = r.confidence >= 0.4 ? 3 : r.confidence >= 0.24 ? 2 : 1;
  return `${r.signal === "BUY" ? "u" : "d"}${lvl}`;
}

function chanceWords(r: ScanRow) {
  const p = r.prob_up;
  return p >= 0.5
    ? `${fmt.prob(p)} chance the next candle closes higher`
    : `${fmt.prob(1 - p)} chance the next candle closes lower`;
}

interface Props {
  snap: ScanSnapshot | null;
  interval: Interval;
  error: string | null;
  selected: string | null;
  watch: Set<string>;
  onSelect: (s: string) => void;
}

export default function SummaryStrip({ snap, interval, error, selected, watch, onSelect }: Props) {
  const rows = snap?.status === "ready" ? snap.rows : [];
  const [hover, setHover] = useState<ScanRow | null>(null);

  // draw the field in once per timeframe (the page's one orchestrated motion)
  const [drawing, setDrawing] = useState(false);
  const drawnFor = useRef<string | null>(null);
  useEffect(() => {
    if (rows.length && drawnFor.current !== interval) {
      drawnFor.current = interval;
      setDrawing(true);
      const t = window.setTimeout(() => setDrawing(false), 1400);
      return () => window.clearTimeout(t);
    }
  }, [rows.length, interval]);

  const sectors = useMemo(() => {
    const by = new Map<string, ScanRow[]>();
    for (const r of rows) {
      const k = r.industry || "Other";
      if (!by.has(k)) by.set(k, []);
      by.get(k)!.push(r);
    }
    return [...by.entries()]
      .map(([name, list]) => {
        // weakest calls sit next to the spine, the strongest at the tips
        const up = list.filter((r) => r.signal === "BUY").sort((a, b) => a.prob_up - b.prob_up);
        const down = list.filter((r) => r.signal === "SELL").sort((a, b) => b.prob_up - a.prob_up);
        const flat = list.length - up.length - down.length;
        const lean = list.reduce((s, r) => s + r.prob_up - 0.5, 0) / list.length;
        return { name, up, down, flat, total: list.length, net: up.length - down.length, lean };
      })
      .sort((a, b) => b.net - a.net || b.lean - a.lean);
  }, [rows]);

  const c = snap?.counts;
  const target = rows[0] ? targetLabel(interval, rows[0].target_bar_start, rows[0].target_bar_end) : null;
  let order = 0;

  return (
    <div className="hero-main">
      {snap?.status === "ready" && c ? (
        <>
          <h1 className="forecast-line">
            For the {interval === "1d" ? `${target} session` : `${target} candle`},{" "}
            <span className="n up">
              <SignalIcon s="BUY" size={22} />
              {c.BUY}
            </span>{" "}
            stocks lean up and{" "}
            <span className="n down">
              <SignalIcon s="SELL" size={22} />
              {c.SELL}
            </span>{" "}
            lean down.
          </h1>
          <p className="forecast-sub">
            The other {c.NEUTRAL} have no clear edge. {snap.n_predicted} of {snap.universe_size} stocks scanned at{" "}
            {fmt.time(snap.updated_at)}
            {snap.refreshing ? <span className="pending">, checking for a newer candle</span> : null}.
          </p>
        </>
      ) : (
        <>
          <h1 className="forecast-line">{snap?.status === "error" ? "The latest scan did not finish." : "Reading the market…"}</h1>
          <p className="forecast-sub">
            {snap?.status === "error"
              ? "The forecast below will fill in as soon as a scan completes."
              : `Downloading ${interval} candles for ${snap?.universe_size ?? 500} stocks. The first scan of a timeframe takes about a minute.`}
          </p>
        </>
      )}

      {error && <p className="error-note" role="alert">{error}</p>}

      {rows.length ? (
        <>
          <div
            className={`field ${drawing ? "drawing" : ""}`}
            onMouseLeave={() => setHover(null)}
            role="img"
            aria-label={`Calls by sector. ${sectors[0] ? `${sectors[0].name} leans most bullish` : ""}${
              sectors.length > 1 ? `, ${sectors[sectors.length - 1].name} most bearish` : ""
            }. Every stock is also listed in the table below.`}
          >
            <div className="field-head" aria-hidden>
              <span>Sector</span>
              <span className="fh-down">
                <span className="fh-label">Leaning </span>down
              </span>
              <span className="fh-up">
                <span className="fh-label">Leaning </span>up
              </span>
              <span className="fh-flat">No edge</span>
            </div>
            {sectors.map((s) => {
              const tile = (r: ScanRow) => (
                <button
                  key={r.symbol}
                  className={`cell ${cellClass(r)} ${watch.has(r.symbol) ? "watched" : ""} ${selected === r.symbol ? "picked" : ""}`}
                  style={{ ["--i" as string]: order++ }}
                  tabIndex={-1}
                  aria-hidden
                  onMouseEnter={() => setHover(r)}
                  onClick={() => onSelect(r.symbol)}
                />
              );
              return (
                <div className="field-row" key={s.name}>
                  <div className="field-name" title={`${s.name}: ${s.up.length} up, ${s.down.length} down, ${s.flat} no edge`}>
                    {s.name}
                  </div>
                  <div className="field-side down">{s.down.map(tile)}</div>
                  <div className="field-side upward">{s.up.map(tile)}</div>
                  <div className="field-flat num">
                    {s.flat}
                    <span className="hide-sm"> of {s.total}</span>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="readout" aria-live="polite">
            {hover ? (
              <>
                <b>{hover.symbol}</b>
                <span className="quiet">{hover.name}</span>
                <span className={`signal ${hover.signal}`}>
                  <SignalIcon s={hover.signal} />
                  {chanceWords(hover)}
                </span>
              </>
            ) : (
              <span className="faint">Point at a square to read it, click to open the stock.</span>
            )}
            <div className="legend" aria-hidden>
              <span>
                Down
                <span className="ramp">
                  <i className="cell d3" />
                  <i className="cell d2" />
                  <i className="cell d1" />
                  <i className="cell f" />
                  <i className="cell u1" />
                  <i className="cell u2" />
                  <i className="cell u3" />
                </span>
                Up
              </span>
              <span>Darker means more conviction</span>
            </div>
          </div>
        </>
      ) : (
        <div className="field-ghost" aria-hidden>
          {[92, 74, 60, 88, 45, 70, 52].map((w, i) => (
            <i key={i} style={{ width: `${w}%`, animationDelay: `${i * 0.12}s` }} />
          ))}
        </div>
      )}
    </div>
  );
}
