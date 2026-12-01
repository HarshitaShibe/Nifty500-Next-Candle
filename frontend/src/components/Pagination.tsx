import { ChevronLeft, ChevronRight } from "./icons";

interface Props {
  page: number; // 1-based
  pages: number;
  onPage: (p: number) => void;
}

/** Page numbers to show: first, last, current ± 1, with a gap marker. e.g. 1 2 3 … 21 */
function pageItems(page: number, pages: number): (number | "gap")[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const set = new Set([1, pages, page - 1, page, page + 1]);
  if (page <= 3) [2, 3].forEach((p) => set.add(p));
  if (page >= pages - 2) [pages - 1, pages - 2].forEach((p) => set.add(p));
  const nums = [...set].filter((p) => p >= 1 && p <= pages).sort((a, b) => a - b);
  const out: (number | "gap")[] = [];
  nums.forEach((p, i) => {
    if (i && p - nums[i - 1] > 1) out.push("gap");
    out.push(p);
  });
  return out;
}

export default function Pagination({ page, pages, onPage }: Props) {
  if (pages <= 1) return null;
  return (
    <nav className="pagination" aria-label="Pages">
      <button className="pg-nav" disabled={page === 1} onClick={() => onPage(page - 1)} aria-label="Previous page">
        <ChevronLeft size={14} />
        <span className="lbl">Previous</span>
      </button>
      <div className="pg-pages">
        {pageItems(page, pages).map((p, i) =>
          p === "gap" ? (
            <span key={`g${i}`} className="pg-gap" aria-hidden>
              …
            </span>
          ) : (
            <button
              key={p}
              className="pg-btn num"
              aria-current={p === page ? "page" : undefined}
              aria-label={`Page ${p}`}
              onClick={() => onPage(p)}
            >
              {p}
            </button>
          ),
        )}
      </div>
      <button className="pg-nav" disabled={page === pages} onClick={() => onPage(page + 1)} aria-label="Next page">
        <span className="lbl">Next</span>
        <ChevronRight size={14} />
      </button>
    </nav>
  );
}
