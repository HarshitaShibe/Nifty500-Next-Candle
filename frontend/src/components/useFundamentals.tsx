import { useEffect, useState } from "react";
import { api } from "../api";
import type { FundamentalsResponse, FundRow } from "../types";

/** Fundamentals for the whole universe; polls faster while the background fetch is running. */
export function useFundamentals() {
  const [data, setData] = useState<FundamentalsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: number;
    const load = () =>
      api
        .fundamentals()
        .then((d) => {
          if (!alive) return;
          setData(d);
          setError(null);
          timer = window.setTimeout(load, d.status.running ? 20_000 : 300_000);
        })
        .catch((e: Error) => {
          if (!alive) return;
          setError(e.message);
          timer = window.setTimeout(load, 30_000);
        });
    load();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, []);

  const bySymbol = new Map<string, FundRow>((data?.rows ?? []).map((r) => [r.symbol, r]));
  return { data, error, bySymbol };
}

export function GradeBadge({ row }: { row?: FundRow | null }) {
  if (!row || !row.grade) return <span className="grade none" title="Fundamentals not checked yet">–</span>;
  return (
    <span className={`grade g${row.grade}`} title={`${row.passed} of ${row.judged} fundamental checks passed`}>
      {row.grade}
    </span>
  );
}
