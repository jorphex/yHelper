from __future__ import annotations

PROTOCOL_TVL_DDL = """
CREATE TABLE IF NOT EXISTS protocol_tvl_snapshots (
    id BIGSERIAL PRIMARY KEY,
    observed_at TIMESTAMPTZ NOT NULL,
    parent_tvl_usd NUMERIC(38, 12) NOT NULL CHECK (parent_tvl_usd >= 0),
    components_tvl_usd NUMERIC(38, 12) NOT NULL CHECK (components_tvl_usd >= 0),
    reconciliation_residual_usd NUMERIC(38, 12) NOT NULL,
    parent_source_url TEXT NOT NULL,
    components_source_url TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_protocol_tvl_snapshots_observed
    ON protocol_tvl_snapshots(observed_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS protocol_tvl_components (
    snapshot_id BIGINT NOT NULL REFERENCES protocol_tvl_snapshots(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    tvl_usd NUMERIC(38, 12) NOT NULL CHECK (tvl_usd >= 0),
    chain_tvls JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (snapshot_id, slug)
);
"""

YLOCKER_AND_FLEX_DDL = """
CREATE TABLE IF NOT EXISTS ylocker_reward_events (
    chain_id INTEGER NOT NULL,
    product TEXT NOT NULL,
    distributor_address TEXT NOT NULL,
    block_number BIGINT NOT NULL,
    block_hash TEXT NOT NULL,
    block_time TIMESTAMPTZ NOT NULL,
    tx_hash TEXT NOT NULL,
    log_index INTEGER NOT NULL,
    native_week BIGINT NOT NULL,
    cycle_start TIMESTAMPTZ NOT NULL,
    cycle_end TIMESTAMPTZ NOT NULL,
    depositor_address TEXT NOT NULL,
    is_official BOOLEAN NOT NULL,
    reward_shares_raw NUMERIC(78, 0) NOT NULL,
    pps_raw NUMERIC(78, 0) NOT NULL,
    reward_assets_raw NUMERIC(78, 0) NOT NULL,
    raw_event JSONB NOT NULL DEFAULT '{}'::jsonb,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chain_id, tx_hash, log_index)
);
CREATE INDEX IF NOT EXISTS idx_ylocker_reward_events_cycle
    ON ylocker_reward_events(product, native_week DESC, block_time DESC);
CREATE INDEX IF NOT EXISTS idx_ylocker_reward_events_time
    ON ylocker_reward_events(block_time DESC, product);

CREATE TABLE IF NOT EXISTS ylocker_reward_sync_state (
    product TEXT PRIMARY KEY,
    chain_id INTEGER NOT NULL,
    distributor_address TEXT NOT NULL,
    cursor BIGINT,
    observed_at TIMESTAMPTZ,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS flex_market_dim (
    chain_id INTEGER NOT NULL,
    market_address TEXT NOT NULL,
    registry_address TEXT NOT NULL,
    factory_address TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    implementation_address TEXT NOT NULL,
    deployment_block BIGINT NOT NULL,
    deployment_time TIMESTAMPTZ NOT NULL,
    deployment_tx_hash TEXT NOT NULL,
    endorsement_status TEXT NOT NULL,
    market_status TEXT NOT NULL,
    lender_address TEXT NOT NULL,
    collateral_token_address TEXT NOT NULL,
    collateral_token_symbol TEXT NOT NULL,
    collateral_token_decimals INTEGER NOT NULL,
    borrow_token_address TEXT NOT NULL,
    borrow_token_symbol TEXT NOT NULL,
    borrow_token_decimals INTEGER NOT NULL,
    sorted_troves_address TEXT NOT NULL,
    dutch_desk_address TEXT NOT NULL,
    auction_address TEXT NOT NULL,
    price_oracle_address TEXT NOT NULL,
    one_pct_raw NUMERIC(78, 0) NOT NULL,
    min_debt_raw NUMERIC(78, 0),
    safe_collateral_ratio_raw NUMERIC(78, 0),
    minimum_collateral_ratio_raw NUMERIC(78, 0),
    max_penalty_collateral_ratio_raw NUMERIC(78, 0),
    min_liquidation_fee_raw NUMERIC(78, 0),
    max_liquidation_fee_raw NUMERIC(78, 0),
    min_annual_interest_rate_raw NUMERIC(78, 0),
    max_annual_interest_rate_raw NUMERIC(78, 0),
    oracle_description TEXT,
    raw_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    discovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chain_id, market_address)
);
ALTER TABLE flex_market_dim ADD COLUMN IF NOT EXISTS one_pct_raw NUMERIC(78, 0);
CREATE INDEX IF NOT EXISTS idx_flex_market_status
    ON flex_market_dim(market_status, deployment_block DESC);

CREATE TABLE IF NOT EXISTS flex_market_snapshots (
    chain_id INTEGER NOT NULL,
    market_address TEXT NOT NULL,
    sampled_hour TIMESTAMPTZ NOT NULL,
    block_number BIGINT NOT NULL,
    block_hash TEXT NOT NULL,
    block_time TIMESTAMPTZ NOT NULL,
    contract_version TEXT NOT NULL,
    collateral_raw NUMERIC(78, 0) NOT NULL,
    debt_raw NUMERIC(78, 0) NOT NULL,
    weighted_debt_raw NUMERIC(78, 0) NOT NULL,
    deposits_raw NUMERIC(78, 0) NOT NULL,
    idle_liquidity_raw NUMERIC(78, 0) NOT NULL,
    collateral_price_in_borrow_wad NUMERIC(78, 0) NOT NULL,
    borrow_usd_price_raw NUMERIC(78, 0) NOT NULL,
    borrow_usd_price_decimals INTEGER NOT NULL,
    collateral_usd_e18 NUMERIC(78, 0) NOT NULL,
    debt_usd_e18 NUMERIC(78, 0) NOT NULL,
    deposits_usd_e18 NUMERIC(78, 0) NOT NULL,
    idle_liquidity_usd_e18 NUMERIC(78, 0) NOT NULL,
    utilization_wad NUMERIC(78, 0) NOT NULL,
    lender_apr_wad NUMERIC(78, 0) NOT NULL,
    avg_borrow_rate_raw NUMERIC(78, 0) NOT NULL,
    source TEXT NOT NULL,
    collected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chain_id, market_address, sampled_hour),
    FOREIGN KEY (chain_id, market_address)
        REFERENCES flex_market_dim(chain_id, market_address) ON DELETE CASCADE
);
ALTER TABLE flex_market_snapshots ADD COLUMN IF NOT EXISTS borrow_usd_feed_address TEXT;
CREATE INDEX IF NOT EXISTS idx_flex_snapshots_time
    ON flex_market_snapshots(sampled_hour DESC, market_address);

CREATE TABLE IF NOT EXISTS flex_events (
    chain_id INTEGER NOT NULL,
    market_address TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    contract_address TEXT NOT NULL,
    block_number BIGINT NOT NULL,
    block_hash TEXT NOT NULL,
    block_time TIMESTAMPTZ NOT NULL,
    tx_hash TEXT NOT NULL,
    log_index INTEGER NOT NULL,
    event_name TEXT NOT NULL,
    event_topic0 TEXT NOT NULL,
    actors JSONB NOT NULL DEFAULT '{}'::jsonb,
    amounts JSONB NOT NULL DEFAULT '{}'::jsonb,
    raw_event JSONB NOT NULL DEFAULT '{}'::jsonb,
    source TEXT NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chain_id, tx_hash, log_index),
    FOREIGN KEY (chain_id, market_address)
        REFERENCES flex_market_dim(chain_id, market_address) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_flex_events_time
    ON flex_events(block_time DESC, market_address, event_name);
CREATE INDEX IF NOT EXISTS idx_flex_events_market_block
    ON flex_events(chain_id, market_address, block_number DESC, log_index DESC);
CREATE INDEX IF NOT EXISTS idx_flex_events_market_event_block
    ON flex_events(chain_id, market_address, event_name, block_number DESC, log_index DESC);
CREATE INDEX IF NOT EXISTS idx_flex_events_trove_id
    ON flex_events(chain_id, market_address, (amounts->>'trove_id'), block_number DESC, log_index DESC)
    WHERE (amounts->>'trove_id') IS NOT NULL;

CREATE TABLE IF NOT EXISTS flex_sync_state (
    stream_name TEXT PRIMARY KEY,
    chain_id INTEGER NOT NULL,
    cursor BIGINT,
    observed_at TIMESTAMPTZ,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS flex_reconciliations (
    id BIGSERIAL PRIMARY KEY,
    checked_at TIMESTAMPTZ NOT NULL,
    api_block_number BIGINT,
    api_block_time TIMESTAMPTZ,
    rpc_block_number BIGINT NOT NULL,
    verdict TEXT NOT NULL,
    market_results JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_url TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_flex_reconciliations_checked
    ON flex_reconciliations(checked_at DESC);

CREATE TABLE IF NOT EXISTS flex_redemption_priority_current (
    chain_id INTEGER NOT NULL,
    market_address TEXT NOT NULL,
    source_block_number BIGINT,
    source_block_time TIMESTAMPTZ,
    total_debt_raw NUMERIC(78, 0),
    points JSONB NOT NULL DEFAULT '[]'::jsonb,
    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_url TEXT NOT NULL,
    fetched_at TIMESTAMPTZ,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_error TEXT,
    PRIMARY KEY (chain_id, market_address),
    FOREIGN KEY (chain_id, market_address)
        REFERENCES flex_market_dim(chain_id, market_address) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS flex_trove_health_current (
    chain_id INTEGER NOT NULL,
    market_address TEXT NOT NULL,
    source_block_number BIGINT,
    source_block_time TIMESTAMPTZ,
    active_troves INTEGER,
    total_collateral_raw NUMERIC(78, 0),
    total_debt_raw NUMERIC(78, 0),
    median_ltv_wad NUMERIC(78, 0),
    maximum_position_ltv_wad NUMERIC(78, 0),
    minimum_buffer_wad NUMERIC(78, 0),
    near_max_troves INTEGER,
    debt_near_max_raw NUMERIC(78, 0),
    largest_debt_share_wad NUMERIC(78, 0),
    source_url TEXT NOT NULL,
    fetched_at TIMESTAMPTZ,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_error TEXT,
    PRIMARY KEY (chain_id, market_address),
    FOREIGN KEY (chain_id, market_address)
        REFERENCES flex_market_dim(chain_id, market_address) ON DELETE CASCADE
);
"""
