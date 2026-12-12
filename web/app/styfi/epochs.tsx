import { useState } from "react";
import { ShareBar } from "../components/product";
import { ShareMeter } from "../components/visuals/panels";
import { PeriodBars } from "../components/visuals/period-bars";
import type { StYfiResponse } from "../hooks/use-styfi-data";
import { formatPct, formatUtcMonthDay } from "../lib/format";

const series = [
  ["reward_total", "Reward pot"],
  ["reward_styfi", "Staking"],
  ["reward_vote_boost", "Vote Boost"],
  ["reward_veyfi", "Migrated veYFI"],
  ["reward_liquid_lockers", "Liquid lockers"],
] as const;
const amount = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const exact = new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 });
const format = (value?: number | null) => value == null ? "n/a" : amount.format(value);

export function EpochRewards({ data }: { data: StYfiResponse }) {
  const [selected, setSelected] = useState<number>();
  const [showTable, setShowTable] = useState(false);
  const [seriesKey, setSeriesKey] = useState<typeof series[number][0]>("reward_total");
  const symbol = data.reward_token?.symbol || "yvUSDC-1";
  const rows = data.series?.epochs ?? [];
  const settled = rows.filter(row => row.is_finalized === true && row.epoch != null);
  const current = settled.find(row => row.epoch === selected) ?? settled.at(-1);
  const state = data.current_reward_state;
  const total = current?.epoch === state?.apr_reward_epoch ? state?.styfi_current_reward : null;
  const delegated = state?.styfix_current_reward;
  const split = total != null && delegated != null && total > 0 && delegated >= 0 && delegated <= total
    ? [
        { id: "styfi", label: "Direct stYFI", value: total - delegated },
        { id: "styfix", label: "stYFIx", value: delegated, tone: "secondary" as const },
      ].map(segment => ({ ...segment, note: formatPct(segment.value / total, 1) }))
    : [];

  return <section>
    <div className="product-tools">
      <h2>Epoch history</h2>
      <span>{symbol} shares</span>
      <div className="switches">
        {!showTable && <select value={seriesKey} aria-label="Reward series" onChange={event => setSeriesKey(event.target.value as typeof seriesKey)}>
          {series.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>}
        <button className="button-reset text-action" onClick={() => setShowTable(!showTable)}>{showTable ? "Chart" : "Exact values"}</button>
      </div>
    </div>
    {current ? <>
      {showTable ? <table className="product-table epoch-values" aria-label="Epoch allocations">
        <thead><tr><th>Epoch</th>{series.map(([key, label]) => <th key={key} className="numeric">{label}</th>)}</tr></thead>
        <tbody>{[...settled].reverse().map(row => <tr key={row.epoch} className={current === row ? "selected" : ""}>
          <td data-label="Epoch"><button className="button-reset" aria-pressed={current === row} onClick={() => setSelected(row.epoch!)}>{row.epoch} · {formatUtcMonthDay(row.epoch_start ?? "")}</button></td>
          {series.map(([key, label]) => <td key={key} data-label={label} className="numeric">{row[key] == null ? "n/a" : exact.format(row[key])}</td>)}
        </tr>)}</tbody>
      </table> : <div className="product-surface epoch-history">
        <PeriodBars periods={settled.map(row => ({
          id: row.epoch!, label: String(row.epoch), value: row[seriesKey] ?? null,
          description: `Epoch ${row.epoch} · ${format(row[seriesKey])} ${symbol}`,
        }))} label="Settled epochs" selected={current.epoch!} onSelect={setSelected} />
      </div>}
      <div className="split-panel product-surface staking-panel">
        <div aria-live="polite">
          <div className="plot-caption epoch-heading"><strong>Epoch {current.epoch}</strong>{current.epoch_start && `Started ${formatUtcMonthDay(current.epoch_start)}`}</div>
          <div className="plot-value">{format(current.reward_total)} <small>{symbol}</small></div>
          <div className="staking-shares">{series.slice(1).map(([key, label]) => <div key={key}>
            <div className="plot-caption">{label}<span className="data-value">{format(current[key])}</span></div>
            <ShareBar share={current.reward_total && current[key] != null ? current[key] / current.reward_total : null} />
          </div>)}</div>
        </div>
        <div>
          <ShareMeter title={`Base reward split · settled epoch ${current.epoch}`} segments={split} total={total}
            valueFormatter={format} emptyText={total === 0 && delegated === 0 ? "No base rewards allocated." : "Direct stYFI and stYFIx amounts are unavailable for this epoch."} />
          <p>Staking includes stYFIx. Vote Boost is allocated separately.</p>
        </div>
      </div>
    </> : <p>No settled epochs available.</p>}
    {rows.filter(row => !row.is_finalized).map(row => <p className="plot-note" key={row.epoch}>Epoch {row.epoch} · {format(row.reward_total)} {symbol} · Allocation {row.is_finalized === false ? "pending" : "unavailable"}</p>)}
  </section>;
}
