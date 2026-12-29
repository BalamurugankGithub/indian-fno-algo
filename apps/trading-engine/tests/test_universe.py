import json

import pytest
from pydantic import ValidationError

from app.universe import UnderlyingUniverse, get_enabled_underlyings, get_live_feed_underlyings, load_universe


def test_default_universe_keeps_supported_indices_available_but_streams_only_nifty():
    enabled = {item.symbol for item in get_enabled_underlyings()}
    live_feed = {item.symbol for item in get_live_feed_underlyings()}
    assert enabled == {"NIFTY", "BANKNIFTY"}
    assert live_feed == {"NIFTY"}


def test_sensex_is_preconfigured_for_future_enablement():
    universe = load_universe()
    sensex = next(item for item in universe.underlyings if item.symbol == "SENSEX")
    assert sensex.exchange == "BSE"
    assert sensex.enabled is False
    assert sensex.market_data_mode == "LTP"
    banknifty = next(item for item in universe.underlyings if item.symbol == "BANKNIFTY")
    assert banknifty.enabled is True
    assert banknifty.live_feed_enabled is False


def test_universe_rejects_duplicate_symbols():
    with pytest.raises(ValidationError):
        UnderlyingUniverse.model_validate({
            "schema_version": 1,
            "underlyings": [
                {"symbol": "NIFTY", "display_name": "Nifty", "exchange": "NSE"},
                {"symbol": "NIFTY", "display_name": "Duplicate", "exchange": "NSE"}
            ]
        })


def test_universe_can_be_extended_without_code_changes(tmp_path, monkeypatch):
    config = {
        "schema_version": 1,
        "underlyings": [
            {"symbol": "NIFTY", "display_name": "NIFTY 50", "exchange": "NSE"},
            {"symbol": "BANKNIFTY", "display_name": "NIFTY BANK", "exchange": "NSE"},
            {"symbol": "SENSEX", "display_name": "S&P BSE SENSEX", "exchange": "BSE"}
        ]
    }
    config_file = tmp_path / "underlyings.json"
    config_file.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("UNDERLYING_UNIVERSE_CONFIG", str(config_file))

    enabled = {item.symbol for item in get_enabled_underlyings()}
    assert enabled == {"NIFTY", "BANKNIFTY", "SENSEX"}
