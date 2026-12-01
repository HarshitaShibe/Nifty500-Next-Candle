export type Interval = "5m" | "15m" | "1h" | "1d";
export type Signal = "BUY" | "SELL" | "NEUTRAL";

export interface ModelMetrics {
  accuracy: number;
  baseline_accuracy: number;
  auc: number;
  signal_coverage: number;
  signal_accuracy: number;
  avg_signal_return_bps: number;
  avg_abs_move_bps: number;
  n_test: number;
  n_train: number;
  n_symbols: number;
  test_start: string;
  test_end: string;
  top_features: string[];
  accuracy_big_moves?: number | null;
  rank_spread_bps?: number | null;
  buy_threshold?: number;
  sell_threshold?: number;
  threshold_rule?: string;
  calibration?: {
    bins: { predicted: number; actual: number; n: number }[];
    brier: number;
    brier_baseline: number;
    mean_gap: number;
  };
  walk_forward?: WalkForwardFold[];
  walk_forward_beats_baseline?: number;
}

export interface WalkForwardFold {
  fold: number;
  start: string;
  end: string;
  threshold: number;
  n_test: number;
  n_calls: number;
  accuracy: number;
  signal_accuracy: number | null;
  baseline_accuracy: number;
  auc: number | null;
  coverage: number;
  net_bps_per_call: number | null;
}

export interface LiveScore {
  calls: number;
  hits: number;
  hit_rate: number | null;
  avg_return_bps: number | null;
  pending: number;
}

export interface LiveCall {
  symbol: string;
  signal: Signal;
  prob_up: number;
  actual_move_pct: number;
  hit: boolean;
  target_start: string;
}

export interface LiveStats {
  interval: Interval;
  logging_since: string | null;
  today: LiveScore;
  all_time: LiveScore;
  recent: LiveCall[];
}

export interface StrategySummary {
  total_return_pct: number;
  avg_per_bar_bps: number;
  win_rate: number;
  max_drawdown_pct: number;
  sharpe: number;
  n_bars: number;
}

export interface Strategy {
  label: string;
  summary: StrategySummary;
  curve: [string, number][];
}

export interface BacktestResult {
  interval: Interval;
  metrics: ModelMetrics;
  cost_bps?: number;
  start?: string;
  end?: string;
  strategies?: Record<string, Strategy>;
}

export interface ScanRow {
  symbol: string;
  name: string;
  industry: string;
  last_price: number | null;
  bar_change_pct: number | null;
  prob_up: number;
  signal: Signal;
  confidence: number;
  expected_move_pct: number | null;
  last_bar: string;
  target_bar_start: string;
  target_bar_end: string;
}

export interface ScanSnapshot {
  interval: Interval;
  status: "ready" | "loading" | "error";
  error?: string;
  refreshing?: boolean;
  updated_at?: string;
  compute_seconds?: number;
  market?: { open: boolean; now_ist: string };
  universe_size?: number;
  n_predicted?: number;
  counts?: Record<Signal, number>;
  model?: { trained_until: string; metrics: ModelMetrics };
  live?: LiveStats | null;
  rows: ScanRow[];
}

export interface Reading {
  label: string;
  value: string;
  note: string;
}

export interface TrackItem {
  time: string;
  prob_up: number;
  signal: Signal;
  actual_move_pct: number | null;
  hit: boolean | null;
  in_sample: boolean;
}

export interface TimeframeDetail extends Partial<ScanRow> {
  available: boolean;
  reason?: string;
  readings?: Reading[];
  track_record?: {
    items: TrackItem[];
    oos_signals: number;
    oos_hits: number;
    oos_hit_rate: number | null;
  };
  model_accuracy?: number | null;
  model_signal_accuracy?: number | null;
}

export interface StockDetail {
  symbol: string;
  name: string;
  industry: string;
  market: { open: boolean; now_ist: string };
  timeframes: Record<Interval, TimeframeDetail>;
  consensus: {
    votes: Record<Signal, number>;
    avg_prob_up: number | null;
    signal: Signal | null;
  };
}
