"""STP, the protocol of newer power tool modules. Pure functions, no Bluetooth.

A frame is a small header followed by a protobuf (version 2) message::

    | transport | control | payload length | service | payload |

``transport`` holds the size of the length field, ``control`` the message type
and the highest bit of the message id, ``service`` the remaining bits of the id
and the access method.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum

from .exceptions import ProtocolError, RequestRejectedError

CHARACTERISTIC_UUID = "02a6c0a1-0451-4000-b000-fb3210111989"

_TRANSPORT = 0x04
_MAX_MESSAGE_ID = 0x7F


class MessageType(IntEnum):
    EVENT = 0
    REQUEST = 1
    RESPONSE = 2
    ERROR = 3


class Access(IntEnum):
    READ = 0
    WRITE = 1
    EXECUTE = 2
    NOTIFY = 3


class MessageId(IntEnum):
    SOFT_START = 76
    PRODUCT = 89
    IDENTITY = 88
    ACCESS_TOKEN = 113
    PERMISSION = 120
    SPEED_LEVEL_RPM = 93
    SPEED_LEVEL_COUNT = 94
    VERSIONS = 97
    TOOL_STATUS = 82
    TOOL_INFO = 84
    PANEL_BRIGHTNESS = 105
    PANEL_AFTERGLOW = 106
    GREETING = 107
    DATA_LOG = 108
    SPEED_CONTROL = 118
    PRECISION_CONTROL = 119
    TOOL_COMMAND = 110
    WORK_LIGHT_BRIGHTNESS = 121
    WORK_LIGHT_AFTERGLOW = 122
    KICKBACK_CONTROL = 123


FieldValue = int | bytes


@dataclass(frozen=True)
class StpFrame:
    message_id: int
    access: Access
    message_type: MessageType
    payload: bytes = b""


def build_frame(
    message_id: int,
    access: Access,
    message_type: MessageType = MessageType.REQUEST,
    payload: bytes = b"",
) -> bytes:
    if not 0 <= message_id <= _MAX_MESSAGE_ID:
        raise ValueError(f"message id {message_id} is not supported")
    if len(payload) > 0xFF:
        raise ValueError("payload does not fit into a frame")
    control = message_type << 3 | message_id >> 6
    service = (message_id & 0x3F) << 2 | access
    if not payload:
        return bytes([_TRANSPORT, control, service])
    return bytes([_TRANSPORT | 1 << 5, control, len(payload), service]) + payload


def parse_frame(data: bytes) -> StpFrame:
    """Split a received frame.

    Raises:
        ProtocolError: The frame is truncated or uses an unknown header layout.
        RequestRejectedError: The frame carries a status byte, which reports a failure.
    """
    if len(data) < 3:
        raise ProtocolError(f"frame too short: {data.hex(' ')}")
    transport, control = data[0], data[1]
    length_size = transport >> 5 & 0x03
    # Further header fields exist but were never seen from a tool.
    if length_size > 1 or transport & 0x18 or control & 0xE2:
        raise ProtocolError(f"unsupported frame header: {data.hex(' ')}")
    position = 2 + length_size
    status = None
    if control & 0x04:
        status = data[position] if position < len(data) else 0
        position += 1
    if position >= len(data):
        raise ProtocolError(f"frame too short: {data.hex(' ')}")
    service = data[position]
    message_id = (control & 0x01) << 6 | service >> 2
    if status is not None:
        raise RequestRejectedError(message_id, status, service & 0x03)
    payload = data[position + 1 :]
    if len(payload) != (data[2] if length_size else 0):
        raise ProtocolError(f"payload length does not match: {data.hex(' ')}")
    return StpFrame(message_id, Access(service & 0x03), MessageType(control >> 3 & 0x03), payload)


def _encode_varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("negative numbers are not supported")
    result = bytearray()
    while value > 0x7F:
        result.append(value & 0x7F | 0x80)
        value >>= 7
    result.append(value)
    return bytes(result)


def _decode_varint(data: bytes, position: int) -> tuple[int, int]:
    value = shift = 0
    while position < len(data):
        byte = data[position]
        position += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, position
        shift += 7
    raise ProtocolError("truncated number in message")


def encode_message(fields: Mapping[int, int]) -> bytes:
    """Encode integer fields of a protobuf message."""
    return b"".join(
        _encode_varint(number << 3) + _encode_varint(value) for number, value in fields.items()
    )


def encode_numbers(field: int, numbers: Sequence[int]) -> bytes:
    """Encode a packed repeated number field."""
    packed = b"".join(_encode_varint(number) for number in numbers)
    return _encode_varint(field << 3 | 2) + _encode_varint(len(packed)) + packed


def decode_message(payload: bytes) -> dict[int, list[FieldValue]]:
    """Decode a protobuf message into its fields, each possibly repeated."""
    fields: dict[int, list[FieldValue]] = {}
    position = 0
    while position < len(payload):
        key, position = _decode_varint(payload, position)
        number, wire_type = key >> 3, key & 0x07
        value: FieldValue
        if wire_type == 0:
            value, position = _decode_varint(payload, position)
        elif wire_type == 2:
            length, position = _decode_varint(payload, position)
            if position + length > len(payload):
                raise ProtocolError("truncated field in message")
            value = payload[position : position + length]
            position += length
        else:
            raise ProtocolError(f"unsupported wire type {wire_type}")
        fields.setdefault(number, []).append(value)
    return fields


def unpack_numbers(values: list[FieldValue]) -> list[int]:
    """Flatten a repeated number field, packed or not."""
    numbers: list[int] = []
    for value in values:
        if isinstance(value, int):
            numbers.append(value)
            continue
        position = 0
        while position < len(value):
            number, position = _decode_varint(value, position)
            numbers.append(number)
    return numbers
