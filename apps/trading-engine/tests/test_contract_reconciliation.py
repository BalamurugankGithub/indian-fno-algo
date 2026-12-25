from datetime import date
from decimal import Decimal

from app.ingestion.contract_reconciliation import reconcile_provider_contracts


def provider_row(**overrides):
    row = {
        "row_number": 2,
        "exchange_segment": "NSE_FNO",
        "provider_security_id": "12345",
        "trading_symbol": "NIFTY27JAN25000CE",
        "underlying_symbol": "NIFTY",
        "expiry_date": date(2027, 1, 28),
        "strike_price": Decimal("25000"),
        "option_type": "CE",
        "lot_size": 65,
        "tick_size": Decimal("0.05"),
    }
    return {**row, **overrides}


def canonical_row(**overrides):
    row = {
        "instrument_id": "NSE:NIFTY:2027-01-28:25000:CE",
        "exchange": "NSE",
        "underlying_symbol": "NIFTY",
        "instrument_type": "OPTION",
        "expiry_date": date(2027, 1, 28),
        "strike_price": Decimal("25000"),
        "option_type": "CE",
        "lot_size": 65,
        "tick_size": Decimal("0.05"),
    }
    return {**row, **overrides}


def test_exact_contract_identity_matches():
    result = reconcile_provider_contracts([provider_row()], [canonical_row()], {"NIFTY", "BANKNIFTY"})
    assert result["matched_rows"] == 1
    assert result["rows"][0]["candidate_instrument_id"] == canonical_row()["instrument_id"]
    assert result["verification_performed"] is False
    assert result["mappings_created"] == 0


def test_tick_size_mismatch_does_not_match():
    result = reconcile_provider_contracts(
        [provider_row()], [canonical_row(tick_size=Decimal("0.10"))], {"NIFTY"}
    )
    assert result["rows"][0]["status"] == "NO_CANONICAL_MATCH"


def test_underlying_outside_enabled_universe_is_unresolved():
    result = reconcile_provider_contracts(
        [provider_row(underlying_symbol="SENSEX")], [canonical_row()], {"NIFTY", "BANKNIFTY"}
    )
    assert result["rows"][0]["status"] == "UNDERLYING_NOT_ENABLED"


def test_unsupported_segment_is_unresolved():
    result = reconcile_provider_contracts(
        [provider_row(exchange_segment="NSE_EQ")], [canonical_row()], {"NIFTY"}
    )
    assert result["rows"][0]["status"] == "UNSUPPORTED_EXCHANGE_SEGMENT"


def test_multiple_canonical_matches_are_ambiguous():
    result = reconcile_provider_contracts(
        [provider_row()], [canonical_row(), canonical_row(instrument_id="another-id")], {"NIFTY"}
    )
    assert result["rows"][0]["status"] == "AMBIGUOUS_CANONICAL_MATCH"
    assert result["rows"][0]["candidate_instrument_id"] is None


def test_two_provider_rows_cannot_claim_one_canonical_contract():
    second = provider_row(row_number=3, provider_security_id="67890")
    result = reconcile_provider_contracts(
        [provider_row(), second], [canonical_row()], {"NIFTY"}
    )
    assert result["matched_rows"] == 0
    assert result["status_counts"]["CONFLICTING_PROVIDER_ROWS"] == 2
    assert all(row["candidate_instrument_id"] is None for row in result["rows"])


def test_future_identity_requires_exact_future_type():
    future = provider_row(
        trading_symbol="NIFTY27JANFUT",
        strike_price=None,
        option_type=None,
    )
    canonical = canonical_row(
        instrument_id="NSE:NIFTY:2027-01-28:FUT",
        instrument_type="FUTURE",
        strike_price=None,
        option_type=None,
    )
    result = reconcile_provider_contracts([future], [canonical], {"NIFTY"})
    assert result["matched_rows"] == 1
