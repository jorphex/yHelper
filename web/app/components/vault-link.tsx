import { shortVaultLabel, yearnVaultUrl } from "../lib/format";
import Link from "next/link";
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
  returnTo?: string;
}) {
  if (returnTo) {
    return <Link href={vaultDetailUrl(chainId, vaultAddress, returnTo)} className="vault-link" title={vaultAddress}
      aria-label={`View ${shortVaultLabel(symbol, vaultAddress)} performance`}>{shortVaultLabel(symbol, vaultAddress)}</Link>;
  }
  return (
    <a
      href={yearnVaultUrl(chainId, vaultAddress)}
      target="_blank"
      rel="noopener noreferrer"
      className="vault-link external-link-inline"
      title={vaultAddress}
      aria-label={`Open ${shortVaultLabel(symbol, vaultAddress)} on Yearn`}
    >
      {shortVaultLabel(symbol, vaultAddress)}
    </a>
  );
}
