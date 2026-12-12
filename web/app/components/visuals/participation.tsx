"use client";

import { useId, useState, type PointerEvent } from "react";
import type { StYfiSnapshotPoint } from "../../hooks/use-styfi-data";
import { formatPct, formatUtcDay, formatUtcMonthDay } from "../../lib/format";
import { chartKeyIndex } from "./utils";

const amount = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const rounded = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

export function ParticipationChart({ snapshots, compact = false }: { snapshots: StYfiSnapshotPoint[]; compact?: boolean }) {
  const [index, setIndex] = useState<number | null>(null);
  const gradient = useId();
  const points = snapshots.flatMap(row => row.observed_at && row.combined_staked != null
    ? [{ time: Date.parse(row.observed_at), day: formatUtcMonthDay(row.observed_at), value: row.combined_staked, stake: row.styfi_staked }]
    : []);
  const first = points[0], last = points.at(-1);
  if (!last || last.time <= first.time) return <p>Participation history unavailable</p>;

  const values = points.map(point => point.value);
  const low = Math.min(...values), high = Math.max(...values);
  const step = Math.max(0.01, (high - low) / 4);
  const scale = 10 ** Math.floor(Math.log10(step));
  const tick = ([1, 2, 2.5, 5, 10].find(value => value * scale >= step) ?? 10) * scale;
  const min = Math.floor(low / tick) * tick;
  const max = Math.max(min + tick, Math.ceil(high / tick) * tick);
  const ticks = Array.from({ length: Math.round((max - min) / tick) + 1 }, (_, i) => min + tick * i);
  const x = (time: number) => 100 * (time - first.time) / (last.time - first.time);
  const y = (value: number) => 100 * (max - value) / (max - min);
  const line = points.map(point => `${x(point.time)},${y(point.value)}`).join(" ");
  const change = last.value - first.value;
  const selected = index == null ? null : points[index];
  const jump = points.reduce((best, point, i) => {
    const prev = points[i - 1];
    if (!prev || point.stake == null || prev.stake == null || point.time - prev.time > 36 * 3600000) return best;
    const delta = point.stake - prev.stake;
    return Math.abs(delta) > Math.abs(best.delta) ? { delta, point } : best;
  }, { delta: 0, point: first });
  const readout = (i: number) => `${points[i].day} · ${amount.format(points[i].value)} YFI`;
  const active = selected && index != null ? index : points.length - 1;
  const focus = points[active];

  function inspect(event: PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const at = first.time + (event.clientX - rect.left) / rect.width * (points[points.length - 1].time - first.time);
    setIndex(points.reduce((best, point, i) => Math.abs(point.time - at) < Math.abs(points[best].time - at) ? i : best, 0));
  }

  return <div className={compact ? "participation mini" : "participation"}>
    <div className="plot-caption">
      {compact ? <><span>Participation · YFI</span><span>{first.value > 0 && `${change > 0 ? "+" : ""}${formatPct(change / first.value, 1)}`}</span></> :
        <span><span className={change > 0 ? "text-positive" : change < 0 ? "text-negative" : ""}>{change > 0 ? "+" : ""}{amount.format(change)} YFI</span> · {first.day} – {last.day}</span>}
    </div>
    <div className="participation-plot" role="slider" tabIndex={0} aria-label="Tracked YFI by date"
      aria-valuemin={0} aria-valuemax={points.length - 1} aria-valuenow={active} aria-valuetext={readout(active)}
      onKeyDown={event => {
        const next = chartKeyIndex(event.key, index, points.length);
        if (next !== undefined) { event.preventDefault(); setIndex(next); }
        if (event.key === "Escape") setIndex(null);
      }}
      onPointerDown={inspect} onPointerMove={inspect}
      onPointerLeave={event => { if (event.pointerType === "mouse") setIndex(null); }}
      onBlur={() => setIndex(null)}>
      {(compact ? [min, max] : ticks).map(value => <span className="plot-rule" key={value} style={{ top: `${y(value)}%` }}>
        {!compact && <span>{amount.format(value)}</span>}
      </span>)}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {!compact && <>
          <defs><linearGradient id={gradient} x2="0" y2="1"><stop stopColor="currentColor" stopOpacity=".16" /><stop offset="1" stopColor="currentColor" stopOpacity="0" /></linearGradient></defs>
          <polygon points={`0,100 ${line} 100,100`} fill={`url(#${gradient})`} />
        </>}
        <polyline points={line} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <i style={{ left: `${x(focus.time)}%`, top: `${y(focus.value)}%` }} />
      {!compact && jump.delta !== 0 && !selected && <i className="plot-jump" style={{ left: `${x(jump.point.time)}%`, top: `${y(jump.point.value)}%` }} />}
    </div>
    <div className="plot-caption plot-dates">
      {compact && selected ? readout(active) : <>
        <span>{first.day}{compact && ` · ${rounded.format(first.value)}`}</span>
        {!compact && points.length > 4 && [1, 2].map(i =>
          <span key={i}>{formatUtcDay((first.time + (last.time - first.time) * i / 3) / 1000)}</span>)}
        <span>{last.day}{compact && ` · ${rounded.format(last.value)}`}</span>
      </>}
    </div>
    {!compact && <p className="plot-note">{selected ? readout(active) : jump.delta !== 0 &&
      <><strong>{jump.point.day}</strong> stYFI stake {jump.delta > 0 ? "rose" : "fell"} by {amount.format(Math.abs(jump.delta))} YFI since the prior snapshot.</>}</p>}
  </div>;
}
