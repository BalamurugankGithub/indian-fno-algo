"""Read-only PostgreSQL size and table-usage diagnostics."""
import os

import psycopg
from psycopg.rows import dict_row


def get_database_inventory(*, top_tables: int = 25) -> dict:
    """Return database and largest-table size metrics without changing data."""
    if not 1 <= top_tables <= 100:
        raise ValueError("top_tables must be between 1 and 100")
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured")

    with psycopg.connect(database_url, row_factory=dict_row) as connection:
        database = connection.execute(
            """
            SELECT current_database() AS database_name,
                   pg_database_size(current_database())::bigint AS size_bytes,
                   pg_size_pretty(pg_database_size(current_database())) AS size_pretty
            """
        ).fetchone()
        tables = connection.execute(
            """
            SELECT schemaname AS schema_name,
                   relname AS table_name,
                   GREATEST(n_live_tup, 0)::bigint AS estimated_live_rows,
                   GREATEST(n_dead_tup, 0)::bigint AS estimated_dead_rows,
                   pg_total_relation_size(relid)::bigint AS total_size_bytes,
                   pg_size_pretty(pg_total_relation_size(relid)) AS total_size_pretty,
                   pg_relation_size(relid)::bigint AS heap_size_bytes,
                   pg_indexes_size(relid)::bigint AS index_size_bytes
            FROM pg_stat_user_tables
            WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
            ORDER BY pg_total_relation_size(relid) DESC, schemaname, relname
            LIMIT %s
            """,
            (top_tables,),
        ).fetchall()
        table_count = connection.execute(
            """
            SELECT COUNT(*)::integer AS table_count
            FROM pg_stat_user_tables
            WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
            """
        ).fetchone()["table_count"]

    return {
        "database": dict(database),
        "table_count": table_count,
        "tables": [dict(row) for row in tables],
        "row_counts_are_estimates": True,
        "read_only": True,
        "cleanup_enabled": False,
    }
