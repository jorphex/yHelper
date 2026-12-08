from __future__ import annotations

import os

from yhelper_shared.constants import (
    CHAIN_LABELS,
    LOCKED_YVUSD_ADDRESS,
    STYFI_INTERNAL_ACTIVITY_ACCOUNTS,
    STYFI_REWARD_TOKEN_DEFAULT,
    YLOCKER_PRODUCTS,
    YLOCKER_REWARD_TOKEN,
    YVUSD_ADDRESS,
)
from yhelper_shared.schema import PROTOCOL_TVL_DDL, YLOCKER_AND_FLEX_DDL


def _parse_origins(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://yhelper:change_me@yhelper-postgres:5432/yhelper")
# Permanent bounds to keep analytics behavior stable across deploys.
APY_MIN = -0.95
APY_MAX = 3.0
MOMENTUM_ABS_MAX = 1.0
USER_VISIBLE_KIND = "Multi Strategy"
USER_VISIBLE_VERSION_PREFIX = "3."
EXCLUDED_CHAIN_IDS = (250,)  # Fantom deprecated
DEFAULT_MIN_TVL_USD = 100000.0
DEFAULT_MIN_POINTS = 30
UNIVERSE_CORE_MIN_TVL_USD = 1000000.0
UNIVERSE_EXTENDED_MIN_TVL_USD = 250000.0
UNIVERSE_RAW_MIN_TVL_USD = 0.0
UNIVERSE_CORE_MIN_POINTS = 45
UNIVERSE_EXTENDED_MIN_POINTS = 20
UNIVERSE_RAW_MIN_POINTS = 0
UNIVERSE_CORE_MAX_VAULTS = 250
UNIVERSE_EXTENDED_MAX_VAULTS = 700
UNIVERSE_RAW_MAX_VAULTS = 0
WORKER_INTERVAL_SEC = int(os.getenv("WORKER_INTERVAL_SEC", "900"))
PPS_RETENTION_DAYS = int(os.getenv("PPS_RETENTION_DAYS", "180"))
KONG_GQL_URL = os.getenv("KONG_GQL_URL", "https://kong.yearn.fi/api/gql")
STYFI_RETENTION_DAYS = int(os.getenv("STYFI_RETENTION_DAYS", str(PPS_RETENTION_DAYS)))
STYFI_SNAPSHOT_RETENTION_DAYS = int(os.getenv("STYFI_SNAPSHOT_RETENTION_DAYS", "30"))
STYFI_EPOCH_LOOKBACK = int(os.getenv("STYFI_EPOCH_LOOKBACK", "12"))
STYFI_CHAIN_ID = int(os.getenv("STYFI_CHAIN_ID", "1"))
STYFI_TOKEN_SCALE = float(10**18)
STYFI_SITE_REWARD_SCALE = float(10**18)
cors_origins = _parse_origins(os.getenv("CORS_ORIGINS", "http://localhost:3010"))

__all__ = [
    "APY_MAX",
    "APY_MIN",
    "CHAIN_LABELS",
    "DATABASE_URL",
    "DEFAULT_MIN_POINTS",
    "DEFAULT_MIN_TVL_USD",
    "EXCLUDED_CHAIN_IDS",
    "KONG_GQL_URL",
    "LOCKED_YVUSD_ADDRESS",
    "MOMENTUM_ABS_MAX",
    "PPS_RETENTION_DAYS",
    "STYFI_CHAIN_ID",
    "STYFI_EPOCH_LOOKBACK",
    "STYFI_INTERNAL_ACTIVITY_ACCOUNTS",
    "STYFI_RETENTION_DAYS",
    "STYFI_REWARD_TOKEN_DEFAULT",
    "STYFI_SITE_REWARD_SCALE",
    "STYFI_SNAPSHOT_RETENTION_DAYS",
    "STYFI_TOKEN_SCALE",
    "UNIVERSE_CORE_MAX_VAULTS",
    "UNIVERSE_CORE_MIN_POINTS",
    "UNIVERSE_CORE_MIN_TVL_USD",
    "UNIVERSE_EXTENDED_MAX_VAULTS",
    "UNIVERSE_EXTENDED_MIN_POINTS",
    "UNIVERSE_EXTENDED_MIN_TVL_USD",
    "UNIVERSE_RAW_MAX_VAULTS",
    "UNIVERSE_RAW_MIN_POINTS",
    "UNIVERSE_RAW_MIN_TVL_USD",
    "USER_VISIBLE_KIND",
    "USER_VISIBLE_VERSION_PREFIX",
    "WORKER_INTERVAL_SEC",
    "YLOCKER_PRODUCTS",
    "YLOCKER_REWARD_TOKEN",
    "YVUSD_ADDRESS",
    "_ensure_schema_columns",
    "cors_origins",
]


def _validate_data_policy_config() -> None:
    if STYFI_RETENTION_DAYS < 0:
        raise ValueError(f"Invalid stYFI retention: STYFI_RETENTION_DAYS must be >= 0 (got {STYFI_RETENTION_DAYS})")
    if STYFI_SNAPSHOT_RETENTION_DAYS < 0:
        raise ValueError(
            f"Invalid stYFI retention: STYFI_SNAPSHOT_RETENTION_DAYS must be >= 0 (got {STYFI_SNAPSHOT_RETENTION_DAYS})"
        )
    if STYFI_RETENTION_DAYS > 0 and STYFI_SNAPSHOT_RETENTION_DAYS > STYFI_RETENTION_DAYS:
        raise ValueError(
            "Invalid stYFI retention: STYFI_SNAPSHOT_RETENTION_DAYS must be <= STYFI_RETENTION_DAYS "
            f"(got snapshot={STYFI_SNAPSHOT_RETENTION_DAYS}, retention={STYFI_RETENTION_DAYS})"
        )
    if STYFI_EPOCH_LOOKBACK <= 0:
        raise ValueError(f"Invalid stYFI config: STYFI_EPOCH_LOOKBACK must be > 0 (got {STYFI_EPOCH_LOOKBACK})")
    if STYFI_CHAIN_ID <= 0:
        raise ValueError(f"Invalid stYFI config: STYFI_CHAIN_ID must be > 0 (got {STYFI_CHAIN_ID})")


_validate_data_policy_config()


def _ensure_schema_columns() -> None:
    from app.db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            ALTER TABLE IF EXISTS styfi_epoch_stats ADD COLUMN IF NOT EXISTS reward_vote_boost_raw NUMERIC(78, 0);
            ALTER TABLE IF EXISTS styfi_epoch_stats ADD COLUMN IF NOT EXISTS is_finalized BOOLEAN;
            ALTER TABLE vault_dim ADD COLUMN IF NOT EXISTS token_decimals INTEGER;
            ALTER TABLE vault_dim ADD COLUMN IF NOT EXISTS origin TEXT;
            ALTER TABLE vault_dim ADD COLUMN IF NOT EXISTS inclusion JSONB NOT NULL DEFAULT '{}'::jsonb;
            ALTER TABLE vault_dim ADD COLUMN IF NOT EXISTS catalog_is_yearn BOOLEAN;
            ALTER TABLE vault_dim ADD COLUMN IF NOT EXISTS is_hidden BOOLEAN;
            ALTER TABLE vault_dim ADD COLUMN IF NOT EXISTS is_retired BOOLEAN;
            CREATE INDEX IF NOT EXISTS idx_vault_dim_catalog_scope
                ON vault_dim(catalog_is_yearn, is_hidden, is_retired, chain_id);
            """
            + PROTOCOL_TVL_DDL
            + YLOCKER_AND_FLEX_DDL
            + """
            ALTER TABLE product_interactions ADD COLUMN IF NOT EXISTS amount_raw NUMERIC(78, 0);
            ALTER TABLE product_interactions ADD COLUMN IF NOT EXISTS amount_decimals INTEGER;
            ALTER TABLE product_interactions ADD COLUMN IF NOT EXISTS amount_symbol TEXT;
            CREATE INDEX IF NOT EXISTS idx_ingestion_runs_job_id
                ON ingestion_runs(job_name, id DESC);
            CREATE INDEX IF NOT EXISTS idx_ingestion_runs_job_status_ended
                ON ingestion_runs(job_name, status, ended_at DESC);
            CREATE INDEX IF NOT EXISTS idx_pps_ts ON pps_timeseries(ts);
            CREATE INDEX IF NOT EXISTS idx_product_interactions_pending_amount
                ON product_interactions(chain_id, block_time DESC)
                WHERE amount_raw IS NULL AND amount_symbol IS NULL;
            """
        )
        conn.commit()
