"""Convenience access to chargers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .codecs import InsertedBattery
from .device import GcyDevice
from .enums import ChargingMode, SlotError, SlotState
from .exceptions import CommandTimeoutError


@dataclass(frozen=True)
class SlotSnapshot:
    """Everything known about one slot. ``None`` means "not reported"."""

    slot: int
    state: SlotState | int | None
    state_of_charge: int | None
    temperature: float | None
    battery: InsertedBattery | None
    charging_mode: ChargingMode | int | None
    default_charging_mode: ChargingMode | int | None
    charge_complete_tone: bool | None
    derating: bool | None
    errors: SlotError | None


class Charger:
    """One slot of a connected charger.

    Args:
        device: A connected device.
        slot: Slot number, starting at 1.
    """

    def __init__(self, device: GcyDevice, slot: int = 1) -> None:
        if slot < 1:
            raise ValueError("slot numbers start at 1")
        self.device = device
        self.slot = slot

    async def state(self) -> SlotState | int | None:
        states = await self._optional("slot_states")
        if states is None or len(states) < self.slot:
            return None
        state: SlotState | int = states[self.slot - 1]
        return state

    async def snapshot(self) -> SlotSnapshot:
        """Read all slot values one after another."""
        return SlotSnapshot(
            slot=self.slot,
            state=await self.state(),
            state_of_charge=await self._slot_value("state_of_charge"),
            temperature=await self._slot_value("battery_temperature"),
            battery=await self._slot_value("inserted_battery"),
            charging_mode=await self._slot_value("charging_mode"),
            default_charging_mode=await self._slot_value("default_charging_mode"),
            charge_complete_tone=await self._slot_value("charge_complete_tone"),
            derating=await self._slot_value("derating"),
            errors=await self._slot_value("slot_error"),
        )

    async def set_charging_mode(self, mode: ChargingMode) -> None:
        await self.device.write("charging_mode", mode, slot=self.slot)

    async def set_default_charging_mode(self, mode: ChargingMode) -> None:
        await self.device.write("default_charging_mode", mode, slot=self.slot)

    async def set_charge_complete_tone(self, enabled: bool) -> None:
        await self.device.write("charge_complete_tone", enabled, slot=self.slot)

    async def _optional(self, name: str) -> Any:
        try:
            return await self.device.read(name)
        except CommandTimeoutError:
            return None

    async def _slot_value(self, name: str) -> Any:
        result = await self._optional(name)
        if result is None or result.slot != self.slot:
            return None
        return result.value
