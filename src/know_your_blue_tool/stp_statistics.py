"""Usage counters of STP tools. Pure functions, no Bluetooth.

The meaning of the addresses was worked out by reverse engineering;
docs/DEVELOPMENT.md says which interpretations were confirmed on a tool.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

_LOG_MOTOR_RUNTIME = 80
SWITCH_CYCLES = 87
# Time the electronics were on, in steps of 100 ms like the motor runtime.
_LOG_POWERED_TIME = 81
_LOG_POWER_RANGES = range(125, 133)
_LOG_CUT_OFF = range(133, 136)
_LOG_DERATING = range(137, 139)
_LOG_KICKBACK_AND_DROP = 139
_LOG_RESTART_PROTECTION = 140
# Motor speeds of the first six levels, in revolutions per minute.
_LOG_MOTOR_SPEEDS = range(148, 154)
# How often the motor ran for a short up to a long time, the limits are unknown.
_LOG_RUN_LENGTHS = range(107, 113)
# Very short runs seem not to be counted there.
_RUN_LENGTH_SHARE = 0.9
# Motor runtime without and with eco mode.
_LOG_ECO = range(158, 160)
# Motor runtime in the modes auto, favourite and soft of a rotary hammer.
_LOG_MODES = range(160, 163)
# The parts and the total are read one after another, 100 ms steps apart.
_MODE_SUM_TOLERANCE = 10

# Everything build_statistics() uses. The first two are the basic counters.
ADDRESSES = (
    _LOG_MOTOR_RUNTIME,
    SWITCH_CYCLES,
    *_LOG_POWER_RANGES,
    *_LOG_CUT_OFF,
    *_LOG_DERATING,
    _LOG_KICKBACK_AND_DROP,
    _LOG_RESTART_PROTECTION,
    *_LOG_MOTOR_SPEEDS,
    _LOG_POWERED_TIME,
    *_LOG_MODES,
    *_LOG_ECO,
    *_LOG_RUN_LENGTHS,
)


@dataclass(frozen=True)
class ToolStatistics:
    """Usage counters. ``None`` marks what the tool does not provide.

    Attributes:
        motor_runtime: Seconds.
        power_ranges: Seconds spent in each of eight input power ranges, lowest first.
        motor_speeds: Motor revolutions per minute for the first six speed levels;
            divided by the speeds of the tool they give the gear ratio.
        powered_time: Seconds the electronics were on, motor running or not.
        mode_times: Seconds of motor runtime in the modes auto, favourite and soft
            of a rotary hammer.
        eco_times: Seconds of motor runtime without and with eco mode.
        run_lengths: Number of runs in six classes of duration, shortest first.
        cut_offs_heat: Shutdowns attributed to a hot battery or electronics.
        cut_offs_motor: Shutdowns attributed to a hot motor.
        cut_offs_other: Shutdowns of unknown cause.
        power_reductions_heat: Power reduced for a hot battery or electronics.
        power_reductions_motor: Power reduced because of an overload.

    The attribution of the protection counters is inferred and not confirmed.
    """

    motor_runtime: float | None
    switch_cycles: int | None
    power_ranges: tuple[float, ...] | None
    kickback_activations: int | None
    drop_activations: int | None
    restart_protection_activations: int | None
    motor_speeds: tuple[int, ...] | None
    powered_time: float | None
    mode_times: tuple[float, ...] | None
    eco_times: tuple[float, ...] | None
    run_lengths: tuple[int, ...] | None
    cut_offs_heat: int | None
    cut_offs_motor: int | None
    cut_offs_other: int | None
    power_reductions_heat: int | None
    power_reductions_motor: int | None


def _mode_times(counters: Mapping[int, int]) -> tuple[float, ...] | None:
    """Seconds in the modes auto, favourite and soft, if the tool has these modes.

    Other tools might use the addresses differently, so the parts must add up to
    the motor runtime and more than the first one must have been used.
    """
    if _LOG_MOTOR_RUNTIME not in counters or not all(a in counters for a in _LOG_MODES):
        return None
    parts = [counters[address] for address in _LOG_MODES]
    if abs(sum(parts) - counters[_LOG_MOTOR_RUNTIME]) > _MODE_SUM_TOLERANCE or not any(parts[1:]):
        return None
    return tuple(part / 10 for part in parts)


def _powered_time(counters: Mapping[int, int]) -> float | None:
    powered = counters.get(_LOG_POWERED_TIME)
    # It cannot be below the motor runtime; otherwise the address means something else.
    if powered is None or powered < counters.get(_LOG_MOTOR_RUNTIME, powered + 1):
        return None
    return powered / 10


def _eco_times(counters: Mapping[int, int]) -> tuple[float, ...] | None:
    """Seconds without and with eco mode, if the tool has used it.

    The two parts must add up to the motor runtime.
    """
    if _LOG_MOTOR_RUNTIME not in counters or not all(a in counters for a in _LOG_ECO):
        return None
    parts = [counters[address] for address in _LOG_ECO]
    if abs(sum(parts) - counters[_LOG_MOTOR_RUNTIME]) > _MODE_SUM_TOLERANCE or not parts[1]:
        return None
    return tuple(part / 10 for part in parts)


def _run_lengths(counters: Mapping[int, int]) -> tuple[int, ...] | None:
    """Runs by length, shortest first, if they fit the number of times switched on."""
    total = counters.get(SWITCH_CYCLES)
    if total is None or not all(address in counters for address in _LOG_RUN_LENGTHS):
        return None
    runs = tuple(counters[address] for address in _LOG_RUN_LENGTHS)
    return runs if total and _RUN_LENGTH_SHARE * total <= sum(runs) <= total else None


def build_statistics(counters: Mapping[int, int]) -> ToolStatistics:
    """Interpret raw counters, given as address to value."""

    def one(address: int, convert: Callable[[int], Any] = int) -> Any:
        return convert(counters[address]) if address in counters else None

    def group(addresses: range, convert: Callable[[int], Any]) -> Any:
        if not all(address in counters for address in addresses):
            return None
        return tuple(convert(counters[address]) for address in addresses)

    def seconds(value: int) -> float:
        return value / 10  # counted in steps of 100 ms

    def both_halves(value: int) -> int:
        return (value & 0xFFFF) + (value >> 16)

    return ToolStatistics(
        motor_runtime=one(_LOG_MOTOR_RUNTIME, seconds),
        switch_cycles=one(SWITCH_CYCLES),
        power_ranges=group(_LOG_POWER_RANGES, seconds),
        kickback_activations=one(_LOG_KICKBACK_AND_DROP, lambda value: value & 0xFFFF),
        drop_activations=one(_LOG_KICKBACK_AND_DROP, lambda value: value >> 16),
        restart_protection_activations=one(_LOG_RESTART_PROTECTION, lambda value: value & 0xFFFF),
        motor_speeds=group(_LOG_MOTOR_SPEEDS, int),
        powered_time=_powered_time(counters),
        mode_times=_mode_times(counters),
        eco_times=_eco_times(counters),
        run_lengths=_run_lengths(counters),
        cut_offs_heat=one(_LOG_CUT_OFF[0], both_halves),
        cut_offs_motor=one(_LOG_CUT_OFF[1], both_halves),
        cut_offs_other=one(_LOG_CUT_OFF[2], both_halves),
        power_reductions_heat=one(_LOG_DERATING[0], both_halves),
        power_reductions_motor=one(_LOG_DERATING[1], both_halves),
    )
