# Yearn Wrapped generated data

Git tracks this guide and [`medians.json`](medians.json) in this directory. The Docker image includes the cohort snapshot.

| Path | Contents |
| --- | --- |
| `medians.json` | Versioned aggregate snapshot of sampled active wallets. |
| `recap-*.json` | Wallet payloads as of the time you generate them. |
| `cache/` | Upstream responses that the builder can fetch again. The service prunes this directory periodically. |
| `preview/` | Private preview verification records. |
| `verification/` | Local test fixtures, screenshots, traces, and results. The accounting check creates the priced fixtures used by browser checks. |

The served sample and the transfer fixture live outside this directory. [Sample recap](../site/assets/sample-recap.json), [transfer fixture](../tests/fixtures/transfer-recap.json).

For a fresh wallet payload or new test evidence, use the [build and verification guide](../BUILD.md).
