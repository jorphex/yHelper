import Link from "next/link";
import { Fragment, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { Guide } from "../components/product";
import { marketHistoryOptions, type FlexMarket } from "../hooks/use-flex-data";
import { formatPct, formatPercentagePoints, formatUsd, formatUtcMonthDay, shortHex } from "../lib/format";

const labels = {
  deposits_usd: "Deposits", debt_usd: "Debt", idle_liquidity_usd: "Idle liquidity", utilization: "Utilization",
  lender_apr: "Expected lender APR", average_borrow_rate: "Borrow rate", collateral_apr: "7d collateral APR",
  spread: "Spread", equity_apr: "Equity APR", payback_days: "Fee payback",
};
type Column = keyof typeof labels;
const markets: Column[] = ["deposits_usd", "idle_liquidity_usd", "utilization", "lender_apr", "average_borrow_rate"];
const carry: Column[] = ["spread", "equity_apr"];
const token = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 7 });
const historyDays = 30;
const utcDay = (time: string) => Math.floor(Date.parse(time) / 86_400_000);

function metrics(market: FlexMarket, leverage: number) {
  const collateral = market.collateral_yield?.apr;
  const borrow = market.metrics?.average_borrow_rate;
  const spread = collateral != null && borrow != null ? collateral - borrow : undefined;
  const equity = collateral != null && spread != null ? collateral + (leverage - 1) * spread : undefined;
  // Seven days of interest on the borrowed amount, recovered from positive net carry.
  const payback = spread != null && spread > 0 && borrow != null ? 7 * borrow / spread : undefined;
  return { ...market.metrics, collateral_apr: collateral, spread, equity_apr: equity, payback_days: payback };
}

function display(key: Column, values: ReturnType<typeof metrics>) {
  const value = values[key];
  if (key.endsWith("_usd")) return formatUsd(value);
  if (key === "spread") return formatPercentagePoints(value);
  if (key === "payback_days") {
    if (values.spread != null && values.spread <= 0) return "No payback";
    if (value == null || !Number.isFinite(value)) return "n/a";
    return value < 1 ? `${(value * 24).toFixed(1)}h` : `${value.toFixed(value < 60 ? 1 : 0)}d`;
  }
  return formatPct(value);
}

