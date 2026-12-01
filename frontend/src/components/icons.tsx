/* Small hand-drawn icon set, 1.6px strokes on a 16px grid. */
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };

const base = (size = 16): SVGProps<SVGSVGElement> => ({
  width: size,
  height: size,
  viewBox: "0 0 16 16",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.6,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
  focusable: false,
});

/** The logo: one candlestick split in time, on a paper tile. The lower half has
    happened (solid ink); the upper half is the next candle, still being drawn
    (an open, dashed outline in the "up" green). */
export const Mark = ({ size = 34 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 34 34" aria-hidden focusable="false">
    <rect width="34" height="34" rx="8" fill="#E6E9EC" />
    <path d="M17 4.5v5" stroke="#137254" strokeWidth="2.2" strokeLinecap="round" strokeDasharray="1.8 2.2" />
    <rect x="9.5" y="10" width="15" height="7.5" rx="1.6" fill="none" stroke="#137254" strokeWidth="2.2" strokeDasharray="4 2.4" />
    <rect x="9.5" y="17.5" width="15" height="8" rx="1.6" fill="#172033" />
    <path d="M17 25.5v4.5" stroke="#172033" strokeWidth="2.2" strokeLinecap="round" />
  </svg>
);

export const Up = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="M8 13V3.5M3.8 7.6 8 3.4l4.2 4.2" />
  </svg>
);
export const Down = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="M8 3v9.5M3.8 8.4 8 12.6l4.2-4.2" />
  </svg>
);
export const Flat = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="M3 8h10" />
  </svg>
);
export const Star = ({ size, filled, ...p }: P & { filled?: boolean }) => (
  <svg {...base(size)} {...p} fill={filled ? "currentColor" : "none"}>
    <path d="m8 2.3 1.75 3.6 3.95.55-2.87 2.77.7 3.93L8 11.3l-3.53 1.85.7-3.93L2.3 6.45l3.95-.55Z" />
  </svg>
);
export const Bell = ({ size, off, ...p }: P & { off?: boolean }) => (
  <svg {...base(size)} {...p}>
    <path d="M4 11.5V7.3a4 4 0 0 1 8 0v4.2l1 1H3Z" />
    <path d="M6.6 14.2a1.6 1.6 0 0 0 2.8 0" />
    {off && <path d="M2.5 2.5 13.5 13.5" />}
  </svg>
);
export const Sun = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <circle cx="8" cy="8" r="2.9" />
    <path d="M8 1.6v1.5M8 12.9v1.5M1.6 8h1.5M12.9 8h1.5M3.5 3.5l1 1M11.5 11.5l1 1M3.5 12.5l1-1M11.5 4.5l1-1" />
  </svg>
);
export const Moon = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="M13 9.6A5.5 5.5 0 0 1 6.4 3a5.5 5.5 0 1 0 6.6 6.6Z" />
  </svg>
);
export const Close = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="m4 4 8 8M12 4l-8 8" />
  </svg>
);
export const Search = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <circle cx="7" cy="7" r="4.3" />
    <path d="m10.3 10.3 3.3 3.3" />
  </svg>
);
export const ChevronLeft = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="M10 3.5 5.5 8l4.5 4.5" />
  </svg>
);
export const ChevronRight = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}>
    <path d="M6 3.5 10.5 8 6 12.5" />
  </svg>
);

export function SignalIcon({ s, size = 14 }: { s: "BUY" | "SELL" | "NEUTRAL"; size?: number }) {
  return s === "BUY" ? <Up size={size} /> : s === "SELL" ? <Down size={size} /> : <Flat size={size} />;
}
