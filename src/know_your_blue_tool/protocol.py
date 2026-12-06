"""Building and parsing of GCY generic frames.

A frame is ``service | header | object id (2 bytes) | payload``. The upper three
bits of the header select the message type, the lower five bits hold the number
of bytes following the header.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from .exceptions import ProtocolError

SERVICE_UUID = "0000fde8-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC_UUID = "02a6c0b1-0451-4000-b000-fb3210111989"

HEADER_SIZE = 4
_LENGTH_MASK = 0x1F


class MessageType(IntEnum):
    """Message type of an outgoing frame."""

    READ = 1
    WRITE = 2
    WRITE_WITH_REPLY = 3


@dataclass(frozen=True)
class Frame:
    """A frame received from a device."""

    service: int
    message_type: int
    object_id: int
    payload: bytes


def _build(service: int, message_type: MessageType, object_id: int, payload: bytes) -> bytes:
    length = len(payload) + 2
    if length > _LENGTH_MASK:
        raise ProtocolError(f"payload of {len(payload)} bytes does not fit into a frame")
    header = (message_type << 5) | length
    return bytes([service, header]) + object_id.to_bytes(2, "big") + payload


def build_read_frame(service: int, object_id: int) -> bytes:
    """Build a request for the current value of an object."""
    return _build(service, MessageType.READ, object_id, b"")


def build_write_frame(
    service: int, object_id: int, payload: bytes, *, expect_reply: bool = True
) -> bytes:
    """Build a request that changes the value of an object."""
    message_type = MessageType.WRITE_WITH_REPLY if expect_reply else MessageType.WRITE
    return _build(service, message_type, object_id, payload)


def parse_frame(data: bytes) -> Frame:
    """Split a received notification into its parts."""
    if len(data) < HEADER_SIZE:
        raise ProtocolError(f"frame too short: {data.hex(' ')}")
    return Frame(
        service=data[0],
        message_type=data[1] >> 5,
        object_id=int.from_bytes(data[2:HEADER_SIZE], "big"),
        payload=bytes(data[HEADER_SIZE:]),
    )
