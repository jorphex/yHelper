import Link from "next/link";
import { useState } from "react";
import type { Report } from "../hooks/use-report-data";
import { chainLabel, explorerAddressUrl, explorerTxUrl, formatUtcMonthDay, shortHex, yearnVaultUrl } from "../lib/format";

function formatTokenAmount(value: string | null | undefined, decimals: number | null | undefined, exact = false): string {
  if (!value?.trim()) return "n/a";
  const raw = value.trim();
  const negative = raw.startsWith("-");
  const digits = negative ? raw.slice(1) : raw;
  if (!/^\d+$/.test(digits)) return raw;
  if (digits === "0") return "0";
  if (decimals == null || !Number.isInteger(decimals) || decimals < 0 || decimals > 255) return raw + " raw";
  const padded = digits.padStart(decimals + 1, "0");
  const split = Math.max(padded.length - decimals, 1);
  const whole = padded.slice(0, split).replace(/^0+(?=\d)/, "") || "0";
  const fraction = padded.slice(split).replace(/0+$/, "");
  const firstNonzero = fraction.search(/[1-9]/);
  const precision = whole === "0" ? Math.max(4, firstNonzero + 3) : 4;
  if (!exact && fraction.length > precision) {
    const unit = 10n ** BigInt(decimals - precision);
    const rounded = (BigInt(digits) + unit / 2n) / unit;
    return formatTokenAmount((negative ? "-" : "") + rounded, precision, true);
  }
  const shownWhole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}${shownWhole}${fraction ? `.${fraction}` : ""}`;
}

function recordKey(row: Report) {
  return `${row.chain_id}:${row.tx_hash}:${row.log_index}`;
}

function timestamp(row: Report, seconds = false) {
  if (!row.block_time) return "n/a";
  const utc = new Date(row.block_time).toISOString();
  return `${formatUtcMonthDay(utc)} · ${utc.slice(11, seconds ? 19 : 16)}`;
}

function groupReports(rows: Report[], byMinute: boolean) {
  const groups = new Map<string, Report[]>();
  for (const row of rows) {
    const vault = [row.chain_id, row.vault_address.toLowerCase(), row.token_symbol, row.token_decimals].join(":");
    const minute = row.block_time ? new Date(row.block_time).toISOString().slice(0, 16) : recordKey(row);
    const key = byMinute ? vault + minute : vault;
    const group = groups.get(key);
    if (group) group.push(row);
    else groups.set(key, [row]);
  }
  return [...groups.values()];
}

function sum(rows: Report[], field: "gain" | "loss" | "fee_assets") {
  let total = 0n;
  for (const row of rows) {
    const value = row[field];
    if (!value || !/^-?\d+$/.test(value)) return null;
    total += BigInt(value);
  }
  return total;
}

export function Amount({ rows, fee = false }: { rows: Report[]; fee?: boolean }) {
  const row = rows[0];
  const gain = sum(rows, fee ? "fee_assets" : "gain");
  const loss = fee ? 0n : sum(rows, "loss");
  if (gain == null || loss == null) return <>n/a</>;
  const value = gain - loss;
  const raw = value.toString();
  return <span title={formatTokenAmount(raw, row.token_decimals, true)}>
    {!fee && value > 0n && <span className="text-positive">+</span>}
    <span className={value < 0n ? "text-negative" : fee ? "" : "emphasis"}>{formatTokenAmount(raw, row.token_decimals)}</span>
    {!fee && row.token_symbol && <span className="denomination"> {row.token_symbol}</span>}
  </span>;
}

function RecordRow({ row, summary }: { row: Report; summary: boolean }) {
  const [open, setOpen] = useState(false);
  const strategy = explorerAddressUrl(row.chain_id, row.strategy_address);
  const transaction = explorerTxUrl(row.chain_id, row.tx_hash);
  const vault = row.vault_symbol || shortHex(row.vault_address);
  const exact = (raw?: string | null) => raw == null ? "n/a" : `${formatTokenAmount(raw, row.token_decimals, true)} ${row.token_symbol || ""}`;
  return <>
    <tr className={open ? "selected" : ""}>
      <td><button className="button-reset ledger-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {summary ? <strong>{vault}</strong> : timestamp(row, true)}
        {summary && <small>{chainLabel(row.chain_id)} · {timestamp(row, true)} UTC</small>}
        <span className="mobile-control">{shortHex(row.strategy_address)}</span>
      </button></td>
      <td className="desktop-control">{strategy ? <a href={strategy} target="_blank" rel="noreferrer">{row.strategy_name || shortHex(row.strategy_address)}</a> : shortHex(row.strategy_address)}</td>
      <td className="numeric"><Amount rows={[row]} /></td>
      <td className="numeric desktop-control"><Amount rows={[row]} fee /></td>
      <td className="numeric desktop-control">{formatTokenAmount(row.debt_after, row.token_decimals)}</td>
      <td><button className="button-reset expand-toggle" aria-expanded={open} aria-label={`Accounting for ${vault}, ${timestamp(row, true)} UTC`} onClick={() => setOpen(!open)} /></td>
    </tr>
    {open && <tr><td colSpan={6} className="expanded-cell">
      <dl className="expanded-data">
        <div><dt>Gain</dt><dd>{exact(row.gain)}</dd></div>
        <div><dt>Loss</dt><dd>{exact(row.loss)}</dd></div>
        <div><dt>Fee</dt><dd>{exact(row.fee_assets)}</dd></div>
        <div><dt>Refund</dt><dd>{exact(row.refund_assets)}</dd></div>
        <div><dt>Debt after</dt><dd>{exact(row.debt_after)}</dd></div>
        <div><dt>Transaction</dt><dd>{transaction ? <a href={transaction} target="_blank" rel="noreferrer" aria-label={`View transaction ${row.tx_hash}`}>{shortHex(row.tx_hash)}</a> : row.tx_hash}</dd></div>
        <div><dt>{row.report_type === "realized_result" ? "Realized result" : "Accounting update"}</dt><dd><a href={yearnVaultUrl(row.chain_id, row.vault_address)} target="_blank" rel="noreferrer">{vault}</a></dd></div>
        <div><dt>Strategy</dt><dd>{strategy ? <a href={strategy} target="_blank" rel="noreferrer">{row.strategy_address}</a> : row.strategy_address}</dd></div>
      </dl>
    </td></tr>}
  </>;
}

function MinuteGroup({ rows }: { rows: Report[] }) {
  const [open, setOpen] = useState(false);
  const time = timestamp(rows[0]);
  return <>
    <tr className={open ? "selected" : ""}>
      <td><button className="button-reset ledger-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>{time}<small>{rows.length} reports</small></button></td>
      <td className="desktop-control">{new Set(rows.map(row => row.strategy_address)).size} distinct</td>
      <td className="numeric"><Amount rows={rows} /></td>
      <td className="numeric desktop-control"><Amount rows={rows} fee /></td>
      <td className="numeric desktop-control">—</td>
      <td><button className="button-reset expand-toggle" aria-expanded={open} aria-label={`${rows.length} reports at ${time} UTC`} onClick={() => setOpen(!open)} /></td>
    </tr>
    {open && rows.map(row => <RecordRow key={recordKey(row)} row={row} summary={false} />)}
  </>;
}

export function Ledger({ rows, byVault, detail, href }: {
  rows: Report[]; byVault: boolean; detail: boolean; href: (row: Report) => string;
}) {
  const index = byVault && !detail;
  const groups = byVault ? groupReports(rows, detail) : rows.map(row => [row]);
  return <table className="product-table ledger" aria-label="Vault strategy reports">
    <thead><tr>
      <th>{detail ? "Time · UTC" : "Vault"}</th>
      <th className="desktop-control">{index ? "Latest · UTC" : "Strategy"}</th>
      {index && <th className="desktop-control">Activity</th>}
      <th className="numeric">Result before fees</th>
      <th className="numeric desktop-control">Fees</th>
      {!index && <th className="numeric desktop-control">Debt after</th>}
      <th aria-label="Details" />
    </tr></thead>
    <tbody>{groups.map(items => {
      const row = items[0];
      const key = recordKey(row);
      if (!index) return items.length > 1 ? <MinuteGroup key={key} rows={items} /> : <RecordRow key={key} row={row} summary={!detail} />;
      const strategies = new Set(items.map(item => item.strategy_address)).size;
      const count = items.length + (items.length === 1 ? " report" : " reports");
      return <tr key={key}>
        <td><Link href={href(row)} className="ledger-link"><strong>{row.vault_symbol || shortHex(row.vault_address)}</strong></Link>
          <small>{chainLabel(row.chain_id)}<span className="mobile-control"> · {count}</span></small></td>
        <td className="desktop-control">{timestamp(row)}</td>
        <td className="desktop-control">{count}<small>{strategies} {strategies === 1 ? "strategy" : "strategies"}</small></td>
        <td className="numeric"><Amount rows={items} /></td>
        <td className="numeric desktop-control"><Amount rows={items} fee /></td>
        <td aria-hidden="true">›</td>
      </tr>;
    })}</tbody>
  </table>;
}
