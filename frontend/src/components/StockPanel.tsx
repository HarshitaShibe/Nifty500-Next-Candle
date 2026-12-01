import { useEffect, useRef, useState } from "react";
import { api, fmt, lean, targetLabel } from "../api";
import type { Interval, StockDetail, TimeframeDetail } from "../types";
import { HORIZONS } from "./Header";
import { Close, SignalIcon, Star } from "./icons";
import { SignalBadge } from "./ScannerTable";

/* The dossier: one stock across all four horizons, without a chart. */

const ORDER: Interval[] = ["5m", "15m", "1h", "1d"];
const NAME: Record<Interval, string> = { "5m": "5 minute", "15m": "15 minute", "1h": "1 hour", "1d": "1 day" };

function Gauge({ p }: { p: number }) {
  const h = lean(p) * 50; // % of the gauge height; the midline is 50%
  const style = p >= 0.5 ? { bottom: "50%", height: `${h}%` } : { top: "50%", height: `${h}%` };
  return (
    <div className="gauge" aria-hidden>
      <i className={p >= 0.5 ? "u" : "d"} style={style} />
    </div>
  );
}

function verdict(d: StockDetail) {
  const v = d.consensus.votes;
  const live = v.BUY + v.SELL + v.NEUTRAL;
  if (!live) return "No horizon could be forecast right now.";
  if (v.BUY === live) return "Every horizon leans up.";
  if (v.SELL === live) return "Every horizon leans down.";
  if (v.BUY && v.SELL) return `The horizons disagree: ${v.BUY} lean up, ${v.SELL} lean down.`;
  if (v.BUY) return `${v.BUY} of ${live} horizons lean up, the rest see no edge.`;
  if (v.SELL) return `${v.SELL} of ${live} horizons lean down, the rest see no edge.`;
  return "No horizon has a clear edge.";
}

interface Props {
  symbol: string;
  focus: Interval;
  onClose: () => void;
  watched: boolean;
  onToggleWatch: (s: string) => void;
}

