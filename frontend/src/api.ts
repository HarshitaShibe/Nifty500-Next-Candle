import type { BacktestResult, FundamentalsResponse, Interval, LiveStats, ScanSnapshot, StockDetail } from "./types";

const BASE = import.meta.env.VITE_API_BASE ?? "";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  scan: (interval: Interval) => get<ScanSnapshot>(`/api/scan?interval=${interval}`),
  stock: (symbol: string) => get<StockDetail>(`/api/stock/${encodeURIComponent(symbol)}?history=30`),
  live: (interval: Interval) => get<LiveStats>(`/api/live?interval=${interval}`),
  backtest: (interval: Interval) => get<BacktestResult>(`/api/backtest?interval=${interval}`),
  fundamentals: () => get<FundamentalsResponse>("/api/fundamentals"),
};

/** localStorage that never throws (private mode, disabled storage, etc.) */
export const store = {
  get<T>(key: string, fallback: T): T {
    try {
      const v = window.localStorage.getItem(key);
      return v == null ? fallback : (JSON.parse(v) as T);
    } catch {
      return fallback;
    }
  },
  set(key: string, value: unknown) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* ignore */
    }
  },
};

export const fmt = {
  pct: (v: number | null | undefined, d = 2) =>
    v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`,
  price: (v: number | null | undefined) =>
    v == null ? "—" : v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  prob: (v: number | null | undefined, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`),
  time: (iso?: string) =>
    iso
      ? new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" })
      : "—",
  dateTime: (iso?: string) =>
    iso
      ? new Date(iso).toLocaleString("en-IN", {
          day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata",
        })
      : "—",
  date: (iso?: string) =>
    iso ? new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short", timeZone: "Asia/Kolkata" }) : "—",
};

/** How far a probability sits from 50%, scaled so 25 points away fills the meter (0..1). */
export const lean = (p: number) => Math.min(Math.abs(p - 0.5) / 0.25, 1);

export function targetLabel(interval: Interval, start?: string, end?: string) {
  if (!start) return "—";
  return interval === "1d" ? fmt.date(start) : `${fmt.time(start)}–${fmt.time(end)}`;
}
