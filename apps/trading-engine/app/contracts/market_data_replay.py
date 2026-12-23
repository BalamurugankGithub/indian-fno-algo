from datetime import datetime
from pydantic import BaseModel, Field, model_validator

from app.contracts.market_data import CandleInterval


class PaperMarketDataReplayRequest(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)
    instrument_id: str = Field(min_length=1, max_length=100)
    interval: CandleInterval
    start: datetime
    end: datetime
    limit: int = Field(default=50000, ge=1, le=50000)

    @model_validator(mode="after")
    def validate_range(self):
        if self.start.tzinfo is None or self.start.utcoffset() is None:
            raise ValueError("start must include a timezone offset")
        if self.end.tzinfo is None or self.end.utcoffset() is None:
            raise ValueError("end must include a timezone offset")
        if self.start >= self.end:
            raise ValueError("start must be earlier than end")
        return self
