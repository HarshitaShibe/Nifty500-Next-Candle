import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmt, store } from "./api";
import type { Interval, ScanSnapshot } from "./types";
import Header, { type View } from "./components/Header";
import SummaryStrip from "./components/SummaryStrip";
import ScannerTable from "./components/ScannerTable";
import StockPanel from "./components/StockPanel";
import TopPicks from "./components/TopPicks";
import PerformanceView from "./components/PerformanceView";
import WhenToBuy from "./components/WhenToBuy";
import WhatToBuy from "./components/WhatToBuy";

const POLL_MS = 15_000;
const ALERT_CONFIDENCE = 0.3; // P(up) >= 65% or <= 35%

export default function App() {
  const [interval, setInterval_] = useState<Interval>(() => store.get<Interval>("interval", "15m"));
  const [snap, setSnap] = useState<ScanSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [view, setView] = useState<View>("forecast");
  const [watch, setWatch] = useState<Set<string>>(() => new Set(store.get<string[]>("watchlist", [])));
  const [alerts, setAlerts] = useState<boolean>(() => store.get("alerts", false));
  const alerted = useRef<Set<string>>(new Set());
  const timer = useRef<number>();

  const pickInterval = (iv: Interval) => {
    setInterval_(iv);
    store.set("interval", iv);
  };

  const toggleWatch = useCallback(
    (sym: string) =>
      setWatch((w) => {
        const n = new Set(w);
        if (n.has(sym)) n.delete(sym);
        else n.add(sym);
        store.set("watchlist", [...n]);
        return n;
      }),
    [],
  );
  const closePanel = useCallback(() => setSelected(null), []);

  const toggleAlerts = async () => {
    if (!alerts && "Notification" in window && Notification.permission !== "granted") {
      const p = await Notification.requestPermission();
      if (p !== "granted") return;
    }
    setAlerts(!alerts);
    store.set("alerts", !alerts);
  };

  // Browser alerts: strong calls, plus any UP/DOWN call on a watchlist stock
  useEffect(() => {
    if (!alerts || !snap || snap.status !== "ready" || !("Notification" in window)) return;
    if (Notification.permission !== "granted") return;
    const fresh = snap.rows.filter((r) => {
      const key = `${snap.interval}|${r.symbol}|${r.last_bar}`;
      const strong = r.confidence >= ALERT_CONFIDENCE;
      const watched = watch.has(r.symbol) && r.signal !== "NEUTRAL";
      if (!(strong || watched) || alerted.current.has(key)) return false;
      alerted.current.add(key);
      return true;
    });
    if (!fresh.length) return;
    const first = alerted.current.size === fresh.length; // don't spam on the very first load
    const top = fresh.sort((a, b) => b.confidence - a.confidence).slice(0, first ? 1 : 3);
    for (const r of top) {
      new Notification(`${r.symbol} likely ${r.signal === "BUY" ? "higher" : "lower"}: ${fmt.prob(r.signal === "BUY" ? r.prob_up : 1 - r.prob_up)}`, {
        body: `Next ${snap.interval} candle, ${r.name}${fresh.length > top.length ? ` (and ${fresh.length - top.length} more)` : ""}`,
        tag: `${snap.interval}-${r.symbol}`,
      });
    }
  }, [snap, alerts, watch]);

  const load = useCallback(async (iv: Interval) => {
    try {
      const s = await api.scan(iv);
      setSnap((prev) => (s.status === "loading" && prev?.interval === iv ? prev : s));
      setError(s.status === "error" ? s.error ?? "The scan failed." : null);
      // poll faster while the backend is warming up
      const next = s.status === "loading" || s.refreshing ? 4_000 : POLL_MS;
      timer.current = window.setTimeout(() => load(iv), next);
    } catch (e) {
      setError(`The forecasting service is not answering (${(e as Error).message}). Check that the backend window is running.`);
      timer.current = window.setTimeout(() => load(iv), POLL_MS);
    }
  }, []);

  useEffect(() => {
    setSnap(null);
    load(interval);
    return () => window.clearTimeout(timer.current);
  }, [interval, load]);

  return (
    <div className="app">
      <Header
        interval={interval}
        onInterval={pickInterval}
        view={view}
        onView={setView}
        alerts={alerts}
        onToggleAlerts={toggleAlerts}
      />
      <main className="wrap">
        {view === "forecast" ? (
          <>
            <div className="hero">
              <SummaryStrip snap={snap} interval={interval} error={error} selected={selected} watch={watch} onSelect={setSelected} />
              <TopPicks snap={snap} onSelect={setSelected} />
            </div>
            <ScannerTable
              snap={snap}
              interval={interval}
              selected={selected}
              onSelect={setSelected}
              watch={watch}
              onToggleWatch={toggleWatch}
            />
          </>
        ) : view === "when" ? (
          <WhenToBuy snap={snap} interval={interval} onSelect={setSelected} />
        ) : view === "what" ? (
          <WhatToBuy onSelect={setSelected} />
        ) : (
          <PerformanceView interval={interval} />
        )}
      </main>
      {selected && (
        <StockPanel
          symbol={selected}
          focus={interval}
          onClose={closePanel}
          watched={watch.has(selected)}
          onToggleWatch={toggleWatch}
        />
      )}
      <footer className="footer">
        <div className="wrap">
          <p>
            Forecasts are statistical estimates for research and learning, not investment advice.
            <br />
            Market data from Yahoo Finance (NSE).
          </p>
          <p>
            Designed and built by{" "}
            <a href="https://www.linkedin.com/in/harshita-shibe-a53488327/" target="_blank" rel="noreferrer">
              Harshita Shibe
            </a>
          </p>
        </div>
      </footer>
    </div>
  );
}
