from pathlib import Path

from app.contracts.market_data import Exchange
from app.contracts.universe import load_universe


CONFIG_PATH = Path(__file__).parents[1] / "config" / "instrument-universe.json"


def test_initial_universe_enables_only_nifty_and_banknifty():
    universe = load_universe(CONFIG_PATH)
    assert {item.symbol for item in universe.enabled_underlyings()} == {"NIFTY", "BANKNIFTY"}


def test_sensex_is_preconfigured_but_disabled_on_bse():
    universe = load_universe(CONFIG_PATH)
    sensex = universe.get_underlying("sensex")
    assert sensex is not None
    assert sensex.exchange == Exchange.BSE
    assert sensex.enabled is False


def test_unknown_underlying_does_not_get_implicitly_enabled():
    universe = load_universe(CONFIG_PATH)
    assert universe.get_underlying("FINNIFTY") is None
