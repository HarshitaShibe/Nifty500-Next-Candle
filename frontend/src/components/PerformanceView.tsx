import { useEffect, useMemo, useState } from "react";
import { api, fmt } from "../api";
import type { BacktestResult, Interval, LiveStats } from "../types";
import { SignalBadge } from "./ScannerTable";
import Methodology, { MethodNotes } from "./Methodology";

/* Track record: first the live evidence, then the backtest, then the raw calls. */

const NAME: Record<Interval, string> = { "5m": "5 minute", "15m": "15 minute", "1h": "1 hour", "1d": "1 day" };

const LINES: { key: string; color: string; dash?: string; short: string }[] = [
  { key: "model_long_short_net", color: "var(--act)", short: "Model calls" },
  { key: "model_long_short_gross", color: "var(--act)", dash: "4 4", short: "Before costs" },
  { key: "model_long_only_net", color: "var(--up)", short: "Up calls only" },
  { key: "rank_top_vs_bottom_net", color: "var(--flat)", short: "Ranking" },
  { key: "buy_and_hold", color: "var(--ink-3)", short: "Buy and hold" },
];

function EquityChart({ bt, hidden }: { bt: BacktestResult; hidden: Set<string> }) {
  const W = 1200, H = 340;
  const P = { l: 48, r: 120, t: 16, b: 28 };
  const shown = LINES.filter((l) => bt.strategies?.[l.key] && !hidden.has(l.key));

  const geo = useMemo(() => {
    const all = shown.flatMap((l) => bt.strategies![l.key].curve.map((p) => p[1]));
    const lo = Math.min(0, ...all), hi = Math.max(0, ...all);
    const pad = (hi - lo) * 0.08 || 1;
    const y0 = lo - pad, y1 = hi + pad;
    const n = Math.max(1, ...shown.map((l) => bt.strategies![l.key].curve.length - 1));
    const x = (i: number) => P.l + (i / n) * (W - P.l - P.r);
    const y = (v: number) => P.t + (1 - (v - y0) / (y1 - y0)) * (H - P.t - P.b);
    const paths = shown.map((l) => {
      const c = bt.strategies![l.key].curve;
      return {
        ...l,
        d: c.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join(""),
        endY: y(c[c.length - 1][1]),
        endV: c[c.length - 1][1],
      };
    });
    // direct labels at the line ends, nudged apart so they never overlap
    const labels = [...paths].sort((a, b) => a.endY - b.endY);
    for (let i = 1; i < labels.length; i++) labels[i].endY = Math.max(labels[i].endY, labels[i - 1].endY + 15);
    const step = niceStep((y1 - y0) / 4);
    const ticks: number[] = [];
    for (let v = Math.ceil(y0 / step) * step; v <= y1; v += step) ticks.push(+v.toFixed(6));
    const first = bt.strategies![shown[0]?.key ?? LINES[0].key]?.curve ?? [];
    const xt = [0, 0.5, 1].map((f) => {
      const i = Math.round(f * (first.length - 1));
      return { x: x(i), label: first[i] ? fmt.date(first[i][0]) : "" };
    });
    return { paths, labels, ticks, y, xt };
  }, [bt, shown.map((s) => s.key).join()]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="equity" role="img" aria-label="Cumulative return of each strategy over the hold-out period">
      {geo.ticks.map((v) => (
        <g key={v}>
          <line x1={P.l} x2={W - P.r} y1={geo.y(v)} y2={geo.y(v)} className={v === 0 ? "zero" : "grid"} />
          <text x={P.l - 8} y={geo.y(v) + 4} textAnchor="end" className="axis">
            {v > 0 ? "+" : ""}
            {v}%
          </text>
        </g>
      ))}
      {geo.xt.map((t, i) => (
        <text key={i} x={t.x} y={H - 6} textAnchor={i === 0 ? "start" : i === 2 ? "end" : "middle"} className="axis">
          {t.label}
        </text>
      ))}
      {geo.paths.map((p) => (
        <path
          key={p.key}
          d={p.d}
          fill="none"
          stroke={p.color}
          strokeWidth={p.key === "model_long_short_net" ? 2.4 : 1.5}
          strokeDasharray={p.dash}
          strokeLinejoin="round"
        />
      ))}
      {geo.labels.map((p) => (
        <text key={p.key} x={W - P.r + 8} y={p.endY + 4} className="end-label" fill={p.color}>
          {p.short} {p.endV >= 0 ? "+" : ""}
          {p.endV.toFixed(1)}%
        </text>
      ))}
    </svg>
  );
}

