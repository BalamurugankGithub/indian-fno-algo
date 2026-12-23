from pathlib import Path
import json

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.market_data import Exchange, InstrumentType, MarketSegment


class UnderlyingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=40)
    display_name: str = Field(min_length=1, max_length=100)
    exchange: Exchange
    enabled: bool = True
    segments: list[MarketSegment]
    instrument_types: list[InstrumentType]


class InstrumentUniverseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = Field(ge=1)
    description: str
    underlyings: list[UnderlyingConfig]

    def enabled_underlyings(self) -> list[UnderlyingConfig]:
        return [item for item in self.underlyings if item.enabled]

    def get_underlying(self, symbol: str) -> UnderlyingConfig | None:
        normalized = symbol.strip().upper()
        return next((item for item in self.underlyings if item.symbol == normalized), None)


def load_universe(path: str | Path) -> InstrumentUniverseConfig:
    """Load a validated instrument universe from JSON configuration."""
    config_path = Path(path)
    with config_path.open(encoding="utf-8") as config_file:
        return InstrumentUniverseConfig.model_validate(json.load(config_file))
