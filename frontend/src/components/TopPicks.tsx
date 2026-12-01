import { fmt, lean } from "../api";
import type { ScanRow, ScanSnapshot } from "../types";
import { Down, Up } from "./icons";

/* The hero's side column: is this thing actually right? Then the strongest calls. */

function Meter({ p }: { p: number }) {
  const width = lean(p) * 50;
  const left = p >= 0.5 ? 50 : 50 - width;
  return (
    <div className="meter" aria-hidden>
      <i className={p >= 0.5 ? "u" : "d"} style={{ left: `${left}%`, width: `${width}%` }} />
    </div>
  );
}

function StrongList({ items, dir, onSelect }: { items: ScanRow[]; dir: "up" | "down"; onSelect: (s: string) => void }) {
  if (!items.length) return <p className="note">No strong calls this candle.</p>;
  return (
    <ul className="strong-list">
      {items.map((r) => (
        <li key={r.symbol}>
          <button onClick={() => onSelect(r.symbol)} aria-label={`Open ${r.symbol}`}>
            <span className="sym">{r.symbol}</span>
            <span className={`num ${dir}`} style={{ textAlign: "right" }}>
              {fmt.prob(dir === "up" ? r.prob_up : 1 - r.prob_up)}
            </span>
            <Meter p={r.prob_up} />
          </button>
        </li>
      ))}
    </ul>
  );
}

export default function TopPicks({ snap, onSelect }: { snap: ScanSnapshot | null; onSelect: (s: string) => void }) {
  const rows = snap?.rows ?? [];
  const bull = rows.filter((r) => r.signal === "BUY").sort((a, b) => b.prob_up - a.prob_up).slice(0, 5);
  const bear = rows.filter((r) => r.signal === "SELL").sort((a, b) => a.prob_up - b.prob_up).slice(0, 5);
  const live = snap?.live;
  const t = live?.today;
  const a = live?.all_time;
  const m = snap?.model?.metrics;

  return (
    <aside className="hero-side" aria-label="Scorecard and strongest calls">
      <section className="side-block">
        <h2>Today's scorecard</h2>
        {t && t.calls > 0 ? (
          <div className="score-grid">
            <div className="score-main">
              <span className={`score-figure num ${(t.hit_rate ?? 0) >= 0.5 ? "up" : "down"}`}>{fmt.prob(t.hit_rate, 0)}</span>
              <span className="score-caption">of calls right today</span>
            </div>
            <dl className="score-stats">
              <div>
                <dt>Calls scored</dt>
                <dd className="num">{t.calls.toLocaleString("en-IN")}</dd>
              </div>
              {t.avg_return_bps != null && (
                <div>
                  <dt title="Average move of the stock in the direction that was called">Avg move</dt>
                  <dd className={`num ${t.avg_return_bps >= 0 ? "up" : "down"}`}>
                    {t.avg_return_bps >= 0 ? "+" : ""}
                    {t.avg_return_bps.toFixed(1)} bps
                  </dd>
                </div>
              )}
              <div>
                <dt>Waiting to close</dt>
                <dd className="num">{t.pending}</dd>
              </div>
            </dl>
          </div>
        ) : (
          <>
            <div className="score-empty">No calls scored yet today</div>
            <p>
              {t?.pending
                ? `${t.pending} calls are waiting for their candle to close. Each is saved before the candle finishes, then marked right or wrong.`
                : "Every UP or DOWN call is saved before its candle closes and marked right or wrong afterwards. Leave the app running during market hours."}
            </p>
          </>
        )}

        {m && (
          <div className="compare" role="img" aria-label={`Right on calls: today ${fmt.prob(t?.hit_rate)}, on unseen test data ${fmt.prob(m.signal_accuracy)}, guessing ${fmt.prob(m.baseline_accuracy)}`}>
            {[
              ...(t && t.calls > 0 ? [{ label: "Live today", v: t.hit_rate ?? 0, cls: "live" }] : []),
              { label: "Unseen test data", v: m.signal_accuracy, cls: "test" },
              { label: "Guessing", v: m.baseline_accuracy, cls: "base" },
            ].map((row) => (
              <div className="compare-row" key={row.label}>
                <span className="compare-label">{row.label}</span>
                <span className="compare-track" aria-hidden>
                  <i className={row.cls} style={{ width: `${Math.max(0, Math.min(1, row.v)) * 100}%` }} />
                  <b style={{ left: "50%" }} />
                </span>
                <span className="compare-val num">{fmt.prob(row.v, 0)}</span>
              </div>
            ))}
          </div>
        )}

        {a && t && a.calls > t.calls && (
          <p className="score-history">
            All sessions since {fmt.date(live?.logging_since ?? undefined)}: <b>{fmt.prob(a.hit_rate)}</b> of{" "}
            {a.calls.toLocaleString("en-IN")} calls right.
          </p>
        )}
      </section>

      <section className="side-block">
        <h2>Strongest calls</h2>
        <div className="strong-cols">
          <div>
            <h3 className="up">
              <Up size={14} /> Likely higher
            </h3>
            <StrongList items={bull} dir="up" onSelect={onSelect} />
          </div>
          <div>
            <h3 className="down">
              <Down size={14} /> Likely lower
            </h3>
            <StrongList items={bear} dir="down" onSelect={onSelect} />
          </div>
        </div>
      </section>
    </aside>
  );
}
