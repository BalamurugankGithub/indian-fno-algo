import struct
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.providers.dhan_feed import (
    DEPTH_LEVEL, FULL_PACKET, QUOTE_PACKET, TICKER_PACKET, parse_dhan_packet,
)

MAPPING = {(2, 12345): "NSE:NIFTY:INDEX"}


def test_parse_dhan_ticker_packet_to_canonical_tick():
    epoch = int(datetime(2026, 1, 5, 9, 15, tzinfo=timezone.utc).timestamp())
    packet = TICKER_PACKET.pack(2, TICKER_PACKET.size, 2, 12345, 25100.5, epoch)
    tick = parse_dhan_packet(packet, MAPPING)
    assert tick.instrument_id == "NSE:NIFTY:INDEX"
    assert tick.last_price == Decimal("25100.5")
    assert tick.timestamp.timestamp() == epoch
    assert tick.cumulative_volume is None
    assert tick.bid_price is None and tick.ask_price is None


def test_parse_dhan_quote_packet_fields():
    epoch = 1767604500
    packet = QUOTE_PACKET.pack(4, QUOTE_PACKET.size, 2, 12345, 25100.5, 25, epoch,
                               25050.0, 100000, 5000, 6000,
                               24900.0, 24800.0, 25200.0, 24750.0)
    tick = parse_dhan_packet(packet, MAPPING)
    assert tick.last_quantity == 25
    assert tick.cumulative_volume == 100000
    assert tick.open == Decimal("24900.0")
    assert tick.high == Decimal("25200.0")
    assert tick.low == Decimal("24750.0")
    assert tick.bid_price is None and tick.ask_price is None


def test_parse_dhan_full_packet_includes_open_interest_and_best_prices():
    epoch = 1767604500
    depth = DEPTH_LEVEL.pack(120, 140, 3, 4, 25099.5, 25100.0) + bytes(80)
    packet = FULL_PACKET.pack(8, FULL_PACKET.size, 2, 12345, 25100.0, 25, epoch,
                              25050.0, 100000, 5000, 6000, 120000, 125000, 110000,
                              24900.0, 24800.0, 25200.0, 24750.0, depth)
    tick = parse_dhan_packet(packet, MAPPING)
    assert tick.open_interest == 120000
    assert tick.last_price == Decimal("25100.0")
    assert tick.bid_price == Decimal("25099.5")
    assert tick.ask_price == Decimal("25100.0")\n    assert tick.bid_quantity == 120\n    assert tick.ask_quantity == 140


def test_full_packet_with_empty_depth_does_not_invent_prices():
    epoch = 1767604500
    depth = DEPTH_LEVEL.pack(0, 0, 0, 0, 0.0, 0.0) + bytes(80)
    packet = FULL_PACKET.pack(8, FULL_PACKET.size, 2, 12345, 25100.0, 25, epoch,
                              25050.0, 100000, 5000, 6000, 120000, 125000, 110000,
                              24900.0, 24800.0, 25200.0, 24750.0, depth)
    tick = parse_dhan_packet(packet, MAPPING)
    assert tick.bid_price is None and tick.ask_price is None


@pytest.mark.parametrize("packet", [b"", b"\x02", b"\x04", b"\x08"])
def test_rejects_empty_or_truncated_packets(packet):
    with pytest.raises(ValueError):
        parse_dhan_packet(packet, MAPPING)


def test_rejects_unknown_packet_type_and_unmapped_instrument():
    with pytest.raises(ValueError, match="Unsupported"):
        parse_dhan_packet(b"\x09", MAPPING)
    epoch = 1767604500
    packet = TICKER_PACKET.pack(2, TICKER_PACKET.size, 2, 99999, 100.0, epoch)
    with pytest.raises(ValueError, match="verified canonical"):
        parse_dhan_packet(packet, MAPPING)
