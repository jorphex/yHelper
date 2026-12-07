from __future__ import annotations

LOCKED_YVUSD_ADDRESS = "0xaaafea48472f77563961cdb53291dedfb46f9040"
YVUSD_ADDRESS = "0x696d02db93291651ed510704c9b286841d506987"

CHAIN_LABELS = {
    1: "Ethereum",
    10: "Optimism",
    100: "Gnosis",
    137: "Polygon",
    146: "Sonic",
    8453: "Base",
    42161: "Arbitrum",
    747474: "Katana",
}

STYFI_REWARD_TOKEN_DEFAULT = {"address": None, "symbol": "yvUSDC-1", "decimals": 6}

STYFI_CONTRACTS = {
    "yfi": "0x0bc529c00c6401aef6d220be8c6ea1667f6ad93e",
    "styfi": "0x42b25284e8ae427d79da78b65dffc232aaecc016",
    "styfix": "0x9c42461aa8422926e3aef7b1c6e3743597149d79",
    "reward_distributor": "0xd31911a33a5577be233dc096f6f5a7e496ff5934",
    "styfi_reward_distributor": "0x95547ede56cf74b73dd78a37f547127dffda6113",
    "styfix_reward_distributor": "0x952b31960c97e76362ac340d07d183ada15e3d6e",
    "reward_claimer": "0xa82454009e01ae697012a73cb232d85e61b05e50",
    "veyfi_reward_distributor": "0x2548bf65916fdabb5a5673fc4225011ff29ee884",
    "liquid_locker_reward_distributor": "0x7efc3953bed2fc20b9f825ebffab1cc8b072a000",
    "vote_boost_reward_distributor": "0xa139250bcb3880a97c75fd4287d5bf2a6caf98a3",
}

STYFI_INTERNAL_ACTIVITY_ACCOUNTS = {
    STYFI_CONTRACTS["styfi"],
    STYFI_CONTRACTS["styfix"],
    STYFI_CONTRACTS["styfi_reward_distributor"],
    STYFI_CONTRACTS["styfix_reward_distributor"],
    STYFI_CONTRACTS["reward_claimer"],
    STYFI_CONTRACTS["reward_distributor"],
    STYFI_CONTRACTS["veyfi_reward_distributor"],
    STYFI_CONTRACTS["liquid_locker_reward_distributor"],
}

YLOCKER_REWARD_TOKEN = {
    "address": "0xbf319ddc2edc1eb6fdf9910e39b37be221c8805f",
    "symbol": "yvcrvUSD-2",
    "decimals": 18,
    "asset_symbol": "crvUSD",
    "asset_decimals": 18,
}

YLOCKER_PRODUCTS = {
    "ycrv": {
        "label": "yCRV",
        "distributor": "0xb226c52eb411326cdb54824a88abafdaaff16d3d",
        "official_depositors": {"0x642a16a7885d7a8b9353e2a4b68834f31389dc2c"},
    },
    "yyb": {
        "label": "yYB",
        "distributor": "0x1d02f6a86ed5650f93e40fcd62fa5727c32ad746",
        "official_depositors": {"0x4444aaaacdba5580282365e25b16309bd770ce4a"},
    },
}

FLEX_USDC_USD_FEED = "0x8fffffd4afb6115b954bd326cbe7b4ba576818f6"
FLEX_BORROW_USD_FEEDS = {
    "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": FLEX_USDC_USD_FEED,
    "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": "0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419",
    "0xa3931d71877c0e7a3148cb7eb4463524fec27fbd": "0xff30586cd0f29ed462364c7e81375fc0c71219b1",  # sUSDS -> USDS/USD
}
# ERC-4626 borrow tokens whose USD price is convertToAssets(1e18) * underlying Chainlink feed.
FLEX_ERC4626_BORROW_TOKENS = frozenset({
    "0xa3931d71877c0e7a3148cb7eb4463524fec27fbd",  # sUSDS
})
