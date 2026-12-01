import { useEffect, useState } from "react";
import { store } from "../api";
import type { Interval } from "../types";
import { Bell, Mark, Moon, Sun } from "./icons";

type Theme = "dark" | "light";
export type View = "forecast" | "when" | "what" | "record";

const VIEWS: { id: View; label: string }[] = [
  { id: "forecast", label: "Forecast" },
  { id: "when", label: "When to buy" },
  { id: "what", label: "What to buy" },
  { id: "record", label: "Track record" },
];

export const HORIZONS: { id: Interval; label: string; hint: string }[] = [
  { id: "5m", label: "5 min", hint: "75 a session" },
  { id: "15m", label: "15 min", hint: "25 a session" },
  { id: "1h", label: "1 hour", hint: "7 a session" },
  { id: "1d", label: "1 day", hint: "1 a session" },
];

const OPEN = 9 * 60 + 15; // 09:15
const CLOSE = 15 * 60 + 30; // 15:30

function initialTheme(): Theme {
  const saved = store.get<Theme | null>("theme", null);
  if (saved) return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function istParts(d: Date) {
  const ist = new Date(d.toLocaleString("en-US", { timeZone: "Asia/Kolkata" }));
  return { mins: ist.getHours() * 60 + ist.getMinutes() + ist.getSeconds() / 60, day: ist.getDay(), ist };
}

function sessionState(d: Date) {
  const { mins, day, ist } = istParts(d);
  const weekday = day >= 1 && day <= 5;
  if (weekday && mins >= OPEN && mins <= CLOSE) {
    const left = Math.round(CLOSE - mins);
    return { live: true, pos: (mins - OPEN) / (CLOSE - OPEN), note: `${Math.floor(left / 60)}h ${left % 60}m to the close` };
  }
  // next session
  const next = new Date(ist);
  if (weekday && mins < OPEN) {
    return { live: false, pos: 0, note: "Opens at 09:15 today" };
  }
  do next.setDate(next.getDate() + 1);
  while (next.getDay() === 0 || next.getDay() === 6);
  const name = next.toLocaleDateString("en-IN", { weekday: "long" });
  return { live: false, pos: weekday ? 1 : 0, note: `Closed. Opens ${name} at 09:15` };
}

function SessionRail({ now }: { now: Date }) {
  const s = sessionState(now);
  const ticks = [
    { t: OPEN, label: "09:15", cls: "start" },
    { t: 600, label: "10:00" },
    { t: 660, label: "11:00" },
    { t: 720, label: "12:00" },
    { t: 780, label: "13:00" },
    { t: 840, label: "14:00" },
    { t: 900, label: "15:00" },
    { t: CLOSE, label: "15:30", cls: "end" },
  ];
  const pct = (t: number) => `${((t - OPEN) / (CLOSE - OPEN)) * 100}%`;
  return (
    <div className="rail" aria-label={`Trading session. ${s.note}`}>
      <div className="rail-track" aria-hidden>
        <div className="rail-line" />
        <div className="rail-done" style={{ width: `${s.pos * 100}%` }} />
        {ticks.map((k) => (
          <div key={k.label} className={`rail-tick ${k.cls ?? ""}`} style={{ left: pct(k.t) }}>
            <span>{k.label}</span>
          </div>
        ))}
        <div className={`rail-now ${s.live ? "live" : ""}`} style={{ left: `${s.pos * 100}%` }} />
      </div>
      <div className="rail-clock">
        <b className="num">{now.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour12: false })}</b>
        <span>{s.live ? `NSE open, ${s.note}` : s.note}</span>
      </div>
    </div>
  );
}

interface Props {
  interval: Interval;
  onInterval: (i: Interval) => void;
  view: View;
  onView: (v: View) => void;
  alerts: boolean;
  onToggleAlerts: () => void;
}

export default function Header({ interval, onInterval, view, onView, alerts, onToggleAlerts }: Props) {
  const [now, setNow] = useState(new Date());
  const [theme, setTheme] = useState<Theme>(initialTheme);

  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(t);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    store.set("theme", theme);
  }, [theme]);

  return (
    <header className="masthead">
      <div className="wrap">
        <div className="mast-top">
          <a className="wordmark" href="/" aria-label="Next Candle home">
            <Mark />
            <span>
              <b>Next Candle</b>
              <span className="tag">Forecasts for the Nifty 500</span>
            </span>
          </a>
          <nav className="views" aria-label="Sections">
            {VIEWS.map((v) => (
              <button key={v.id} className="view-tab" aria-current={view === v.id ? "page" : undefined} onClick={() => onView(v.id)}>
                {v.label}
              </button>
            ))}
          </nav>
          <div className="mast-tools">
            <button className="tool-btn" aria-pressed={alerts} onClick={onToggleAlerts} title="Browser notifications for strong calls and watchlist signals">
              <Bell off={!alerts} />
              <span className="lbl">{alerts ? "Alerts on" : "Alerts off"}</span>
            </button>
            <button
              className="tool-btn"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              aria-label={theme === "dark" ? "Switch to day theme" : "Switch to night theme"}
            >
              {theme === "dark" ? <Sun /> : <Moon />}
              <span className="lbl">{theme === "dark" ? "Day" : "Night"}</span>
            </button>
          </div>
        </div>
        <div className="mast-bottom">
          <div className="horizon-select" role="group" aria-label="Forecast horizon">
            {HORIZONS.map((h) => (
              <button key={h.id} aria-pressed={interval === h.id} onClick={() => onInterval(h.id)}>
                {h.label}
                <small>{h.hint}</small>
              </button>
            ))}
          </div>
          <SessionRail now={now} />
        </div>
      </div>
    </header>
  );
}