export function MarketComparison({ rows, selectedAddress, leverage, marketHref }: {
  rows: FlexMarket[];
  selectedAddress?: string;
  leverage?: number;
  marketHref: (address: string) => string;
}) {
  const columns = leverage ? carry : markets;
  const [sort, setSort] = useState<Column>(columns[0]);
  const [ascending, setAscending] = useState(false);
  const [expanded, setExpanded] = useState("");
  const histories = useQueries({ queries: leverage ? [] : rows.map(row => marketHistoryOptions(row.addresses.market, historyDays)) });
  const ranked = rows.map((market, i) => {
    const history = histories[i]?.data;
    const points = history?.points ?? [];
    const rates = points.map(point => point.lender_apr);
    const complete = rates.length > 1 && history?.coverage.coverage_ratio === 1 && rates.every(Number.isFinite);
    // Coverage starts at deployment for newer markets. Keep their missing days blank.
    const start = complete ? utcDay(history.coverage.requested_start) : 0;
    const positions = complete ? points.map(point => (utcDay(point.sampled_at) - start) * 120 / historyDays) : [];
    return { market, values: metrics(market, leverage ?? 1), rates: complete ? rates : [], points, positions };
  }).sort((a, b) => {
    const x = a.values[sort], y = b.values[sort];
    if (x == null) return y == null ? 0 : 1;
    if (y == null) return -1;
    return ascending ? x - y : y - x;
  });

  const rates = ranked.flatMap(row => row.rates);
  const ceiling = Math.max(1, Math.ceil(Math.max(...rates) * 100)) / 100;
  const spreads = ranked.map(row => row.values.spread ?? 0);
  const low = Math.min(0, ...spreads);
  const span = Math.max(0, ...spreads) - low || 1;
  const zero = -low / span * 100;
  const extra: Column[] = leverage ? ["collateral_apr", "average_borrow_rate", "payback_days", "idle_liquidity_usd"] : ["debt_usd", "collateral_apr"];

  return <div className="flex-market-table-wrap">
    <div className="product-tools comparison-options">
      <select aria-label="Sort markets" value={sort + (ascending ? ":ascending" : ":descending")} onChange={event => {
        const [key, order] = event.target.value.split(":");
        setSort(key as Column);
        setAscending(order === "ascending");
      }}>
        {[...columns, ...extra].flatMap(key => ["descending", "ascending"].map(order =>
          <option key={key + order} value={key + ":" + order}>{labels[key]} {order === "ascending" ? "↑" : "↓"}</option>))}
      </select>
      {leverage ? <span>Constant rates · before fees</span> : <span>Lender APR · 30 days{rates.length > 0 && ` · 0–${formatPct(ceiling, 0)} scale`}</span>}
      <Guide label={leverage ? "Carry guide" : "Rate guide"}>
        {leverage ? "Spread is 7-day collateral APR less the average borrow rate. Equity APR assumes constant rates before fees. Fee payback uses seven days of upfront interest." :
          "Expected lender APR assumes all debt pays interest. Borrow rate is weighted by outstanding debt. Changes compare the first and last daily observations, in percentage points."}
      </Guide>
    </div>
    <table className="product-table flex-comparison" aria-label={leverage ? `Loop carry comparison at ${leverage}x` : "Markets"}>
      <thead><tr>
        <th>Market</th>
        {columns.map(key => <th key={key} className="numeric" aria-label={key === "lender_apr" ? labels[key] : undefined} data-column={key} aria-sort={sort === key ? ascending ? "ascending" : "descending" : "none"}>
          <button className="button-reset" onClick={() => { setSort(key); setAscending(sort === key && !ascending); }}>
            {key === "equity_apr" ? `${leverage}× APR` : key === "lender_apr" ? <><span className="desktop-control">Lender APR</span><span className="mobile-control">Lend APR</span></> : key === "average_borrow_rate" ? "Borrow" : labels[key]}
            {sort === key && (ascending ? " ↑" : " ↓")}
          </button>
        </th>)}
        <th aria-label="Details" />
      </tr></thead>
      <tbody>{ranked.map(({ market, values, rates, points, positions }) => {
        const address = market.addresses.market;
        const open = expanded === address;
        const spread = values.spread;
        const idle = market.metrics && `${token.format(market.metrics.idle_liquidity)} ${market.borrow_token.symbol}`;
        return <Fragment key={address}>
          <tr aria-current={address === selectedAddress ? "true" : undefined} className={address === selectedAddress ? "selected" : ""}>
            <td><Link href={marketHref(address)}><strong>{market.label}</strong></Link>
              {address === selectedAddress && <small>In analysis</small>}
              <small className="flex-deposits">{!leverage && (sort === "utilization" || sort === "idle_liquidity_usd")
                ? `${labels[sort]} ${display(sort, values)}` : formatUsd(values.deposits_usd)}</small>
              {extra.includes(sort) && <small>{labels[sort]} {display(sort, values)}</small>}
            </td>
            {columns.map(key => <td key={key} className="numeric" data-column={key}>
              {key === "lender_apr" ? <div className="lender-trend">
                {rates.length > 0 && <svg viewBox="0 0 120 32" preserveAspectRatio="none" role="img" aria-label={`Lender APR from ${formatPct(rates[0])} to ${formatPct(rates.at(-1))}`}>
                  <path d="M0 32H120" stroke="var(--border-medium)" />
                  <polyline points={rates.map((rate, i) => `${positions[i]},${32 * (1 - rate / ceiling)}`).join(" ")} fill="none" stroke="currentColor" strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
                  <circle cx={positions.at(-1)} cy={32 * (1 - rates.at(-1)! / ceiling)} r="2.2" fill="currentColor" />
                </svg>}
                <span><strong>{formatPct(values.lender_apr)}</strong>{rates.length > 0 && <small>{rates.length === historyDays + 1
                  ? formatPercentagePoints(rates.at(-1)! - rates[0]) : `${rates.length} samples`}</small>}</span>
              </div> : key === "spread" ? <div className="spread-value">
                <span className="spread-scale" aria-hidden="true">
                  <i style={{ left: zero + "%" }} />
                  {spread != null && <b style={{ left: Math.min(zero, zero + spread / span * 100) + "%", width: Math.abs(spread) / span * 100 + "%", background: spread < 0 ? "var(--negative)" : "var(--plot)" }} />}
                </span>
                <span className={spread ? spread > 0 ? "text-positive" : "text-negative" : ""}>{display(key, values)}</span>
              </div> : key === "equity_apr" ? <strong>{display(key, values)}</strong> : display(key, values)}
            </td>)}
            <td><button className="button-reset expand-toggle" aria-expanded={open} aria-label={`Details for ${market.label}`} onClick={() => setExpanded(open ? "" : address)} /></td>
          </tr>
          {open && <tr><td colSpan={columns.length + 2} className="expanded-cell">
            <dl className="expanded-data">
              {extra.map(key => <div key={key}><dt>{labels[key]}</dt><dd>{display(key, values)}</dd></div>)}
              {!leverage && <>
                <div className="flex-hidden-metric"><dt>Utilization</dt><dd>{formatPct(values.utilization)}</dd></div>
                <div className="flex-hidden-metric"><dt>Idle liquidity</dt><dd>{formatUsd(values.idle_liquidity_usd)}</dd></div>
                <div><dt>Lender APR range</dt><dd>{rates.length ? `${formatPct(Math.min(...rates))} – ${formatPct(Math.max(...rates))}` : "Incomplete history"}</dd></div>
                {rates.length > 0 && <div><dt>Daily samples</dt><dd>{formatUtcMonthDay(points[0].sampled_at)} – {formatUtcMonthDay(points.at(-1)!.sampled_at)}</dd></div>}
              </>}
              <div><dt>Idle tokens</dt><dd>{idle ?? "n/a"}</dd></div>
              <div><dt>Collateral source</dt><dd>{market.collateral_yield ? market.collateral_yield.source === "oracle_price" ? "Oracle price" : "Share price" : "n/a"}</dd></div>
              <div><dt>Market contract</dt><dd><a href={`https://etherscan.io/address/${address}`} target="_blank" rel="noreferrer">{shortHex(address)}</a></dd></div>
              <div><Link href={marketHref(address)}>Full market analysis →</Link></div>
            </dl>
          </td></tr>}
        </Fragment>;
      })}</tbody>
    </table>
  </div>;
}
