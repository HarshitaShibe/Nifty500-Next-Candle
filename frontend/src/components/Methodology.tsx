import { fmt } from "../api";
import type { Interval, ModelMetrics, WalkForwardFold } from "../types";

/* How the model is tested: several back-to-back test periods, and whether its
   probabilities can be taken at face value. */

const NAME: Record<Interval, string> = { "5m": "5 minute", "15m": "15 minute", "1h": "1 hour", "1d": "1 day" };

function periodLabel(f: WalkForwardFold, interval: Interval) {
  const opts: Intl.DateTimeFormatOptions =
    interval === "1d" ? { month: "short", year: "2-digit", timeZone: "Asia/Kolkata" } : { day: "numeric", month: "short", timeZone: "Asia/Kolkata" };
  const a = new Date(f.start).toLocaleDateString("en-IN", opts);
  const b = new Date(f.end).toLocaleDateString("en-IN", opts);
  return a === b ? a : `${a} to ${b}`;
}

/* Dumbbell rows: hollow tick = guessing, filled dot = the model's calls, joined by the edge. */
function WalkForward({ folds, interval }: { folds: WalkForwardFold[]; interval: Interval }) {
  const vals = folds.flatMap((f) => [f.signal_accuracy ?? f.baseline_accuracy, f.baseline_accuracy]);
  const lo = Math.floor((Math.min(...vals) - 0.02) * 50) / 50;
  const hi = Math.ceil((Math.max(...vals) + 0.02) * 50) / 50;
  const pos = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`;
  const ticks: number[] = [];
  for (let v = Math.ceil(lo * 50) / 50; v <= hi + 1e-9; v += 0.02) ticks.push(+v.toFixed(2));
  const beats = folds.filter((f) => f.signal_accuracy != null && f.signal_accuracy > f.baseline_accuracy).length;

  return (
    <div className="method-block">
      <h3>Tested on {folds.length} separate periods</h3>
      <p className="method-lede">
        Its calls beat guessing in <b>{beats} of {folds.length}</b> periods. Each period was predicted by a model trained only
        on the data before it, the way it runs live.
      </p>
      <div className="wf" role="table" aria-label="Walk-forward results">
        <div className="wf-head" role="row">
          <span role="columnheader">Period</span>
          <span role="columnheader" className="wf-scale" aria-hidden>
            {ticks.map((t) => (
              <i key={t} style={{ left: pos(t) }}>
                {Math.round(t * 100)}%
              </i>
            ))}
          </span>
          <span role="columnheader" className="r">
            Edge
          </span>
          <span role="columnheader" className="r hide-sm">
            After costs
          </span>
        </div>
        {folds.map((f) => {
          const acc = f.signal_accuracy;
          const edge = acc == null ? null : acc - f.baseline_accuracy;
          const good = edge != null && edge > 0;
          return (
            <div className="wf-row" role="row" key={f.fold}>
              <span role="cell" className="wf-period">
                {periodLabel(f, interval)}
                <small>{f.n_calls.toLocaleString("en-IN")} calls</small>
              </span>
              <span role="cell" className="wf-track" aria-label={`Calls right ${fmt.prob(acc)}, guessing ${fmt.prob(f.baseline_accuracy)}`}>
                {ticks.map((t) => (
                  <b key={t} className="wf-grid" style={{ left: pos(t) }} />
                ))}
                {acc != null && (
                  <i
                    className={`wf-link ${good ? "up" : "down"}`}
                    style={{ left: pos(Math.min(acc, f.baseline_accuracy)), width: `calc(${pos(Math.max(acc, f.baseline_accuracy))} - ${pos(Math.min(acc, f.baseline_accuracy))})` }}
                  />
                )}
                <i className="wf-base" style={{ left: pos(f.baseline_accuracy) }} title={`Guessing ${fmt.prob(f.baseline_accuracy)}`} />
                {acc != null && <i className={`wf-dot ${good ? "up" : "down"}`} style={{ left: pos(acc) }} title={`Calls right ${fmt.prob(acc)}`} />}
              </span>
              <span role="cell" className={`r num ${good ? "up" : "down"}`}>
                {edge == null ? "no calls" : `${edge >= 0 ? "+" : ""}${(edge * 100).toFixed(1)} pts`}
              </span>
              <span role="cell" className={`r num hide-sm ${(f.net_bps_per_call ?? 0) >= 0 ? "up" : "down"}`}>
                {f.net_bps_per_call == null ? "—" : `${f.net_bps_per_call >= 0 ? "+" : ""}${f.net_bps_per_call.toFixed(1)} bps`}
              </span>
            </div>
          );
        })}
      </div>
      <div className="wf-key" aria-hidden>
        <span>
          <i className="wf-dot up" /> its calls
        </span>
        <span>
          <i className="wf-base" /> guessing the common direction
        </span>
        <span>After costs is the average return per call once {interval === "1d" ? "20" : "5"} bps of trading costs are paid.</span>
      </div>
    </div>
  );
}

/* Reliability diagram: predicted P(up) against how often stocks actually rose. */
function Calibration({ cal }: { cal: NonNullable<ModelMetrics["calibration"]> }) {
  const W = 360, H = 300, P = { l: 44, r: 12, t: 12, b: 36 };
  const vals = cal.bins.flatMap((b) => [b.predicted, b.actual]);
  const lo = Math.max(0, Math.floor((Math.min(...vals) - 0.03) * 20) / 20);
  const hi = Math.min(1, Math.ceil((Math.max(...vals) + 0.03) * 20) / 20);
  const x = (v: number) => P.l + ((v - lo) / (hi - lo)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
  const ticks: number[] = [];
  for (let v = lo; v <= hi + 1e-9; v += 0.05) ticks.push(+v.toFixed(2));
  const line = cal.bins.map((b, i) => `${i ? "L" : "M"}${x(b.predicted).toFixed(1)},${y(b.actual).toFixed(1)}`).join("");
  const maxN = Math.max(...cal.bins.map((b) => b.n));
  const strong = cal.bins[cal.bins.length - 1];

  return (
    <div className="method-block">
      <h3>
        {cal.mean_gap < 0.03
          ? "Its probabilities can be taken at face value"
          : cal.mean_gap < 0.06
            ? "Its probabilities are close to what happened"
            : "Its probabilities run more confident than reality"}
      </h3>
      <p className="method-lede">
        When it said {fmt.prob(strong.predicted, 0)}, stocks went up {fmt.prob(strong.actual, 0)} of the time. On average its
        forecasts were <b>{(cal.mean_gap * 100).toFixed(1)} points</b> from what happened.
      </p>
      <svg viewBox={`0 0 ${W} ${H}`} className="calib" role="img" aria-label="Predicted chance of a rise against the share of stocks that actually rose">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} className="grid" />
            <line x1={x(t)} x2={x(t)} y1={P.t} y2={H - P.b} className="grid" />
            <text x={P.l - 7} y={y(t) + 4} textAnchor="end" className="axis">
              {Math.round(t * 100)}%
            </text>
            <text x={x(t)} y={H - P.b + 16} textAnchor="middle" className="axis">
              {Math.round(t * 100)}%
            </text>
          </g>
        ))}
        <line x1={x(lo)} y1={y(lo)} x2={x(hi)} y2={y(hi)} className="ideal" />
        <text x={x(hi) - 4} y={y(hi) + 14} textAnchor="end" className="axis">
          perfect
        </text>
        <path d={line} className="calib-line" />
        {cal.bins.map((b, i) => (
          <circle key={i} cx={x(b.predicted)} cy={y(b.actual)} r={3 + 3 * (b.n / maxN)} className="calib-dot">
            <title>
              Predicted {fmt.prob(b.predicted)}, actually rose {fmt.prob(b.actual)} ({b.n.toLocaleString("en-IN")} candles)
            </title>
          </circle>
        ))}
        <text x={(P.l + W - P.r) / 2} y={H - 4} textAnchor="middle" className="axis-title">
          Predicted chance of a rise
        </text>
        <text transform={`translate(11 ${(P.t + H - P.b) / 2}) rotate(-90)`} textAnchor="middle" className="axis-title">
          Actually rose
        </text>
      </svg>
      <p className="note">
        Brier score {cal.brier.toFixed(4)}, against {cal.brier_baseline.toFixed(4)} for always predicting the average. Lower is
        better.
      </p>
    </div>
  );
}

export default function Methodology({ m, interval }: { m: ModelMetrics; interval: Interval }) {
  const wf = m.walk_forward;
  const cal = m.calibration;
  return (
    <>
      <section>
        <div className="section-head">
          <h2>How the {NAME[interval]} model has been tested</h2>
          <p>Two checks a single good backtest cannot show: that the edge holds across different periods, and that a 60% forecast really means 60%.</p>
        </div>
        {wf?.length || cal ? (
          <div className="method-grid">
            {wf?.length ? <WalkForward folds={wf} interval={interval} /> : null}
            {cal ? <Calibration cal={cal} /> : null}
          </div>
        ) : (
          <div className="empty-state">
            <b>These checks arrive with the next training run</b>
            Run python -m app.train in the backend folder to add them.
          </div>
        )}
      </section>
    </>
  );
}

export function MethodNotes({ interval }: { interval: Interval }) {
  return (
    <section>
      <div className="section-head">
        <h2>Method in brief</h2>
      </div>
      <div className="notes-grid">
        <div>
          <h3>What it predicts</h3>
          <p>
            Whether each stock's next {NAME[interval]} candle closes above the last one, as a probability. A second model ranks
            stocks by how they should do against the market.
          </p>
        </div>
        <div>
          <h3>What it reads</h3>
          <p>
            About 60 measurements per stock: recent returns, trend, momentum, volatility, candle shape, volume, the higher
            timeframe trend, today's session, the Nifty 50, its sector and the breadth of all 500 stocks.
          </p>
        </div>
        <div>
          <h3>How it is checked</h3>
          <p>
            Only on data it has never seen, always in time order. The cut-off for making a call is chosen on a slice the test
            never touches, and live calls are written down before their candle closes.
          </p>
        </div>
        <div>
          <h3>What a good result looks like</h3>
          <p>
            Next-candle direction is mostly noise, so a few points above guessing, held across periods and positive after
            costs, is a real edge. A claim of 90% would point to a mistake.
          </p>
        </div>
      </div>
    </section>
  );
}
