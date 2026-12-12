"use client";

import { chartKeyIndex } from "./utils";

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

type Period = { id: number; label: string; value: number | null; description: string };

export function PeriodBars({ periods, label, selected, onSelect }: {
  periods: Period[]; label: string; selected: number; onSelect: (id: number) => void;
}) {
  const max = Math.max(0, ...periods.map(row => row.value ?? 0));
  const unit = max > 0 ? 10 ** Math.floor(Math.log10(max)) : 1;
  const top = max > 0 ? Math.ceil(max / unit) * unit : 1;
  return <div className="bar-chart">
    {[0, 0.5, 1].map(tick => <span key={tick} className="plot-rule" style={{ bottom: tick * 100 + "%" }}>
      <span>{compact.format(tick * top)}</span>
    </span>)}
    <ul role="list" aria-label={label}>
      {periods.map(({ id, value, description, label }, index) => <li key={id} aria-label={description}>
        <button className="button-reset" aria-label={description} aria-pressed={id === selected}
          onClick={() => onSelect(id)}
          onKeyDown={event => {
            const next = chartKeyIndex(event.key, index, periods.length);
            if (next == null) return;
            event.preventDefault();
            const list = event.currentTarget.closest("ul");
            list?.querySelectorAll("button")[next].focus();
            onSelect(periods[next].id);
          }}>
          {value != null && value > 0 ? <i style={{ height: value / top * 100 + "%" }} /> : <span>{value == null ? "–" : "0"}</span>}
          <small>{label}</small>
        </button>
      </li>)}
    </ul>
  </div>;
}
