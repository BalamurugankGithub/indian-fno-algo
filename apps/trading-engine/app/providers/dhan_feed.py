"""Pure parser for DhanHQ v2 binary market-feed snapshots.

No socket is opened here. Callers must supply verified provider-to-canonical
instrument mappings loaded from provider_instrument_mappings.
"""
import struct
from datetime import datetime, timezone
from decimal import Decimal

from app.contracts.market_tick import MarketTick

TICKER_PACKET = struct.Struct("<BHBIfI")
QUOTE_PACKET = struct.Struct("<BHBIfHIfIIIffff")
FULL_PACKET = struct.Struct("<BHBIfHIfIIIIIIffff100s")


def parse_dhan_packet(
    packet: bytes,
    instrument_mapping: dict[tuple[int, int], str],
) -> MarketTick:
    if not packet:
        raise ValueError("Empty Dhan market-feed packet")
    packet_type = packet[0]
    if packet_type == 2:
        if len(packet) < TICKER_PACKET.size:
            raise ValueError("Truncated Dhan ticker packet")
        fields = TICKER_PACKET.unpack_from(packet)
        segment, security_id, ltp, last_trade_epoch = fields[2], fields[3], fields[4], fields[5]
        values = {"last_quantity": None, "cumulative_volume": None}
    elif packet_type == 4:
        if len(packet) < QUOTE_PACKET.size:
            raise ValueError("Truncated Dhan quote packet")
        fields = QUOTE_PACKET.unpack_from(packet)
        segment, security_id, ltp, last_trade_epoch = fields[2], fields[3], fields[4], fields[6]
        values = {
            "last_quantity": fields[5], "cumulative_volume": fields[8],
            "open": Decimal(str(fields[11])), "close": Decimal(str(fields[12])),
            "high": Decimal(str(fields[13])), "low": Decimal(str(fields[14])),
        }
    elif packet_type == 8:
        if len(packet) < FULL_PACKET.size:
            raise ValueError("Truncated Dhan full packet")
        fields = FULL_PACKET.unpack_from(packet)
        segment, security_id, ltp, last_trade_epoch = fields[2], fields[3], fields[4], fields[6]
        values = {
            "last_quantity": fields[5], "cumulative_volume": fields[8],
            "open_interest": fields[11], "open": Decimal(str(fields[14])),
            "close": Decimal(str(fields[15])), "high": Decimal(str(fields[16])),
            "low": Decimal(str(fields[17])),
        }
    else:
        raise ValueError(f"Unsupported Dhan market-feed packet type: {packet_type}")

    canonical_id = instrument_mapping.get((segment, security_id))
    if canonical_id is None:
        raise ValueError("Dhan packet has no verified canonical instrument mapping")
    if last_trade_epoch <= 0:
        raise ValueError("Dhan packet has an invalid last-traded timestamp")

    return MarketTick(
        instrument_id=canonical_id,
        timestamp=datetime.fromtimestamp(last_trade_epoch, tz=timezone.utc),
        last_price=Decimal(str(ltp)),
        **values,
    )
