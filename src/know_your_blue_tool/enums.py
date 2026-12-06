"""Values used by the protocol."""

from __future__ import annotations

from enum import IntEnum, IntFlag


class SlotState(IntEnum):
    """State of a charger slot."""

    NOT_USED = 0
    STAND_BY = 1
    COOL_DOWN = 2
    WARM_UP = 3
    CHARGING = 4
    CHARGING_MODE_COMPLETE = 5
    FULL = 6
    ERROR = 7


class ChargingMode(IntEnum):
    """Charging program of a charger slot."""

    STANDARD = 1
    POWER_BOOST = 2
    LONG_LIFE = 3
    STORAGE = 4
    FLIGHT = 5
    SLOWER_POWER_BOOST = 6


class SlotError(IntFlag):
    """Error bits reported for a charger slot."""

    BATTERY_DEFECT = 0x01
    CHARGER_DEFECT = 0x02
    CHARGER_OVERHEATED = 0x04
    BATTERY_TOO_COLD = 0x08
    BATTERY_OVERHEATED = 0x10
    BATTERY_DEEP_DISCHARGED = 0x20
    BATTERY_CHARGE_TOO_HIGH = 0x40


class ToolStatus(IntFlag):
    """Status bits of a power tool. The second payload byte occupies bits 8-15."""

    STANDBY = 0x0001
    RUNNING = 0x0002
    FAILURE = 0x0004
    MOTOR_OVERHEATED_ALERT = 0x0008
    BATTERY_OVERHEATED_WARNING = 0x0010
    ELECTRONICS_OVERHEATED_WARNING = 0x0020
    KICKBACK_CONTROL_ACTIVATED = 0x0040
    BATTERY_LOW_WARNING = 0x0080
    MOTOR_OVERHEATED_WARNING = 0x0100
    BATTERY_OVERHEATED_ALERT = 0x0200
    ELECTRONICS_OVERHEATED_ALERT = 0x0400
    DROP_CONTROL_ACTIVATED = 0x0800
    RESTART_PROTECTION_ACTIVATED = 0x1000
    BATTERY_LOW_ALERT = 0x2000