function niceStep(raw: number) {
  const pow = 10 ** Math.floor(Math.log10(Math.max(raw, 1e-9)));
  const n = raw / pow;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * pow;
}

export default function PerformanceView({ interval }: { interval: Interval }) {
  const [bt, setBt] = useState<BacktestResult | null>(null);
  const [live, setLive] = useState<LiveStats | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set(["model_long_short_gross"]));
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let alive = true;
    setBt(null);
    setErr(null);
    api.backtest(interval).then((b) => alive && setBt(b)).catch((e: Error) => alive && setErr(e.message));
    const loadLive = () => api.live(interval).then((l) => alive && setLive(l)).catch(() => undefined);
    loadLive();
    const t = window.setInterval(loadLive, 30_000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [interval]);

  const m = bt?.metrics;
  const today = live?.today;
  const all = live?.all_time;
  const toggle = (k: string) =>
    setHidden((h) => {
      const n = new Set(h);
      if (n.has(k)) n.delete(k);
      else n.add(k);
      return n;
    });

  return (
    <div className="report">
      {err && <p className="error-note">{err}</p>}

      <section className="report-lead">
        <div>
          <h2>
            {today && today.calls > 0
              ? `Today the ${NAME[interval]} model has been right on ${fmt.prob(today.hit_rate, 0)} of ${today.calls} calls.`
              : all && all.calls > 0
                ? `So far the ${NAME[interval]} model has been right on ${fmt.prob(all.hit_rate, 0)} of ${all.calls.toLocaleString("en-IN")} live calls.`
                : `The ${NAME[interval]} model's live record starts with the next market session.`}
          </h2>
          <p>
            Every UP or DOWN call is written down before its candle closes and checked once it has. Nothing here can be
            adjusted after the fact.
            {all && all.calls > 0 && today && today.calls > 0
              ? ` Across all sessions since ${fmt.date(live?.logging_since ?? undefined)}: ${fmt.prob(all.hit_rate)} of ${all.calls.toLocaleString("en-IN")} calls.`
              : ""}
            {today?.pending ? ` ${today.pending} calls are still waiting for their candle.` : ""}
          </p>
        </div>
        <div>
          {m ? (
            <dl>
              <div>
                <dt>Right on its calls, unseen data</dt>
                <dd className="num">
                  {fmt.prob(m.signal_accuracy)}
                  <small>baseline {fmt.prob(m.baseline_accuracy)}</small>
                </dd>
              </div>
              <div>
                <dt>Candles it makes a call on</dt>
                <dd className="num">
                  {fmt.prob(m.signal_coverage, 0)}
                  <small>the rest are flat, no edge</small>
                </dd>
              </div>
              <div>
                <dt>Calls up from</dt>
                <dd className="num">
                  {fmt.prob(m.buy_threshold ?? 0.55, 0)}
                  <small>down at {fmt.prob(m.sell_threshold ?? 0.45, 0)} or less</small>
                </dd>
              </div>
              <div>
                <dt>Best 10% vs worst 10% of stocks</dt>
                <dd className="num">
                  {m.rank_spread_bps == null ? "—" : `${m.rank_spread_bps.toFixed(1)} bps`}
                  <small>per candle, before costs</small>
                </dd>
              </div>
            </dl>
          ) : (
            <p className="note">{err ? "No model for this horizon yet." : "Loading the test results…"}</p>
          )}
        </div>
      </section>

      {m && <Methodology m={m} interval={interval} />}

      <section>
        <div className="section-head">
          <h2>Backtest on data the model never saw</h2>
          <p>
            {bt?.start && (
              <>
                <span className="period">
                  {fmt.date(bt.start)} to {fmt.date(bt.end)}
                </span>
                <br />
              </>
            )}
            Each position opens at a candle's close and exits at the next one, after {bt?.cost_bps ?? "the"} bps of
            costs per round trip.
          </p>
        </div>
        {bt?.strategies ? (
          <>
            <div className="chart-wrap">
              <EquityChart bt={bt} hidden={hidden} />
            </div>
            <div className="table-scroll">
              <table className="strategy-table">
                <thead>
                  <tr>
                    <th>Strategy (click to show or hide)</th>
                    <th className="r">Total</th>
                    <th className="r hide-sm">Per candle</th>
                    <th className="r hide-sm">Candles in profit</th>
                    <th className="r">Worst drawdown</th>
                  </tr>
                </thead>
                <tbody>
                  {LINES.filter((l) => bt.strategies![l.key]).map((l) => {
                    const st = bt.strategies![l.key];
                    const s = st.summary;
                    const off = hidden.has(l.key);
                    return (
                      <tr
                        key={l.key}
                        className={off ? "off" : ""}
                        tabIndex={0}
                        aria-pressed={!off}
                        onClick={() => toggle(l.key)}
                        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), toggle(l.key))}
                      >
                        <td>
                          <i
                            className="swatch"
                            style={{ background: l.dash ? `repeating-linear-gradient(90deg, ${l.color} 0 4px, transparent 4px 7px)` : l.color }}
                          />
                          {st.label}
                        </td>
                        <td className={`r num ${s.total_return_pct >= 0 ? "up" : "down"}`}>{fmt.pct(s.total_return_pct, 1)}</td>
                        <td className="r num hide-sm">{s.avg_per_bar_bps.toFixed(2)} bps</td>
                        <td className="r num hide-sm">{fmt.prob(s.win_rate, 0)}</td>
                        <td className="r num down">{s.max_drawdown_pct.toFixed(1)}%</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="note" style={{ marginTop: 12 }}>
              Short horizons trade every candle, so costs add up fast. Compare the line before costs with the one after to
              see where an edge survives.
            </p>
          </>
        ) : (
          bt && <p className="note" style={{ marginTop: 14 }}>This model was trained before backtests existed. Run python -m app.train to add one.</p>
        )}
      </section>

      <section>
        <div className="section-head">
          <h2>Latest scored calls</h2>
          <p>The most recent live calls on the {NAME[interval]} horizon, newest first.</p>
        </div>
        {live?.recent.length ? (
          <div className="table-scroll">
            <table className="static">
              <thead>
                <tr>
                  <th>Candle</th>
                  <th>Stock</th>
                  <th>Call</th>
                  <th className="r">Chance up</th>
                  <th className="r">What happened</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {(showAll ? live.recent : live.recent.slice(0, 12)).map((c) => (
                  <tr key={`${c.symbol}-${c.target_start}`}>
                    <td className="num quiet">{fmt.dateTime(c.target_start)}</td>
                    <td style={{ fontWeight: 600 }}>{c.symbol}</td>
                    <td>
                      <SignalBadge s={c.signal} />
                    </td>
                    <td className="r num">{fmt.prob(c.prob_up)}</td>
                    <td className={`r num ${c.actual_move_pct >= 0 ? "up" : "down"}`}>{fmt.pct(c.actual_move_pct, 3)}</td>
                    <td className={c.hit ? "up" : "down"}>{c.hit ? "Right" : "Wrong"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {live.recent.length > 12 && (
              <button className="more-btn" onClick={() => setShowAll(!showAll)}>
                {showAll ? "Show the latest 12" : `Show all ${live.recent.length}`}
              </button>
            )}
          </div>
        ) : (
          <div className="empty-state">
            <b>Nothing scored yet</b>
            Calls appear here a few minutes after their candle closes, as long as the app is running during market hours.
          </div>
        )}
      </section>

      <MethodNotes interval={interval} />
    </div>
  );
}
