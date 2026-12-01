import { Fragment, useMemo, useState } from "react";
import type { FundCheck, FundRow } from "../types";
import { Search } from "./icons";
import Pagination from "./Pagination";
import { GradeBadge, useFundamentals } from "./useFundamentals";

/* "What to buy": thirteen fundamental checks for every stock, read at a glance. */

const PAGE = 25;
type Grade = "ALL" | "A" | "B" | "C" | "D";

function fmtVal(key: string, v: FundCheck["value"]) {
  if (v == null) return "no data";
  if (typeof v === "string") return v;
  if (["roe", "roce", "revenue_cagr", "eps_cagr", "promoter", "institutions"].includes(key)) return `${v}%`;
  if (key === "icr") return `${v}×`;
  if (key === "fcf") return `₹${Math.round(v).toLocaleString("en-IN")} cr`;
  return String(v);
}

function Dot({ c, label }: { c?: FundCheck; label: string }) {
  const cls = !c || c.pass == null ? "na" : c.pass ? "pass" : "fail";
  return <i className={`fdot ${cls}`} title={`${label}: ${!c ? "no data" : c.pass == null ? c.rule : c.pass ? "passes" : "fails"}`} />;
}

export default function WhatToBuy({ onSelect }: { onSelect: (s: string) => void }) {
  const { data, error } = useFundamentals();
  const [grade, setGrade] = useState<Grade>("ALL");
  const [sector, setSector] = useState("ALL");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);

  const rows = data?.rows ?? [];
  const checks = data?.checks ?? [];
  const groups = data?.groups ?? {};
  const sectors = useMemo(() => Array.from(new Set(rows.map((r) => r.industry).filter(Boolean))).sort(), [rows]);
  const counts = useMemo(() => {
    const c: Record<Grade, number> = { ALL: rows.length, A: 0, B: 0, C: 0, D: 0 };
    rows.forEach((r) => r.grade && (c[r.grade] += 1));
    return c;
  }, [rows]);

  const view = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return rows.filter(
      (r) =>
        (grade === "ALL" || r.grade === grade) &&
        (sector === "ALL" || r.industry === sector) &&
        (!needle || r.symbol.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle)),
    );
  }, [rows, grade, sector, q]);
  const pages = Math.max(1, Math.ceil(view.length / PAGE));
  const cur = Math.min(page, pages);
  const pageRows = view.slice((cur - 1) * PAGE, cur * PAGE);
  const st = data?.status;
  const R = data?.rules;

  return (
    <div className="report">
      <section className="report-lead">
        <div>
          <h2>
            {rows.length
              ? `${counts.A} stocks pass at least 80% of the fundamental checks, and ${counts.B} more pass 60%.`
              : "Gathering company financials…"}
          </h2>
          <p>
            Thirteen checks on profitability, growth, balance sheet strength, valuation and ownership, so a stock can be judged
            without reading its annual report. Banks and NBFCs skip the checks that don't apply to lenders.
            {st?.running && ` Still collecting: ${st.done} of ${st.total} stocks checked so far; the list fills in as it goes.`}
          </p>
          {error && <p className="error-note">{error}</p>}
        </div>
        <div>
          {R ? (
            <dl>
              <div><dt>Return on equity</dt><dd>&gt; {R.roe_min}%<small>ROCE &gt; {R.roce_min}%</small></dd></div>
              <div><dt>Growth, a year</dt><dd>≥ {R.revenue_cagr_min}%<small>revenue and EPS CAGR</small></dd></div>
              <div><dt>Debt to equity</dt><dd>&lt; {R.de_max}<small>interest cover &gt; {R.icr_min}×</small></dd></div>
              <div><dt>Valuation</dt><dd>P/E &lt; {R.pe_max}<small>PEG &lt; {R.peg_max}, promoters ≥ {R.promoter_min}%</small></dd></div>
            </dl>
          ) : (
            <p className="note">Loading the checklist…</p>
          )}
        </div>
      </section>

      <section className="ledger" style={{ marginTop: 0 }}>
        <div className="controls">
          <label className="search">
            <Search />
            <span className="sr-only">Search stocks</span>
            <input placeholder="Find a stock or company" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </label>
          <div className="filters" role="group" aria-label="Grade">
            {(["ALL", "A", "B", "C", "D"] as Grade[]).map((g) => (
              <button key={g} className="filter" aria-pressed={grade === g} onClick={() => { setGrade(g); setPage(1); }}>
                {g === "ALL" ? "All grades" : `Grade ${g}`}
                <em className="num">{counts[g]}</em>
              </button>
            ))}
          </div>
          <select className="select" value={sector} onChange={(e) => { setSector(e.target.value); setPage(1); }} aria-label="Sector">
            <option value="ALL">All sectors</option>
            {sectors.map((s) => <option key={s}>{s}</option>)}
          </select>
        </div>

        {!rows.length ? (
          <div className="loading-rows" aria-hidden>{[0, 1, 2, 3].map((i) => <i key={i} />)}</div>
        ) : (
          <>
            <div className="table-scroll">
              <table className="fund-table">
                <thead>
                  <tr>
                    <th>Stock</th>
                    <th className="r">Grade</th>
                    {Object.entries(groups).map(([g, label]) => (
                      <th key={g} className="hide-sm" title={label}>{label.split(" and ")[0]}</th>
                    ))}
                    <th className="r hide-md">ROE</th>
                    <th className="r hide-md">Revenue CAGR</th>
                    <th className="r hide-md">D/E</th>
                    <th className="r hide-md">P/E</th>
                    <th className="r hide-md">Promoters</th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((r: FundRow) => (
                    <Fragment key={r.symbol}>
                      <tr className={open === r.symbol ? "is-picked" : ""} onClick={() => setOpen(open === r.symbol ? null : r.symbol)} aria-expanded={open === r.symbol}>
                        <td className="stock-cell">
                          <span className="sym">{r.symbol}</span>
                          <div className="co">{r.industry}</div>
                        </td>
                        <td className="r">
                          <span className="grade-cell">
                            <GradeBadge row={r} />
                            <small className="num">{r.passed}/{r.judged}</small>
                          </span>
                        </td>
                        {Object.keys(groups).map((g) => (
                          <td key={g} className="hide-sm">
                            <span className="fdots">
                              {checks.filter((c) => c.group === g).map((c) => <Dot key={c.key} c={r.checks[c.key]} label={c.label} />)}
                            </span>
                          </td>
                        ))}
                        <td className="r num hide-md">{fmtVal("roe", r.checks.roe?.value)}</td>
                        <td className="r num hide-md">{fmtVal("revenue_cagr", r.checks.revenue_cagr?.value)}</td>
                        <td className="r num hide-md">{r.checks.de?.pass == null && r.checks.de?.rule.includes("lenders") ? "–" : fmtVal("de", r.checks.de?.value)}</td>
                        <td className="r num hide-md">{fmtVal("pe", r.checks.pe?.value)}</td>
                        <td className="r num hide-md">{fmtVal("promoter", r.checks.promoter?.value)}</td>
                      </tr>
                      {open === r.symbol && (
                        <tr className="fund-detail">
                          <td colSpan={99}>
                            <div className="fund-detail-grid">
                              {Object.entries(groups).map(([g, label]) => (
                                <div key={g}>
                                  <h4>{label}</h4>
                                  <ul>
                                    {checks.filter((c) => c.group === g).map((c) => {
                                      const ch = r.checks[c.key];
                                      return (
                                        <li key={c.key} className={!ch || ch.pass == null ? "na" : ch.pass ? "pass" : "fail"}>
                                          <span>{c.label}</span>
                                          <b className="num">{fmtVal(c.key, ch?.value ?? null)}</b>
                                          <em>{ch?.rule}</em>
                                        </li>
                                      );
                                    })}
                                  </ul>
                                </div>
                              ))}
                            </div>
                            <button className="more-btn" onClick={(e) => { e.stopPropagation(); onSelect(r.symbol); }}>
                              Open {r.symbol} forecast
                            </button>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="ledger-foot">
              <span><b className="num">{view.length}</b> stocks, best first. Click a row for the details.</span>
              <Pagination page={cur} pages={pages} onPage={setPage} />
              <span className="faint">Source: annual reports via Yahoo Finance</span>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
