"""Conversion between payload bytes and Python values.

Per-slot commands carry the slot number in the first payload byte. It is handled
by :mod:`know_your_blue_tool.commands`; the codecs here only see the remaining bytes.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from typing import Generic, TypeVar

from .enums import ChargingMode, SlotError, SlotState, ToolStatus
from .exceptions import NotSupportedError, ProtocolError

T = TypeVar("T")
E = TypeVar("E", bound=IntEnum)

_PROCORE_CELL_IDS = frozenset({145, 170, 171, 172, 173, 174, 175, 176, 177, *range(180, 186)})
_ENERACER_CAPACITY_AH = 6.3


@dataclass(frozen=True)
class Codec(Generic[T]):
    """Decoder and optional encoder of one value.

    Attributes:
        size: Number of payload bytes the decoder needs.
        decoder: Turns exactly ``size`` bytes (or more, up to ``max_size``) into a value.
        encoder: Turns a value into payload bytes, ``None`` for read-only values.
        max_size: Largest number of bytes passed to the decoder, defaults to ``size``.
    """

    size: int
    decoder: Callable[[bytes], T] | None = None
    encoder: Callable[[T], bytes] | None = None
    max_size: int | None = None

    def decode(self, payload: bytes) -> T:
        if self.decoder is None:
            raise NotSupportedError("value cannot be read")
        if len(payload) < self.size:
            raise ProtocolError(f"expected {self.size} bytes, got {len(payload)}")
        return self.decoder(payload[: self.max_size or self.size])

    def encode(self, value: T) -> bytes:
        if self.encoder is None:
            raise NotSupportedError("value cannot be written")
        return self.encoder(value)


@dataclass(frozen=True)
class LightSetting:
    """State of a work light or user interface light."""

    enabled: bool
    level: int


@dataclass(frozen=True)
class ProductionDate:
    year: int
    month: int


@dataclass(frozen=True)
class InsertedBattery:
    """Battery pack in a charger slot. Details are ``None`` for basic packs."""

    kind: str
    voltage: float
    capacity_ah: float | None
    cells_series: int | None
    cells_parallel: int | None
    cell_id: int | None


@dataclass(frozen=True)
class HealthStatus:
    """Availability of the battery state-of-health measurement."""

    available: bool
    ready: bool


def _check_range(value: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"expected an integer, got {type(value).__name__}")
    if not minimum <= value <= maximum:
        raise ValueError(f"value {value} is outside of {minimum}..{maximum}")
    return value


def _check_bool(value: bool) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"expected a bool, got {type(value).__name__}")
    return value


def _enum_or_int(enum: type[E], value: int) -> E | int:
    """Keep values unknown to this library instead of failing on them."""
    try:
        return enum(value)
    except ValueError:
        return value


def unsigned(size: int) -> Codec[int]:
    """Big-endian unsigned integer."""
    return Codec(size, lambda data: int.from_bytes(data, "big"))


def ranged(minimum: int, maximum: int, *, mask: int = 0xFF) -> Codec[int]:
    """Single byte limited to a range when written."""
    return Codec(
        1,
        lambda data: data[0] & mask,
        lambda value: bytes([_check_range(value, minimum, maximum)]),
    )


FLAG: Codec[bool] = Codec(
    1,
    lambda data: bool(data[0] & 1),
    lambda value: bytes([_check_bool(value)]),
)

# The device expects the value 100 to be OR-ed into the written byte.
SOFT_START: Codec[bool] = Codec(
    1,
    lambda data: bool(data[0] & 1),
    lambda value: bytes([100 | _check_bool(value)]),
)

# Triggers an action; there is no state to read.
TRIGGER: Codec[bool] = Codec(1, encoder=lambda value: bytes([_check_bool(value)]))

# Four digit PIN as a big-endian integer.
PIN: Codec[int] = Codec(2, encoder=lambda value: _check_range(value, 0, 9999).to_bytes(2, "big"))

PERCENTAGE: Codec[int] = Codec(1, lambda data: data[0] & 0x7F)


def _decode_text(data: bytes) -> str:
    return data.decode("ascii", errors="replace").strip("\x00 ")


# Product and electronics numbers: ten characters, the latter possibly padded.
NUMBER: Codec[str] = Codec(10, _decode_text, max_size=13)


def _decode_serial_number(data: bytes) -> str:
    number = int.from_bytes(data, "big")
    return f"{number:09d}" if number else ""


SERIAL_NUMBER: Codec[str] = Codec(5, _decode_serial_number)


def _decode_production_date(data: bytes) -> ProductionDate | None:
    year, month = int.from_bytes(data[:2], "big"), data[2]
    return ProductionDate(year, month) if year or month else None


PRODUCTION_DATE: Codec[ProductionDate | None] = Codec(3, _decode_production_date)

PROTOCOL_VERSION: Codec[str] = Codec(3, lambda data: ".".join(str(byte) for byte in data))

TOOL_STATUS: Codec[ToolStatus] = Codec(
    1, lambda data: ToolStatus(int.from_bytes(data, "little")), max_size=2
)

# The device counts in steps of 100 ms.
RUNTIME_SECONDS: Codec[float] = Codec(4, lambda data: int.from_bytes(data, "big") / 10)


def _encode_light(value: LightSetting) -> bytes:
    level = _check_range(value.level, 0, 100)
    return bytes([level | (0x80 if _check_bool(value.enabled) else 0)])


LIGHT: Codec[LightSetting] = Codec(
    1,
    lambda data: LightSetting(enabled=bool(data[0] & 0x80), level=data[0] & 0x7F),
    _encode_light,
)

SLOT_STATES: Codec[tuple[SlotState | int, ...]] = Codec(
    1,
    lambda data: tuple(_enum_or_int(SlotState, byte) for byte in data),
    max_size=16,
)

CHARGING_MODE: Codec[ChargingMode | int] = Codec(
    1,
    lambda data: _enum_or_int(ChargingMode, data[0]),
    lambda value: bytes([ChargingMode(value)]),
)

# The buzzer uses 1 for on and 2 for off.
BUZZER: Codec[bool] = Codec(
    1,
    lambda data: data[0] == 1,
    lambda value: bytes([1 if _check_bool(value) else 2]),
)

# 1 means no derating, 2 means derating is active.
DERATING: Codec[bool] = Codec(1, lambda data: data[0] == 2)

# The meaning of the first byte is unknown.
SLOT_ERROR: Codec[SlotError] = Codec(2, lambda data: SlotError(data[1] & 0x7F))


def decode_ntc_temperature(raw: int) -> float | None:
    """Convert the raw reading of the battery NTC sensor to degrees Celsius."""
    if not 0 < raw < 255:
        return None
    voltage = raw * 5.0 / 255.0
    ratio = voltage / (5.0 - voltage) * 2.7 / 1.031e-5
    return round(3995.0 / math.log(ratio) - 273.15, 1)


TEMPERATURE: Codec[float | None] = Codec(1, lambda data: decode_ntc_temperature(data[0]))


def _decode_inserted_battery(data: bytes) -> InsertedBattery | None:
    config, series_byte, parallel_byte, capacity_byte, cell_id = data
    if config == 0:
        return None
    if not any((series_byte, parallel_byte, capacity_byte)):
        voltage = 14.4 if config & 0x40 else 18.0
        return InsertedBattery("GBA", voltage, None, None, None, None)

    series = (series_byte >> 3) & 0x1F
    parallel = (parallel_byte & 0x0F) + 1
    capacity = capacity_byte / 20 * parallel
    if cell_id in _PROCORE_CELL_IDS:
        kind = "ProCORE"
    elif math.isclose(capacity, _ENERACER_CAPACITY_AH):
        kind = "EneRacer"
    else:
        kind = "GBA"
    return InsertedBattery(kind, round(series * 3.6, 1), capacity, series, parallel, cell_id)


INSERTED_BATTERY: Codec[InsertedBattery | None] = Codec(5, _decode_inserted_battery)

HEALTH_STATUS: Codec[HealthStatus] = Codec(
    1,
    lambda data: HealthStatus(available=data[0] & 0x07 == 0x07, ready=data[0] & 0x47 == 0x47),
)
