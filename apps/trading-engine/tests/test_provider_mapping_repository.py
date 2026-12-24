from datetime import datetime, timezone
import os

import psycopg
import pytest

from app.storage.provider_mappings import ProviderInstrumentMappingRepository


DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")
INSTRUMENT_ID = "TEST:PROVIDER-MAPPING-REPOSITORY:INDEX"


@pytest.fixture
def repository():
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            """
            INSERT INTO instruments (
                instrument_id, exchange, segment, instrument_type,
                trading_symbol, tick_size
            ) VALUES (%s, 'NSE', 'EQUITY', 'INDEX', 'PROVIDER-REPOSITORY-TEST', 0.05)
            ON CONFLICT (instrument_id) DO NOTHING
            """,
            (INSTRUMENT_ID,),
        )
    repo = ProviderInstrumentMappingRepository(DATABASE_URL)
    yield repo
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "DELETE FROM provider_instrument_mappings WHERE instrument_id = %s",
            (INSTRUMENT_ID,),
        )
        connection.execute("DELETE FROM instruments WHERE instrument_id = %s", (INSTRUMENT_ID,))


def test_unverified_mapping_is_stored_but_cannot_resolve(repository):
    repository.save_mapping(
        "lemonn", INSTRUMENT_ID, "nse_fno", "NIFTY-OPT-CE-12345"
    )

    assert repository.resolve_instrument_id(
        "LEMONN", "NSE_FNO", "NIFTY-OPT-CE-12345"
    ) is None
    rows = repository.list_for_instrument(INSTRUMENT_ID)
    assert len(rows) == 1
    assert rows[0]["provider_id"] == "LEMONN"
    assert rows[0]["verified_at"] is None


def test_verified_opaque_mapping_resolves_to_canonical_instrument(repository):
    verified_at = datetime.now(timezone.utc)
    saved = repository.save_mapping(
        "INDMONEY",
        INSTRUMENT_ID,
        "NSE_FNO",
        "contract_token_ABC123",
        verified_at=verified_at,
    )

    assert saved["verified_at"] is not None
    assert repository.resolve_instrument_id(
        "indmoney", "nse_fno", "contract_token_ABC123"
    ) == INSTRUMENT_ID


def test_inactive_verified_mapping_does_not_resolve(repository):
    repository.save_mapping(
        "GROWW",
        INSTRUMENT_ID,
        "NSE_FNO",
        "12345",
        verified_at=datetime.now(timezone.utc),
        is_active=False,
    )

    assert repository.resolve_instrument_id("GROWW", "NSE_FNO", "12345") is None


def test_mapping_rejects_blank_provider_identifiers_before_database_access(repository):
    with pytest.raises(ValueError, match="provider_security_id"):
        repository.save_mapping("DHAN", INSTRUMENT_ID, "NSE_FNO", "   ")
