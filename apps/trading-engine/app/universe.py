import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class UnderlyingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=30, pattern=r"^[A-Z0-9_-]+$")
    display_name: str = Field(min_length=1, max_length=80)
    exchange: Literal["NSE", "BSE"]
    enabled: bool = True
    live_feed_enabled: bool = True
    market_data_mode: Literal["LTP", "QUOTE", "FULL"] = "LTP"


class UnderlyingUniverse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(ge=1)
    underlyings: list[UnderlyingConfig]

    @model_validator(mode="after")
    def symbols_must_be_unique(self):
        symbols = [item.symbol for item in self.underlyings]
        if len(symbols) != len(set(symbols)):
            raise ValueError("Underlying symbols must be unique")
        return self


def load_universe() -> UnderlyingUniverse:
    configured_path = os.getenv("UNDERLYING_UNIVERSE_CONFIG")
    config_path = Path(configured_path) if configured_path else Path(__file__).parent / "config" / "underlyings.json"
    with config_path.open(encoding="utf-8") as config_file:
        return UnderlyingUniverse.model_validate(json.load(config_file))


def get_enabled_underlyings() -> list[UnderlyingConfig]:
    return [item for item in load_universe().underlyings if item.enabled]


def get_live_feed_underlyings() -> list[UnderlyingConfig]:
    return [item for item in get_enabled_underlyings() if item.live_feed_enabled]
