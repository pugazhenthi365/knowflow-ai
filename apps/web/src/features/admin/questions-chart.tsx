import { useEffect, useRef, useState } from "react";

import { plural } from "@/lib/format";

interface Day {
  day: string;
  questions: number;
}

const HEIGHT = 190;
const LEFT = 36;
const TOP = 22;
const BOTTOM = 26;
const PLOT = HEIGHT - TOP - BOTTOM;

const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });

/** A clean axis maximum with an integer midpoint: 2, 4, 10, 20, 40, 100... */
export function axisMax(value: number): number {
  if (value <= 2) return 2;
  const magnitude = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 2, 4, 10]) {
    const candidate = step * magnitude;
    if (candidate >= value && candidate % 2 === 0) return candidate;
  }
  return 10 * magnitude;
}

/** Square at the baseline, 4px rounded at the data end. */
function column(x: number, y: number, width: number, height: number): string {
  const r = Math.min(4, height, width / 2);
  return `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`;
}

/** Questions per day. One series, so the heading names it; the table holds every value. */
export function QuestionsChart({ days }: { days: Day[] }) {
  const container = useRef<HTMLDivElement>(null);
  // Drawn at the real width, so labels keep their size on every screen.
  const [chartWidth, setChartWidth] = useState(700);
  useEffect(() => {
    if (!container.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry && entry.contentRect.width > 0) setChartWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, []);
  const [hover, setHover] = useState<number | null>(null);
  const max = axisMax(Math.max(...days.map((d) => d.questions)));
  const band = (chartWidth - LEFT) / days.length;
  const width = Math.min(24, band * 0.6);
  const yOf = (value: number) => TOP + PLOT - (value / max) * PLOT;
  const active = hover === null ? undefined : days[hover];
  return (
    <figure className="flex flex-col gap-2">
      <div ref={container}>
        <svg viewBox={`0 0 ${chartWidth} ${HEIGHT}`} className="w-full" role="img" aria-label="Questions per day, last 14 days. The table below has the numbers.">
          {[0, max / 2, max].map((tick) => (
            <g key={tick}>
              <line x1={LEFT} x2={chartWidth} y1={yOf(tick)} y2={yOf(tick)} className="stroke-border" strokeWidth={1} />
              <text x={LEFT - 8} y={yOf(tick) + 4} textAnchor="end" className="fill-muted-foreground text-[12px] tabular-nums">
                {tick}
              </text>
            </g>
          ))}
          {days.map((d, i) => {
            const x = LEFT + i * band + (band - width) / 2;
            return (
              <g key={d.day} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}>
                <rect x={LEFT + i * band} y={TOP} width={band} height={PLOT} fill="transparent" />
                {d.questions > 0 && (
                  <path d={column(x, yOf(d.questions), width, TOP + PLOT - yOf(d.questions))} className={hover === i ? "fill-primary/80" : "fill-primary"} />
                )}
                {hover === i && (
                  <text x={x + width / 2} y={yOf(d.questions) - 7} textAnchor="middle" className="fill-foreground text-[13px] font-semibold">
                    {d.questions}
                  </text>
                )}
                {(i === 0 || i === days.length - 1 || i === 7) && (
                  <text
                    x={i === days.length - 1 ? chartWidth : x + width / 2}
                    y={HEIGHT - 6}
                    textAnchor={i === days.length - 1 ? "end" : "middle"}
                    className="fill-muted-foreground text-[12px]"
                  >
                    {shortDay(d.day)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
      <figcaption className="min-h-5 text-xs text-muted-foreground">
        {active ? `${shortDay(active.day)}: ${plural(active.questions, "question")}` : "Days are in UTC."}
      </figcaption>
      <details className="text-sm">
        <summary className="cursor-pointer text-xs font-medium text-muted-foreground">Show as table</summary>
        <table className="mt-2 w-full max-w-xs text-left text-sm">
          <thead>
            <tr>
              <th scope="col" className="py-1 font-medium">Day</th>
              <th scope="col" className="py-1 text-right font-medium">Questions</th>
            </tr>
          </thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.day} className="border-t">
                <td className="py-1">{shortDay(d.day)}</td>
                <td className="py-1 text-right tabular-nums">{d.questions}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
