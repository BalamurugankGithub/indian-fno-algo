"""Exact-field reconciliation of staged provider contracts against canonical instruments."""
from collections import Counter
from decimal import Decimal
from typing import Any


SEGMENT_EXCHANGES = {"NSE_FNO": "NSE", "BSE_FNO": "BSE"}


def reconcile_provider_contracts(
    provider_rows: list[dict[str, Any]],
    canonical_rows: list[dict[str, Any]],
    enabled_underlyings: set[str],
) -> dict[str, Any]:
    """Produce a non-mutating reconciliation preview; never verifies mappings."""
    by_identity: dict[tuple, list[dict[str, Any]]] = {}
    for item in canonical_rows:
        identity = (
            item["exchange"], item["underlying_symbol"], item["instrument_type"],
            item["expiry_date"], item["strike_price"], item["option_type"],
            item["lot_size"], item["tick_size"],
        )
        by_identity.setdefault(identity, []).append(item)

    candidates: list[dict[str, Any]] = []
    for row in provider_rows:
        segment = str(row["exchange_segment"]).upper()
        exchange = SEGMENT_EXCHANGES.get(segment)
        underlying = (row.get("underlying_symbol") or "").strip().upper()
        expiry = row.get("expiry_date")
        option_type = (row.get("option_type") or "").strip().upper() or None
        strike = row.get("strike_price")
        lot_size = row.get("lot_size")
        tick_size = row.get("tick_size")
        reason = None
        if exchange is None:
            reason = "UNSUPPORTED_EXCHANGE_SEGMENT"
        elif not underlying:
            reason = "MISSING_UNDERLYING_SYMBOL"
        elif underlying not in enabled_underlyings:
            reason = "UNDERLYING_NOT_ENABLED"
        elif expiry is None:
            reason = "MISSING_EXPIRY"
        elif lot_size is None or tick_size is None:
            reason = "MISSING_LOT_OR_TICK_SIZE"
        elif option_type is not None and strike is None:
            reason = "MISSING_OPTION_STRIKE"
        elif option_type is None and strike is not None:
            reason = "FUTURE_MUST_NOT_HAVE_STRIKE"
        elif option_type not in {None, "CE", "PE"}:
            reason = "INVALID_OPTION_TYPE"

        instrument_type = "OPTION" if option_type else "FUTURE"
        identity = (
            exchange, underlying, instrument_type, expiry, strike,
            option_type, lot_size, tick_size,
        )
        matches = [] if reason else by_identity.get(identity, [])
        if reason:
            status = reason
        elif len(matches) == 0:
            status = "NO_CANONICAL_MATCH"
        elif len(matches) > 1:
            status = "AMBIGUOUS_CANONICAL_MATCH"
        else:
            status = "MATCHED"
        candidates.append({
            "row_number": row["row_number"],
            "exchange_segment": segment,
            "provider_security_id": row["provider_security_id"],
            "trading_symbol": row["trading_symbol"],
            "underlying_symbol": underlying or None,
            "status": status,
            "candidate_instrument_id": matches[0]["instrument_id"] if len(matches) == 1 else None,
            "candidate_count": len(matches),
        })

    matched_counts = Counter(
        item["candidate_instrument_id"]
        for item in candidates if item["status"] == "MATCHED"
    )
    for item in candidates:
        if item["status"] == "MATCHED" and matched_counts[item["candidate_instrument_id"]] > 1:
            item["status"] = "CONFLICTING_PROVIDER_ROWS"
            item["candidate_instrument_id"] = None

    counts = Counter(item["status"] for item in candidates)
    return {
        "total_rows": len(candidates),
        "matched_rows": counts["MATCHED"],
        "unresolved_rows": len(candidates) - counts["MATCHED"],
        "status_counts": dict(sorted(counts.items())),
        "rows": candidates,
        "verification_performed": False,
        "mappings_created": 0,
        "trust_status": "UNVERIFIED_SOURCE",
    }
