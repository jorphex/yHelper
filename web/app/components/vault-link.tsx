import Link from "next/link";
import { shortVaultLabel } from "../lib/format";
import { vaultDetailUrl } from "../lib/vault-navigation";

export function VaultLink({
  chainId,
  vaultAddress,
  symbol,
  returnTo,
}: {
  chainId: number;
  vaultAddress: string;
  symbol: string | null | undefined;
  returnTo: string;
}) {
  const label = shortVaultLabel(symbol, vaultAddress);
  return (
    <Link
      href={vaultDetailUrl(chainId, vaultAddress, returnTo)}
      className="vault-link"
      title={vaultAddress}
      aria-label={`View ${label} performance`}
    >
      {label}
    </Link>
  );
}
