"""Table of the objects a device exposes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum
from types import MappingProxyType
from typing import Any, Generic, TypeVar

from . import codecs
from .codecs import Codec
from .exceptions import ProtocolError

T = TypeVar("T")


class Service(IntEnum):
    """First byte of a frame."""

    MCU = 0x12
    LED = 0x13
    LOGGING = 0x14
    CHARGER = 0x18


@dataclass(frozen=True)
class SlotValue(Generic[T]):
    """Value that belongs to one charger slot."""

    slot: int
    value: T


@dataclass(frozen=True)
class Command(Generic[T]):
    """Description of one object.

    Attributes:
        name: Identifier used by the library.
        service: Service the object belongs to.
        object_id: Two byte object identifier.
        codec: Value conversion.
        per_slot: Whether the payload starts with a charger slot number.
        readable: Whether the value can be requested.
        replies_to_write: Whether the device answers a write.
        dangerous: Whether writing needs an explicit confirmation.
    """

    name: str
    service: Service
    object_id: int
    codec: Codec[T]
    per_slot: bool = False
    readable: bool = True
    replies_to_write: bool = True
    dangerous: bool = False

    @property
    def writable(self) -> bool:
        return self.codec.encoder is not None

    def decode(self, payload: bytes) -> Any:
        """Decode a payload. Per-slot commands return a :class:`SlotValue`."""
        if not self.per_slot:
            return self.codec.decode(payload)
        if not payload:
            raise ProtocolError(f"{self.name}: missing slot number")
        return SlotValue(payload[0], self.codec.decode(payload[1:]))

    def encode(self, value: T, slot: int | None = None) -> bytes:
        """Encode a value into the payload of a write frame."""
        data = self.codec.encode(value)
        if not self.per_slot:
            if slot is not None:
                raise ValueError(f"{self.name} does not use slots")
            return data
        if slot is None or not 1 <= slot <= 0xFF:
            raise ValueError(f"{self.name} requires a slot number starting at 1")
        return bytes([slot]) + data


_MCU, _LED, _LOG, _CHG = Service.MCU, Service.LED, Service.LOGGING, Service.CHARGER

_ALL: tuple[Command[Any], ...] = (
    # Identification
    Command("bare_number", _MCU, 0x009A, codecs.NUMBER),
    Command("serial_number", _MCU, 0x00A4, codecs.SERIAL_NUMBER),
    Command("elo_number", _MCU, 0x00AB, codecs.NUMBER),
    Command("production_date", _MCU, 0x00D3, codecs.PRODUCTION_DATE),
    Command("used_protocol_version", _MCU, 0x0013, codecs.PROTOCOL_VERSION),
    Command("max_protocol_version", _MCU, 0x0007, codecs.PROTOCOL_VERSION),
    Command("identify", _MCU, 0x0100, codecs.TRIGGER, readable=False, replies_to_write=False),
    # Power tools
    Command("battery_level", _MCU, 0x0023, codecs.PERCENTAGE),
    Command("status", _MCU, 0x0028, codecs.TOOL_STATUS),
    Command("kickback_level", _MCU, 0x0089, codecs.ranged(1, 3)),
    Command("e_clutch", _MCU, 0x008A, codecs.FLAG),
    Command("soft_start", _MCU, 0x008B, codecs.SOFT_START),
    Command("ui_brightness", _MCU, 0x008D, codecs.LIGHT),
    Command("ui_afterglow", _MCU, 0x008E, codecs.ranged(5, 99, mask=0x7F)),
    Command("work_light_brightness", _MCU, 0x008F, codecs.LIGHT),
    Command("work_light_afterglow", _MCU, 0x0090, codecs.ranged(0, 99, mask=0x7F)),
    Command("led_afterglow", _LED, 0x0012, codecs.ranged(0, 99, mask=0x7F)),
    Command("motor_lock", _MCU, 0x007D, codecs.FLAG, dangerous=True),
    Command("locked", _MCU, 0x0078, Codec(1, codecs.FLAG.decoder)),
    Command(
        "unlock_pin",
        _MCU,
        0x007B,
        codecs.PIN,
        readable=False,
        replies_to_write=False,
        dangerous=True,
    ),
    Command(
        "factory_reset",
        _MCU,
        0x0067,
        codecs.TRIGGER,
        readable=False,
        replies_to_write=False,
        dangerous=True,
    ),
    # Usage statistics
    Command("motor_runtime", _LOG, 0x001A, codecs.RUNTIME_SECONDS),
    Command("kickback_activations", _LOG, 0x001E, codecs.unsigned(2)),
    Command("drop_control_activations", _LOG, 0x0020, codecs.unsigned(2)),
    Command("restart_protection_activations", _LOG, 0x0042, codecs.unsigned(2)),
    # Chargers
    Command("slot_states", _CHG, 0x0012, codecs.SLOT_STATES),
    Command("communication_slot", _CHG, 0x0023, codecs.unsigned(1)),
    Command("inserted_battery", _CHG, 0x0034, codecs.INSERTED_BATTERY, per_slot=True),
    Command("charging_mode", _CHG, 0x003A, codecs.CHARGING_MODE, per_slot=True),
    Command("default_charging_mode", _CHG, 0x003C, codecs.CHARGING_MODE, per_slot=True),
    Command("derating", _CHG, 0x003E, codecs.DERATING, per_slot=True),
    Command("charge_complete_tone", _CHG, 0x0040, codecs.BUZZER, per_slot=True),
    Command("slot_error", _CHG, 0x0045, codecs.SLOT_ERROR, per_slot=True),
    Command("state_of_charge", _CHG, 0x0067, codecs.unsigned(1), per_slot=True),
    Command("battery_temperature", _CHG, 0x0069, codecs.TEMPERATURE, per_slot=True),
    Command("health_status", _CHG, 0x0078, codecs.HEALTH_STATUS, per_slot=True),
)

COMMANDS: Mapping[str, Command[Any]] = MappingProxyType({command.name: command for command in _ALL})


def get_command(name: str) -> Command[Any]:
    """Look up a command by name."""
    try:
        return COMMANDS[name]
    except KeyError:
        raise ValueError(f"unknown command: {name!r}") from None
