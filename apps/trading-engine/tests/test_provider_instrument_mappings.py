import os

import psycopg
import pytest


DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration database is not configured")

INSTRUMENT_ID = "TEST:PROVIDER-MAPPING:INDEX"


@pytest.fixture
def connection():
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            """
            INSERT INTO instruments (
                instrument_id, exchange, segment, instrument_type,
                trading_symbol, tick_size
            ) VALUES (%s, 'NSE', 'DERIVATIVES', 'INDEX', 'PROVIDER-TEST', 0.05)
            ON CONFLICT (instrument_id) DO NOTHING
            """,
            (INSTRUMENT_ID,),
        )
        yield conn
        conn.execute(
            "DELETE FROM provider_instrument_mappings WHERE instrument_id = %s",
            (INSTRUMENT_ID,),
        )
        conn.execute("DELETE FROM instruments WHERE instrument_id = %s", (INSTRUMENT_ID,))


@pytest.mark.parametrize(
    ("provider_id", "security_id"),
    [
        ("LEMONN", "NIFTY-OPT-CE-12345"),
        ("INDMONEY", "contract_token_ABC123"),
        ("GROWW", "12345"),
        ("DHAN", "67890"),
    ],
)
def test_provider_mapping_accepts_provider_specific_opaque_identifiers(connection, provider_id, security_id):
    connection.execute(
        """
        INSERT INTO provider_instrument_mappings (
            provider_id, instrument_id, exchange_segment, provider_security_id
        ) VALUES (%s, %s, 'NSE_FNO', %s)
        """,
        (provider_id, INSTRUMENT_ID, security_id),
    )

    row = connection.execute(
        """
        SELECT provider_id, provider_security_id
        FROM provider_instrument_mappings
        WHERE provider_id = %s AND instrument_id = %s
        """,
        (provider_id, INSTRUMENT_ID),
    ).fetchone()

    assert row == (provider_id, security_id)


def test_provider_mapping_rejects_blank_identifiers(connection):
    with pytest.raises(psycopg.errors.CheckViolation):
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO provider_instrument_mappings (
                    provider_id, instrument_id, exchange_segment, provider_security_id
                ) VALUES (' ', %s, 'NSE_FNO', 'token')
                """,
                (INSTRUMENT_ID,),
            )
