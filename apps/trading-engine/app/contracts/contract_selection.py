from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.contracts.market_data import OptionType


class OptionContractSelectionRequest(BaseModel):
    underlying: str = Field(min_length=1, max_length=20)
    option_type: OptionType
    spot_price: Decimal = Field(gt=0)
    expiry_date: date | None = None
    moneyness: Literal["ATM", "ITM", "OTM"] = "ATM"
    max_distance_pct: Decimal = Field(default=Decimal("5"), gt=0, le=20)
