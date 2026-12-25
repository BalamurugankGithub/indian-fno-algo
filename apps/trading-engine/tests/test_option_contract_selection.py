from datetime import date
from decimal import Decimal

from app.storage.postgres_candles import PostgresCandleRepository


def contract(expiry, strike):
    return {
        "instrument_id": f"NSE:NIFTY:{expiry}:{strike}:CE",
        "underlying_symbol": "NIFTY",
        "expiry_date": date.fromisoformat(expiry),
        "strike_price": Decimal(str(strike)),
        "option_type": "CE",
        "lot_size": 65,
        "is_active": True,
    }


def make_repository(monkeypatch, contracts):
    repository = PostgresCandleRepository("postgresql://unused")

    def list_contracts(**kwargs):
        rows = contracts
        if kwargs.get("expiry"):
            rows = [row for row in rows if row["expiry_date"].isoformat() == kwargs["expiry"]]
        if kwargs.get("underlying"):
            rows = [row for row in rows if row["underlying_symbol"] == kwargs["underlying"]]
        if kwargs.get("option_type"):
            rows = [row for row in rows if row["option_type"] == kwargs["option_type"]]
        return rows

    monkeypatch.setattr(repository, "list_contracts", list_contracts)
    return repository


def test_option_selector_prefers_nearest_expiry_then_nearest_atm_strike(monkeypatch):
    contracts = [
        contract("2027-01-07", 22000),
        contract("2026-12-31", 21900),
        contract("2026-12-31", 22050),
        contract("2026-12-31", 22100),
    ]
    repository = make_repository(monkeypatch, contracts)

    result = repository.select_option_contract(
        underlying="NIFTY",
        option_type="CE",
        spot_price=Decimal("22020"),
        max_distance_pct=Decimal("2"),
    )

    assert result["expiry_date"] == "2026-12-31"
    assert result["selected_contract"]["strike_price"] == Decimal("22050")
    assert result["selection_method"] == "NEAREST_EXPIRY_ATM"


def test_option_selector_applies_strict_call_itm_filter(monkeypatch):
    repository = make_repository(monkeypatch, [
        contract("2026-12-31", 22000),
        contract("2026-12-31", 21900),
        contract("2026-12-31", 22100),
    ])

    result = repository.select_option_contract(
        underlying="NIFTY",
        option_type="CE",
        spot_price=Decimal("22000"),
        moneyness="ITM",
        max_distance_pct=Decimal("5"),
    )

    assert result["selected_contract"]["strike_price"] == Decimal("21900")


def test_option_selector_honors_exact_expiry_and_distance_limit(monkeypatch):
    repository = make_repository(monkeypatch, [
        contract("2026-12-31", 22000),
        contract("2027-01-07", 22000),
        contract("2026-12-31", 23000),
    ])

    result = repository.select_option_contract(
        underlying="NIFTY",
        option_type="CE",
        spot_price=Decimal("22000"),
        expiry_date=date(2027, 1, 7),
        max_distance_pct=Decimal("1"),
    )

    assert result["expiry_date"] == "2027-01-07"
    assert result["selected_contract"]["strike_price"] == Decimal("22000")


def test_option_selector_returns_none_when_no_contract_within_distance(monkeypatch):
    repository = make_repository(monkeypatch, [contract("2026-12-31", 24000)])
    result = repository.select_option_contract(
        underlying="NIFTY",
        option_type="CE",
        spot_price=Decimal("22000"),
        max_distance_pct=Decimal("2"),
    )
    assert result is None
