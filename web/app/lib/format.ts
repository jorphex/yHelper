const CHAIN_NAMES: Record<number, string> = {
  1: "Ethereum",
  10: "Optimism",
  56: "BNB Chain",
  100: "Gnosis",
  137: "Polygon",
  146: "Sonic",
  250: "Fantom",
  252: "Fraxtal",
  324: "zkSync Era",
  8453: "Base",
  42161: "Arbitrum",
  43114: "Avalanche",
  59144: "Linea",
  81457: "Blast",
  534352: "Scroll",
  747474: "Katana",
};

export function chainLabel(chainId: number | null | undefined): string {
  if (chainId === null || chainId === undefined) {
    return "Unknown chain";
  }
  return CHAIN_NAMES[chainId] ?? `Chain ${chainId}`;
}

const CHAIN_COMPACT_NAMES: Record<number, string> = {
  1: "ETH",
  10: "OP",
  56: "BNB",
  324: "zkSync",
};

export function compactChainLabel(chainId: number | null | undefined, compact = false): string {
  if (compact && chainId != null) return CHAIN_COMPACT_NAMES[chainId] ?? chainLabel(chainId);
  return chainLabel(chainId);
}

export function formatPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) {
    return "n/a";
  }
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatPercentagePoints(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "n/a";
  const points = value * 100;
  const prefix = points > 0 ? "+" : points < 0 ? "−" : "";
  return `${prefix}${Math.abs(points).toFixed(digits)} pp`;
}

export function deltaArrow(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "";
  }
  if (value > 0) return "↑";
  if (value < 0) return "↓";
  return "→";
}

const USD_FORMATTER = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const USD_COMPACT_FORMATTER = new Intl.NumberFormat("en-US", {
  notation: "compact",
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 2,
});

export function formatUsd(value: number | null | undefined): string {
  return value == null ? "n/a" : USD_FORMATTER.format(value);
}

export function formatUsdCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "n/a";
  }
  return USD_COMPACT_FORMATTER.format(value);
}

const UTC_DAY_FORMATTER = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

export function formatUtcDay(timestamp: number): string {
  return UTC_DAY_FORMATTER.format(timestamp * 1000);
}

export function formatUtcMonthDay(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "n/a" : UTC_DAY_FORMATTER.format(date);
}

const UTC_DATE_TIME_FORMATTER = new Intl.DateTimeFormat("en-US", {
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
  timeZone: "UTC",
});

export function formatUtcDateTime(value: Date | number | string | null | undefined): string {
  if (value === null || value === undefined) {
    return "n/a";
  }
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "n/a";
  }
  return `${UTC_DATE_TIME_FORMATTER.format(date)} UTC`;
}

export function vaultCountLabel(count: number): string {
  return `${count} ${count === 1 ? "vault" : "vaults"}`;
}

export function formatRelativeAge(
  seconds: number | null | undefined,
  suffix: "ago" | "old",
): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return null;
  if (suffix === "ago" && seconds < 60) return "less than a minute ago";
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))}m ${suffix}`;
  if (seconds < 86_400) return `${Math.max(1, Math.round(seconds / 3600))}h ${suffix}`;
  return `${Math.max(1, Math.round(seconds / 86_400))}d ${suffix}`;
}

export function shortHex(value: string | null | undefined, left = 6, right = 4): string {
  if (!value) return "n/a";
  if (value.length <= left + right + 2) return value;
  return `${value.slice(0, left + 2)}…${value.slice(-right)}`;
}

export function shortVaultLabel(symbol: string | null | undefined, address: string): string {
  if (symbol && symbol.trim().length > 0) {
    return symbol.trim();
  }
  return address.slice(0, 10);
}

export function yearnVaultUrl(chainId: number, address: string): string {
  return `https://yearn.fi/vaults/${chainId}/${encodeURIComponent(address)}`;
}

const CHAIN_EXPLORER_BASES: Record<number, string> = {
  1: "https://etherscan.io",
  10: "https://optimistic.etherscan.io",
  100: "https://gnosisscan.io",
  137: "https://polygonscan.com",
  146: "https://sonicscan.org",
  8453: "https://basescan.org",
  42161: "https://arbiscan.io",
  747474: "https://katanascan.com",
};

export function explorerAddressUrl(chainId: number, address: string): string | null {
  const base = CHAIN_EXPLORER_BASES[chainId];
  if (!base) return null;
  return `${base}/address/${encodeURIComponent(address)}`;
}

export function explorerTxUrl(chainId: number, txHash: string): string | null {
  const base = CHAIN_EXPLORER_BASES[chainId];
  if (!base) return null;
  return `${base}/tx/${encodeURIComponent(txHash)}`;
}

export function shortTime(value?: string | null) {
  if (!value) return "n/a";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "n/a" : date.toISOString().slice(11, 16) + " UTC";
}