export default function StockPanel({ symbol, focus, onClose, watched, onToggleWatch }: Props) {
  const [data, setData] = useState<StockDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tf, setTf] = useState<Interval>(focus);
  const closeRef = useRef<HTMLButtonElement>(null);
  const opener = useRef<Element | null>(null);

  useEffect(() => setTf(focus), [focus]);

  // keyboard: focus moves into the drawer, Escape closes, focus returns where it came from
  const closeCb = useRef(onClose);
  closeCb.current = onClose;
  useEffect(() => {
    opener.current = document.activeElement;
    closeRef.current?.focus({ focusVisible: false } as FocusOptions);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && closeCb.current();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      (opener.current as HTMLElement | null)?.focus?.();
    };
  }, []);

  useEffect(() => {
    let alive = true;
    setData(null);
    setErr(null);
    const load = () =>
      api
        .stock(symbol)
        .then((d) => alive && setData(d))
        .catch((e: Error) => alive && setErr(e.message));
    load();
    const t = window.setInterval(load, 60_000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [symbol]);

  const cur: TimeframeDetail | undefined = data?.timeframes[tf];
  const tr = cur?.track_record;

  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden />
      <aside className="dossier" role="dialog" aria-modal="true" aria-labelledby="dossier-title">
        <div className="dossier-head">
          <div className="row">
            <div>
              <h2 id="dossier-title">{symbol}</h2>
              <p>{data ? [data.name, data.industry].filter(Boolean).join(", ") : "Loading the four horizons"}</p>
            </div>
            <div className="dossier-actions">
              <button
                className="icon-btn"
                aria-pressed={watched}
                aria-label={watched ? "Remove from watchlist" : "Add to watchlist"}
                onClick={() => onToggleWatch(symbol)}
              >
                <Star filled={watched} />
              </button>
              <button className="icon-btn" ref={closeRef} onClick={onClose} aria-label="Close">
                <Close />
              </button>
            </div>
          </div>
        </div>

        <div className="dossier-body">
          {err && <p className="error-note">{err}</p>}
          {!data && !err && <div className="loading-rows" aria-hidden>{[0, 1, 2, 3].map((i) => <i key={i} />)}</div>}

          {data && (
            <>
              <section>
                <p className="verdict">{verdict(data)}</p>
                <p className="verdict-sub">
                  Averaged across horizons, the chance of a higher close is {fmt.prob(data.consensus.avg_prob_up)}.
                </p>
              </section>

              <section aria-label="Forecast by horizon">
                <div className="horizons">
                  {ORDER.map((i) => {
                    const d = data.timeframes[i];
                    const ok = d?.available && d.prob_up != null && d.signal;
                    return (
                      <button key={i} className="horizon" aria-pressed={tf === i} disabled={!ok} onClick={() => ok && setTf(i)}>
                        <span className="h-name">{HORIZONS.find((h) => h.id === i)?.label}</span>
                        {ok ? (
                          <>
                            <Gauge p={d.prob_up!} />
                            <span className={`h-val num ${d.signal === "BUY" ? "up" : d.signal === "SELL" ? "down" : "flat"}`}>
                              {fmt.prob(d.prob_up, 0)}
                            </span>
                            <span className={`signal ${d.signal}`} style={{ fontSize: 12.5 }}>
                              <SignalIcon s={d.signal!} size={12} />
                            </span>
                          </>
                        ) : (
                          <span className="note">{d?.reason ?? "No data"}</span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </section>

              {cur?.available && (
                <>
                  <section>
                    <h3>
                      Next {NAME[tf]} candle, {targetLabel(tf, cur.target_bar_start, cur.target_bar_end)}
                    </h3>
                    <dl className="facts">
                      <div>
                        <dt>Call</dt>
                        <dd>{cur.signal && <SignalBadge s={cur.signal} />}</dd>
                      </div>
                      <div>
                        <dt>Last close</dt>
                        <dd className="num">₹{fmt.price(cur.last_price)}</dd>
                      </div>
                      <div>
                        <dt>Expected against the market</dt>
                        <dd className={`num ${(cur.expected_move_pct ?? 0) >= 0 ? "up" : "down"}`}>{fmt.pct(cur.expected_move_pct, 3)}</dd>
                      </div>
                      <div>
                        <dt>Model right on unseen data</dt>
                        <dd className="num">{fmt.prob(cur.model_signal_accuracy ?? cur.model_accuracy)}</dd>
                      </div>
                    </dl>
                  </section>

                  {cur.readings?.length ? (
                    <section>
                      <h3>What the model is reading</h3>
                      <ul className="readings">
                        {cur.readings.map((r) => (
                          <li key={r.label}>
                            <span>{r.label}</span>
                            <b className="num">{r.value}</b>
                            <em>{r.note}</em>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ) : null}

                  {tr && (
                    <section>
                      <h3>Its last {tr.items.length} calls on {symbol}</h3>
                      <div className="calls-strip" role="img" aria-label={`${tr.oos_hits} right out of ${tr.oos_signals} scored calls`}>
                        {tr.items.map((it) => (
                          <i
                            key={it.time}
                            className={`${it.hit == null ? "" : it.hit ? "hit" : "miss"} ${it.in_sample ? "old" : ""}`}
                            title={`${fmt.dateTime(it.time)}: called ${it.signal === "BUY" ? "up" : it.signal === "SELL" ? "down" : "flat"} at ${fmt.prob(
                              it.prob_up,
                            )}, moved ${fmt.pct(it.actual_move_pct)}`}
                          />
                        ))}
                      </div>
                      <p className="note">
                        {tr.oos_hit_rate != null
                          ? `${tr.oos_hits} of ${tr.oos_signals} right (${fmt.prob(tr.oos_hit_rate)}) on candles the model never trained on. `
                          : "None of these candles are new to the model yet, so they are shown faded. "}
                        Green was right, red was wrong, grey made no call.
                      </p>
                    </section>
                  )}
                </>
              )}
            </>
          )}
        </div>
      </aside>
    </>
  );
}
