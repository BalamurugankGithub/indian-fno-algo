import hashlib
import io

import pytest

from app.ingestion import dhan_instrument_master as dhan


# Compact compatibility fixture: the compact file does not have a dedicated
# UNDERLYING_SYMBOL field, so it is not the production F&O source.
HEADER = (
    "SEM_SMST_SECURITY_ID,SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_INSTRUMENT_NAME,"
    "SEM_TRADING_SYMBOL,SEM_LOT_UNITS,SEM_TICK_SIZE,SEM_EXPIRY_DATE,"
    "SEM_STRIKE_PRICE,SEM_OPTION_TYPE,SM_SYMBOL_NAME\n"
)
VALID = HEADER + (
    "12345,NSE,D,OPTIDX,NIFTY27JAN27000CE,65,0.05,2027-01-28,27000,CE,NIFTY\n"
    "13,NSE,I,INDEX,NIFTY,1,0.05,,,,NIFTY\n"
)

DETAILED = (
    "EXCH_ID,SEGMENT,SECURITY_ID,INSTRUMENT,UNDERLYING_SYMBOL,"
    "DISPLAY_NAME,LOT_SIZE,SM_EXPIRY_DATE,STRIKE_PRICE,OPTION_TYPE,TICK_SIZE\n"
    "NSE,D,12345,OPTIDX,NIFTY,NIFTY 28 JAN 27000 CALL,65,"
    "2027-01-28 00:00:00,27000,CE,0.05\n"
    "NSE,D,12346,FUTIDX,BANKNIFTY,BANKNIFTY FUT,30,"
    "2027-01-28 00:00:00,0,XX,0.05\n"
)


class FakeResponse(io.BytesIO):
    def __init__(self, body, final_url=dhan.DHAN_DETAILED_MASTER_URL):
        super().__init__(body)
        self.final_url = final_url

    def geturl(self):
        return self.final_url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_dhan_download_uses_detailed_master_and_derivative_underlying(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["timeout"] = timeout
        return FakeResponse(DETAILED.encode())

    monkeypatch.setattr(dhan, "urlopen", fake_urlopen)
    normalized, source, digest = dhan.fetch_dhan_instrument_master()

    assert source == dhan.DHAN_DETAILED_MASTER_URL
    assert seen["url"] == dhan.DHAN_DETAILED_MASTER_URL
    assert digest == hashlib.sha256(DETAILED.encode()).hexdigest()
    assert "NSE_FNO,12345,NIFTY 28 JAN 27000 CALL,NIFTY,2027-01-28,27000,CE,65,0.05" in normalized
    assert "NSE_FNO,12346,BANKNIFTY FUT,BANKNIFTY,2027-01-28,0,,30,0.05" in normalized


def test_dhan_download_retains_compact_alias_compatibility(monkeypatch):
    monkeypatch.setattr(
        dhan, "urlopen",
        lambda request, timeout: FakeResponse(VALID.encode()),
    )
    normalized, source, digest = dhan.fetch_dhan_instrument_master()
    assert source == dhan.DHAN_DETAILED_MASTER_URL
    assert digest == hashlib.sha256(VALID.encode()).hexdigest()
    assert "NSE_FNO,12345,NIFTY27JAN27000CE,NIFTY" in normalized


def test_dhan_download_rejects_redirect_to_untrusted_host(monkeypatch):
    monkeypatch.setattr(
        dhan,
        "urlopen",
        lambda request, timeout: FakeResponse(
            DETAILED.encode(), "https://attacker.example/master.csv"
        ),
    )
    with pytest.raises(dhan.DhanInstrumentMasterError, match="redirected"):
        dhan.fetch_dhan_instrument_master()


def test_dhan_download_rejects_missing_provider_columns(monkeypatch):
    monkeypatch.setattr(
        dhan, "urlopen",
        lambda request, timeout: FakeResponse(b"security_id,symbol\n1,NIFTY\n"),
    )
    with pytest.raises(dhan.DhanInstrumentMasterError, match="missing required columns"):
        dhan.fetch_dhan_instrument_master()


def test_dhan_download_rejects_duplicate_provider_tokens(monkeypatch):
    duplicate = VALID + "12345,NSE,D,OPTIDX,DUPLICATE,65,0.05,2027-01-28,27000,CE,NIFTY\n"
    monkeypatch.setattr(
        dhan, "urlopen",
        lambda request, timeout: FakeResponse(duplicate.encode()),
    )
    with pytest.raises(dhan.DhanInstrumentMasterError, match="duplicate"):
        dhan.fetch_dhan_instrument_master()
