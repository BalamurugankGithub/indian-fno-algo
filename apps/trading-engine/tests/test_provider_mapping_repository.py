from datetime import datetime, timezone
import os

import psycopg
import pytest

from app.storage.provider_mappings import ProviderInstrumentMappingRepository


DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")
INSTRUMENT_ID = "TEST:PROVIDER-MAPPING-REPOSITORY:INDEX"
SECOND_INSTRUMENT_ID = "TEST:PROVIDER-MAPPING-REPOSITORY:SECOND"


@pytest.fixture
def repository():
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            """
            INSERT INTO instruments (
                instrument_id, exchange, segment, instrument_type,
                trading_symbol, tick_size
            ) VALUES (%s, 'NSE', 'EQUITY', 'INDEX', 'PROVIDER-REPOSITORY-TEST', 0.05)
            ON CONFLICT (instrument_id) DO UPDATE SET is_active = TRUE
            """,
            (INSTRUMENT_ID,),
        )
        connection.execute(
            """
            INSERT INTO instruments (
                instrument_id, exchange, segment, instrument_type,
                trading_symbol, tick_size
            ) VALUES (%s, 'NSE', 'EQUITY', 'INDEX', 'PROVIDER-REPOSITORY-TEST-SECOND', 0.05)
            ON CONFLICT (instrument_id) DO UPDATE SET is_active = TRUE
            """,
            (SECOND_INSTRUMENT_ID,),
        )
    repo = ProviderInstrumentMappingRepository(DATABASE_URL)
    yield repo
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "DELETE FROM provider_instrument_mappings WHERE instrument_id = %s",
            (INSTRUMENT_ID,),
        )
        connection.execute(
            "DELETE FROM provider_instrument_mappings WHERE instrument_id = %s",
            (SECOND_INSTRUMENT_ID,),
        )
        connection.execute(
            "DELETE FROM instruments WHERE instrument_id IN (%s, %s)",
            (INSTRUMENT_ID, SECOND_INSTRUMENT_ID),
        )


def _insert_verified_mapping(
    provider_id: str,
    token: str,
    *,
    is_active: bool = True,
    instrument_id: str = INSTRUMENT_ID,
):
    """Seed a record as if a trusted instrument-master verifier approved it."""
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            """
            INSERT INTO provider_instrument_mappings (
                provider_id, instrument_id, exchange_segment,
                provider_security_id, verified_at, is_active
            ) VALUES (%s, %s, 'NSE_FNO', %s, %s, %s)
            """,
            (provider_id, instrument_id, token, datetime.now(timezone.utc), is_active),
        )


def test_saved_candidate_mapping_is_unverified_and_cannot_resolve(repository):
    saved = repository.save_mapping(
        "lemonn", INSTRUMENT_ID, "nse_fno", "NIFTY-OPT-CE-12345"
    )

    assert saved["provider_id"] == "LEMONN"
    assert saved["verified_at"] is None
    assert repository.resolve_instrument_id(
        "LEMONN", "NSE_FNO", "NIFTY-OPT-CE-12345"
    ) is None


def test_repository_does_not_accept_caller_supplied_verification(repository):
    with pytest.raises(TypeError, match="verified_at"):
        repository.save_mapping(
            "INDMONEY",
            INSTRUMENT_ID,
            "NSE_FNO",
            "contract_token_ABC123",
            verified_at=datetime.now(timezone.utc),
        )


def test_only_active_verified_mapping_resolves_to_canonical_instrument(repository):
    _insert_verified_mapping("INDMONEY", "contract_token_ABC123")

    assert repository.resolve_instrument_id(
        "indmoney", "nse_fno", "contract_token_ABC123"
    ) == INSTRUMENT_ID


def test_inactive_verified_mapping_does_not_resolve(repository):
    _insert_verified_mapping("GROWW", "12345", is_active=False)

    assert repository.resolve_instrument_id("GROWW", "NSE_FNO", "12345") is None


def test_updating_candidate_clears_prior_verification(repository):
    _insert_verified_mapping("DHAN", "67890")

    saved = repository.save_mapping(
        "DHAN", INSTRUMENT_ID, "NSE_FNO", "67891"
    )

    assert saved["provider_security_id"] == "67891"
    assert saved["verified_at"] is None
    assert repository.resolve_instrument_id("DHAN", "NSE_FNO", "67890") is None

def test_list_verified_mappings_returns_only_active_numeric_dhan_tokens(repository):
    _insert_verified_mapping("DHAN", "67890")
    _insert_verified_mapping(
        "DHAN", "67891", is_active=False, instrument_id=SECOND_INSTRUMENT_ID
    )

    assert repository.list_verified_mappings("DHAN") == {
        (2, 67890): INSTRUMENT_ID,
    }


def test_expired_canonical_instrument_cannot_resolve_verified_mapping(repository):
    _insert_verified_mapping("DHAN", "expired-token")
    with psycopg.connect(DATABASE_URL) as connection:
        connection.execute(
            "UPDATE instruments SET is_active = FALSE WHERE instrument_id = %s",
            (INSTRUMENT_ID,),
        )

    assert repository.resolve_instrument_id("DHAN", "NSE_FNO", "expired-token") is None
    assert repository.list_verified_mappings("DHAN") == {}


def test_list_verified_mappings_can_be_scoped_to_active_canonical_instruments(repository):
    _insert_verified_mapping("DHAN", "67890", instrument_id=INSTRUMENT_ID)
    _insert_verified_mapping("DHAN", "67892", instrument_id=SECOND_INSTRUMENT_ID)

    assert repository.list_verified_mappings(
        "DHAN", instrument_ids={SECOND_INSTRUMENT_ID}
    ) == {
        (2, 67892): SECOND_INSTRUMENT_ID,
    }
    assert repository.list_verified_mappings("DHAN", instrument_ids=set()) == {}
