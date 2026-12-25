import hashlib
import io

import pytest

from app.ingestion import dhan_instrument_master as dhan


HEADER = (
    "SEM_SMST_SECURITY_ID,SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_INSTRUMENT_NAME,"
    "SEM_TRADING_SYMBOL,SEM_LOT_UNITS,SEM_TICK_SIZE,SEM_EXPIRY_DATE,"
    "SEM_STRIKE_PRICE,SEM_OPTION_TYPE,SM_SYMBOL_NAME\n"
)
VALID = HEADER + (
    "12345,NSE,D,OPTIDX,NIFTY27JAN27000CE,65,0.05,2027-01-28,27000,CE,NIFTY\n"
    "13,NSE,I,INDEX,NIFTY,1,0.05,,,,NIFTY\n"
)


class FakeResponse(io.BytesIO):
    def __init__(self, body, final_url=dhan.DHAN_COMPACT_MASTER_URL):
        super().__init__(body)
        self.final_url = final_url

    def geturl(self):
        return self.final_url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_dhan_download_normalizes_official_rows_and_keeps_source(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["timeout"] = timeout
        return FakeResponse(VALID.encode())

    monkeypatch.setattr(dhan, "urlopen", fake_urlopen)
    normalized, source, digest = dhan.fetch_dhan_instrument_master()

    assert source == dhan.DHAN_COMPACT_MASTER_URL
    assert digest == hashlib.sha256(VALID.encode()).hexdigest()
    assert seen["url"] == dhan.DHAN_COMPACT_MASTER_URL
    assert "NSE_FNO,12345,NIFTY27JAN27000CE,NIFTY" in normalized
    assert "IDX_I,13,NIFTY" in normalized


def test_dhan_download_rejects_redirect_to_untrusted_host(monkeypatch):
    monkeypatch.setattr(
        dhan,
        "urlopen",
        lambda request, timeout: FakeResponse(
            VALID.encode(), "https://attacker.example/master.csv"
        ),
    )
    with pytest.raises(dhan.DhanInstrumentMasterError, match="redirected"):
        dhan.fetch_dhan_instrument_master()


def test_dhan_download_rejects_missing_provider_columns(monkeypatch):
    monkeypatch.setattr(
        dhan,
        "urlopen",
        lambda request, timeout: FakeResponse(b"security_id,symbol\n1,NIFTY\n"),
    )
    with pytest.raises(dhan.DhanInstrumentMasterError, match="missing required columns"):
        dhan.fetch_dhan_instrument_master()


def test_dhan_download_rejects_duplicate_provider_tokens(monkeypatch):
    duplicate = VALID + "12345,NSE,D,OPTIDX,DUPLICATE,65,0.05,2027-01-28,27000,CE\n"
    monkeypatch.setattr(
        dhan,
        "urlopen",
        lambda request, timeout: FakeResponse(duplicate.encode()),
    )
    with pytest.raises(dhan.DhanInstrumentMasterError, match="duplicate"):
        dhan.fetch_dhan_instrument_master()
