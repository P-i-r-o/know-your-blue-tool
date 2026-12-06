"""Connection to a tool that speaks STP."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice

from .advertisement import decode_stp_number
from .codecs import LightSetting
from .connection import GattConnection
from .exceptions import (
    AmbiguousReplyError,
    CommandTimeoutError,
    ConfirmationRequiredError,
    NotAuthorizedError,
    NotSupportedError,
    ProtocolError,
    RequestRejectedError,
    WriteVerificationError,
)
from .stp import (
    CHARACTERISTIC_UUID,
    Access,
    FieldValue,
    MessageId,
    MessageType,
    StpFrame,
    build_frame,
    decode_message,
    encode_message,
    encode_numbers,
    parse_frame,
    unpack_numbers,
)
from .stp_statistics import ADDRESSES, SWITCH_CYCLES, ToolStatistics, build_statistics

_LOGGER = logging.getLogger(__name__)

_CLIENT_TYPE_APP = 2
_COMMAND_FACTORY_RESET = 1
_TOKEN_VALIDATE, _TOKEN_ADD = 1, 2
_TOKEN_GRANTED, _TOKEN_DENIED = 1, 2
_ACCESS_LEVEL_AUTHORIZED = 1
# The tool waits ten seconds for one of its buttons to be pressed.
_BUTTON_TIMEOUT = 13.0
# As the official application; 1 and more than 6 were tried and do not work.
_MIN_SPEED_LEVELS, _MAX_SPEED_LEVELS = 2, 6
# A GKT saw answers these twice with different values, so wait for a second reply.
_POSSIBLY_AMBIGUOUS = frozenset({MessageId.WORK_LIGHT_BRIGHTNESS, MessageId.WORK_LIGHT_AFTERGLOW})
_SECOND_REPLY_WINDOW = 0.4

# The tool announces its status about once a second.
_EVENT_TIMEOUT = 3.0

_OK = 4
_POWERTRAIN_EVENTS = {
    _OK: "ok",
    5: "warning",
    6: "error",
    7: "fatal",
    9: "electronics_temperature_warning",
    10: "electronics_temperature_error",
    11: "electronics_temperature_fatal",
    13: "motor_temperature_warning",
    14: "motor_temperature_error",
    15: "motor_temperature_fatal",
    17: "eco_mode_warning",
    18: "eco_mode_error",
    21: "spindle_warning",
    22: "spindle_error",
    25: "spindle_cleaning_due",
    29: "spindle_replacement_due",
    33: "motor_runtime_pre_warning",
    37: "motor_runtime_warning",
    42: "undervoltage_error",
    46: "cycle_duration_error",
    49: "service_reminder_first",
    53: "service_reminder_second",
}
_BATTERY_EVENTS = {
    _OK: "ok",
    5: "warning",
    6: "error",
    7: "fatal",
    9: "temperature_warning",
    10: "temperature_error",
    11: "temperature_fatal",
    13: "charge_warning",
    14: "charge_error",
}
_MCU_EVENTS = {
    _OK: "ok",
    5: "warning",
    6: "error",
    7: "fatal",
    10: "kickback_error",
    14: "restart_protection_error",
    18: "drop_detection_error",
    22: "free_fall_error",
    27: "acceleration_sensor_fatal",
    29: "airflow_warning",
}


@dataclass(frozen=True)
class PanelBrightness:
    """Brightness of the user interface of a tool.

    ``level`` is a percentage and only applies when ``automatic`` is off.
    """

    automatic: bool
    level: int | None = None


@dataclass(frozen=True)
class Versions:
    software: str
    hardware: str
    bootloader: str


@dataclass(frozen=True)
class ToolEvents:
    """What the tool currently reports; ``("ok",)`` means no problem."""

    powertrain: tuple[str, ...]
    battery: tuple[str, ...]
    mcu: tuple[str, ...]


@dataclass(frozen=True)
class PrecisionSetting:
    """Drilling or chiselling in the favourite mode of a rotary hammer.

    Attributes:
        performance: Maximum speed in percent.
        ramp_up_ms: Time to reach it, in milliseconds.
    """

    performance: int
    ramp_up_ms: int


@dataclass(frozen=True)
class KickBackSetting:
    """KickBack Control in the favourite mode.

    Attributes:
        enabled: The tool switches it on again after sleeping or a battery change.
        early: React earlier than normal.
    """

    enabled: bool
    early: bool = False


def _number(fields: dict[int, list[FieldValue]], field: int) -> int:
    values = fields.get(field)
    if not values or not isinstance(values[-1], int):
        raise ProtocolError(f"field {field} is missing")
    return values[-1]


def _version(
    fields: dict[int, list[FieldValue]], field: int, item: str = "{}", separator: str = "."
) -> str:
    values = fields.get(field)
    if not values or not isinstance(values[-1], bytes):
        raise ProtocolError(f"field {field} is missing")
    return separator.join(item.format(byte) for byte in values[-1])


def _events(
    fields: dict[int, list[FieldValue]], field: int, names: dict[int, str]
) -> tuple[str, ...]:
    return tuple(
        names.get(code, f"unknown_{code}") for code in unpack_numbers(fields.get(field, []))
    )


def _decode_product_number(fields: dict[int, list[FieldValue]]) -> str:
    # Six bytes of product number followed by the serial number of the unit.
    data = fields.get(6, [None])[-1]
    number = decode_stp_number(data[:6]) if isinstance(data, bytes) and len(data) >= 6 else None
    if number is None:
        raise ProtocolError("no product number in the reply")
    return number


def _decode_brightness(fields: dict[int, list[FieldValue]]) -> PanelBrightness:
    if _number(fields, 6) == 0:
        return PanelBrightness(automatic=True)
    return PanelBrightness(automatic=False, level=_number(fields, 7))


def _encode_brightness(value: PanelBrightness) -> bytes:
    if value.automatic:
        return encode_message({6: 0})
    if value.level is None or not 0 <= value.level <= 100:
        raise ValueError("level must be within 0..100")
    return encode_message({6: 1, 7: value.level})


def _encode_range(minimum: int, maximum: int) -> Callable[[Any], bytes]:
    def encode(value: Any) -> bytes:
        if not isinstance(value, int) or not minimum <= value <= maximum:
            raise ValueError(f"value must be within {minimum}..{maximum}")
        return encode_message({6: value})

    return encode


def _decode_work_light(fields: dict[int, list[FieldValue]]) -> LightSetting:
    level = _number(fields, 7) if 7 in fields else 0
    return LightSetting(enabled=bool(_number(fields, 6)), level=level)


def _encode_work_light(value: LightSetting) -> bytes:
    if not value.enabled:
        return encode_message({6: 0})
    if not 0 <= value.level <= 100:
        raise ValueError("level must be within 0..100")
    return encode_message({6: 1, 7: value.level})


def _encode_flag(value: bool) -> bytes:
    if not isinstance(value, bool):
        raise ValueError("expected a boolean")
    return encode_message({6: int(value)})


def _decode_precision(fields: dict[int, list[FieldValue]]) -> PrecisionSetting:
    return PrecisionSetting(_number(fields, 6), 10 * _number(fields, 7))


def _encode_precision(value: PrecisionSetting) -> bytes:
    return encode_message({6: value.performance, 7: value.ramp_up_ms // 10})


def _decode_kickback(fields: dict[int, list[FieldValue]]) -> KickBackSetting:
    return KickBackSetting(bool(_number(fields, 6)), bool(_number(fields, 7)))


def _encode_kickback(value: KickBackSetting) -> bytes:
    if not isinstance(value.enabled, bool) or not isinstance(value.early, bool):
        raise ValueError("expected booleans")
    if value.early and not value.enabled:
        raise ValueError("a disabled KickBack Control cannot react earlier")
    return encode_message({6: int(value.enabled), 7: int(value.early)})


def _encode_speed_rpm(value: tuple[int, ...]) -> bytes:
    return encode_numbers(6, [rpm // 10 for rpm in value])


@dataclass(frozen=True)
class _Value:
    message_id: MessageId
    decode: Callable[[dict[int, list[FieldValue]]], Any]
    encode: Callable[[Any], bytes] | None = None
    # Changes how the tool behaves, so the caller has to confirm.
    dangerous: bool = False
    # Fields 1 to 3 naming the part of a message that is meant; replies repeat them.
    selector: tuple[int, int, int] | None = None
    # The tool may wait for one of its buttons before it accepts a new value.
    needs_button: bool = False

    @property
    def selector_payload(self) -> bytes:
        if self.selector is None:
            return b""
        return encode_message(dict(enumerate(self.selector, start=1)))


def _favorite(
    message_id: MessageId,
    selector: tuple[int, int, int],
    decode: Callable[[dict[int, list[FieldValue]]], Any],
    encode: Callable[[Any], bytes],
) -> _Value:
    return _Value(message_id, decode, encode, True, selector, True)


_VALUES = {
    # Pass it to find_model() for the name of the product.
    "product_number": _Value(MessageId.PRODUCT, _decode_product_number),
    "versions": _Value(
        MessageId.VERSIONS,
        lambda fields: Versions(_version(fields, 6), _version(fields, 7), _version(fields, 8)),
    ),
    "battery_level": _Value(MessageId.TOOL_INFO, lambda fields: _number(fields, 6)),
    "speed_level_count": _Value(
        MessageId.SPEED_LEVEL_COUNT,
        lambda fields: _number(fields, 6),
        _encode_range(_MIN_SPEED_LEVELS, _MAX_SPEED_LEVELS),
        dangerous=True,
    ),
    # Transferred in tens of revolutions per minute.
    "speed_rpm": _Value(
        MessageId.SPEED_LEVEL_RPM,
        lambda fields: tuple(10 * rpm for rpm in unpack_numbers(fields.get(6, []))),
        _encode_speed_rpm,
        dangerous=True,
        needs_button=True,
    ),
    "ui_brightness": _Value(MessageId.PANEL_BRIGHTNESS, _decode_brightness, _encode_brightness),
    "ui_afterglow": _Value(
        MessageId.PANEL_AFTERGLOW, lambda fields: _number(fields, 6), _encode_range(5, 99)
    ),
    "work_light_brightness": _Value(
        MessageId.WORK_LIGHT_BRIGHTNESS, _decode_work_light, _encode_work_light
    ),
    "work_light_afterglow": _Value(
        MessageId.WORK_LIGHT_AFTERGLOW, lambda fields: _number(fields, 6), _encode_range(0, 99)
    ),
    "soft_start": _Value(
        MessageId.SOFT_START, lambda fields: bool(_number(fields, 6)), _encode_flag
    ),
    "identity": _Value(MessageId.IDENTITY, lambda fields: _version(fields, 6, "{:02x}", "")),
    # Favourite mode (4): application 1 drilling or 2 chiselling, spindle motion.
    "favorite_forward": _favorite(
        MessageId.PRECISION_CONTROL, (4, 1, 2), _decode_precision, _encode_precision
    ),
    "favorite_reverse": _favorite(
        MessageId.PRECISION_CONTROL, (4, 1, 1), _decode_precision, _encode_precision
    ),
    "favorite_chiseling": _favorite(
        MessageId.PRECISION_CONTROL, (4, 2, 3), _decode_precision, _encode_precision
    ),
    "favorite_kickback": _favorite(
        MessageId.KICKBACK_CONTROL, (4, 1, 127), _decode_kickback, _encode_kickback
    ),
    "favorite_idle_soft_start": _favorite(
        MessageId.SPEED_CONTROL, (4, 2, 3), lambda fields: bool(_number(fields, 6)), _encode_flag
    ),
}

# What the official application offers for the GBH 18V-34 CF: performance, ramp-up.
FAVORITE_CHOICES = {
    "favorite_forward": ((70, 85, 100), (100, 500, 1500, 3000)),
    "favorite_reverse": ((70, 85, 100), (100, 500, 1500, 3000)),
    "favorite_chiseling": ((80, 100), ()),
}

STP_VALUES = (*_VALUES, "status", "statistics")


class StpDevice(GattConnection[StpFrame]):
    """Asynchronous access to a tool that speaks STP.

    Example:
        async with StpDevice(address) as tool:
            print(await tool.read("ui_brightness"))

    Takes the arguments of :class:`~know_your_blue_tool.device.GcyDevice`, and
    ``greeting_timeout``: seconds to wait for the tool to ask who connected.
    """

    _characteristic = CHARACTERISTIC_UUID

    def __init__(
        self,
        address: str | BLEDevice,
        *,
        timeout: float = 1.0,
        retries: int = 2,
        connect_timeout: float = 15.0,
        greeting_timeout: float = 3.0,
        client_factory: Callable[..., Any] = BleakClient,
        on_frame: Callable[[StpFrame], None] | None = None,
    ) -> None:
        super().__init__(
            address,
            timeout=timeout,
            retries=retries,
            connect_timeout=connect_timeout,
            client_factory=client_factory,
        )
        self._greeting_timeout = greeting_timeout
        self._greeted = asyncio.Event()
        self._on_frame = on_frame
        self._collected: set[bytes] = set()
        self.second_reply_window = _SECOND_REPLY_WINDOW
        self.button_timeout = _BUTTON_TIMEOUT

    async def _after_connect(self) -> None:
        # The tool asks who connected and drops the link unless it gets an answer.
        try:
            await asyncio.wait_for(self._greeted.wait(), self._greeting_timeout)
        except asyncio.TimeoutError:
            _LOGGER.debug("no greeting, introducing ourselves anyway")
        await self._send(
            build_frame(
                MessageId.GREETING,
                Access.READ,
                MessageType.RESPONSE,
                encode_message({6: _CLIENT_TYPE_APP}),
            )
        )

    async def read(self, name: str) -> Any:
        """Read one of :data:`STP_VALUES`.

        Raises:
            CommandTimeoutError: The tool did not answer, often because it does
                not have this value.
        """
        if name == "status":
            return await self._read_status()
        if name == "statistics":
            return await self._read_statistics()
        value = self._value(name)
        if value.selector is not None:
            return value.decode(await self._read_selected(name, value))
        if value.message_id not in _POSSIBLY_AMBIGUOUS:
            return value.decode(await self.read_message(value.message_id))
        self._collected.clear()
        fields = await self.read_message(value.message_id)
        await asyncio.sleep(self.second_reply_window)
        answers = {value.decode(decode_message(payload)) for payload in self._collected}
        if len(answers) > 1:
            raise AmbiguousReplyError(f"{name}: the tool gave different answers: {answers}")
        return value.decode(fields)

    async def read_message(
        self, message_id: int, payload: bytes = b""
    ) -> dict[int, list[FieldValue]]:
        """Read any message and return its fields, for values without a name."""
        request = build_frame(message_id, Access.READ, payload=payload)
        reply = await self._repeated(request, (message_id, Access.READ), f"message {message_id}")
        return decode_message(reply.payload)

    async def _read_selected(self, name: str, value: _Value) -> dict[int, list[FieldValue]]:
        for _ in range(self._attempts):
            fields = await self.read_message(value.message_id, value.selector_payload)
            # A late reply about another part of the same message must not be used.
            if value.selector == tuple(fields.get(number, [None])[-1] for number in (1, 2, 3)):
                return fields
        raise ProtocolError(f"{name}: the tool answered about something else")

    async def read_counters(self, addresses: Iterable[int] = range(60, 181)) -> dict[int, int]:
        """Read raw usage counters, including those nobody has named yet.

        Addresses the tool does not answer are left out.
        """
        counters: dict[int, int] = {}
        for address in addresses:
            request = build_frame(
                MessageId.DATA_LOG, Access.READ, payload=encode_numbers(6, [address])
            )
            key = (MessageId.DATA_LOG, Access.READ, address)
            try:
                reply = await self._repeated(request, key, f"counter {address}")
            except (CommandTimeoutError, RequestRejectedError):
                continue
            values = unpack_numbers(decode_message(reply.payload).get(7, []))
            if values:
                counters[address] = values[0]
        return counters

    async def is_authorized(self) -> bool:
        """Whether this connection may change protected settings."""
        fields = await self.read_message(MessageId.PERMISSION)
        return _number(fields, 6) == _ACCESS_LEVEL_AUTHORIZED

    async def authorize(self, token: int | None = None, *, confirm: bool = False) -> int:
        """Obtain access to protected settings such as the speeds.

        Without ``token`` a new one is registered on the tool: press one of the
        buttons of the tool within ten seconds. Keep the returned token and pass
        it on later connections, which needs no button. A factory reset, also
        possible on the tool itself, removes the registration.

        Args:
            token: Token returned by an earlier call.
            confirm: Must be ``True`` to register a new token.

        Raises:
            ConfirmationRequiredError: Registering lacks ``confirm``.
            NotAuthorizedError: No access was granted.
        """
        if token is None:
            if not confirm:
                raise ConfirmationRequiredError("registering changes the tool, pass confirm=True")
            command, token = _TOKEN_ADD, 1 + secrets.randbelow(0x7FFFFFFF)
        else:
            command = _TOKEN_VALIDATE
        request = build_frame(
            MessageId.ACCESS_TOKEN,
            Access.EXECUTE,
            payload=encode_message({1: command, 6: token}),
        )
        async with self._lock:
            try:
                reply = await self._request(
                    request, (MessageId.ACCESS_TOKEN,), "authorization", self.button_timeout
                )
            except (CommandTimeoutError, RequestRejectedError) as error:
                raise NotAuthorizedError(f"the tool did not grant access: {error}") from None
        fields = decode_message(reply.payload)
        if fields.get(2, [None])[-1] != _TOKEN_GRANTED:
            raise NotAuthorizedError("the tool refused the token")
        return _number(fields, 6) if 6 in fields else token

    async def write(
        self,
        name: str,
        value: Any,
        *,
        confirm: bool = False,
        limits: tuple[int, int] | None = None,
    ) -> None:
        """Change a setting and read it back, repeating a write without effect.

        Speed settings need :meth:`authorize` first. New speeds and favourite mode
        settings are sent once; the tool may want them confirmed with one of its
        buttons within ten seconds. For the favourite mode only the values in
        :data:`FAVORITE_CHOICES`, or the current ones, are accepted.
        Changing the number of speed levels also changes the speeds.

        Args:
            name: One of :data:`STP_VALUES`.
            value: New value, validated before anything is sent.
            confirm: Must be ``True`` for speed and favourite mode settings.
            limits: Lowest and highest allowed speed for ``speed_rpm``. Defaults
                to the range of the speeds the tool uses now.

        Raises:
            AmbiguousReplyError: The value cannot be read reliably; nothing is sent.
            ConfirmationRequiredError: A speed or favourite setting lacks ``confirm``.
            RequestRejectedError: The tool refused the change.
            WriteVerificationError: The tool reports a different value.
        """
        setting = self._value(name)
        if setting.encode is None:
            raise NotSupportedError(f"{name} cannot be written")
        if setting.dangerous and not confirm:
            raise ConfirmationRequiredError(f"{name} changes the tool, pass confirm=True")
        if name == "speed_rpm":
            value = tuple(value)
            await self._check_speeds(value, limits)
        elif name in FAVORITE_CHOICES:
            await self._check_precision(name, value)
        payload = setting.selector_payload + setting.encode(value)
        request = build_frame(setting.message_id, Access.WRITE, payload=payload)
        key = (setting.message_id, Access.WRITE)
        if setting.message_id in _POSSIBLY_AMBIGUOUS:
            await self.read(name)  # do not write what could not be verified
        # Sending again would restart the wait for a button.
        attempts = 1 if setting.needs_button else self._attempts
        reply_timeout = self.button_timeout if setting.needs_button else None
        for attempt in range(1, attempts + 1):
            refusal = None
            async with self._lock:
                # The read back below tells whether the write took effect.
                try:
                    with contextlib.suppress(CommandTimeoutError):
                        await self._request(request, key, name, reply_timeout)
                except RequestRejectedError as error:
                    refusal = error
            actual = await self.read(name)
            # A light that is off may report any level.
            if actual == value or (
                isinstance(value, LightSetting) and not value.enabled and not actual.enabled
            ):
                return
            if refusal:
                raise refusal
            if attempt == attempts:
                raise WriteVerificationError(name, value, actual)

    async def factory_reset(self, *, confirm: bool = False) -> None:
        """Restore factory settings. Sent once, the result cannot be verified.

        Raises:
            RequestRejectedError: The tool refused.
        """
        if not confirm:
            raise ConfirmationRequiredError("a factory reset is dangerous, pass confirm=True")
        request = build_frame(
            MessageId.TOOL_COMMAND,
            Access.EXECUTE,
            payload=encode_message({1: _COMMAND_FACTORY_RESET}),
        )
        async with self._lock:
            # No answer is fine; only a refusal matters.
            with contextlib.suppress(CommandTimeoutError):
                await self._request(request, (MessageId.TOOL_COMMAND, Access.EXECUTE), "reset")

    async def _check_speeds(self, speeds: tuple[int, ...], limits: tuple[int, int] | None) -> None:
        current = await self.read("speed_rpm")
        if not current:
            raise NotSupportedError("the tool reports no speeds")
        lowest, highest = limits or (min(current), max(current))
        if len(speeds) != len(current):
            raise ValueError(f"expected {len(current)} speeds")
        if any(rpm % 100 or not lowest <= rpm <= highest for rpm in speeds):
            raise ValueError(f"speeds must be multiples of 100 within {lowest}..{highest}")
        if list(speeds) != sorted(speeds):
            raise ValueError("speeds must not decrease from level to level")

    async def _check_precision(self, name: str, value: PrecisionSetting) -> None:
        current: PrecisionSetting = await self.read(name)
        performances, ramp_ups = FAVORITE_CHOICES[name]
        if value.performance not in (*performances, current.performance):
            raise ValueError(f"performance must be one of {performances}")
        if value.ramp_up_ms not in (*ramp_ups, current.ramp_up_ms):
            raise ValueError(f"ramp-up must be one of {ramp_ups or (current.ramp_up_ms,)}")

    async def _repeated(self, data: bytes, key: tuple[int, ...], description: str) -> StpFrame:
        # A tool may also refuse a read for a moment, so refusals are repeated too.
        async with self._lock:
            for _ in range(self._attempts - 1):
                try:
                    return await self._request(data, key, description)
                except (CommandTimeoutError, RequestRejectedError) as error:
                    _LOGGER.debug("%s, repeating the request", error)
            return await self._request(data, key, description)

    async def _read_statistics(self) -> ToolStatistics:
        counters: dict[int, int] = {}
        for address in ADDRESSES:
            request = build_frame(
                MessageId.DATA_LOG, Access.READ, payload=encode_numbers(6, [address])
            )
            # The address is part of the key: a late reply must not be taken for the next one.
            key = (MessageId.DATA_LOG, Access.READ, address)
            try:
                reply = await self._repeated(request, key, f"counter {address}")
            except (CommandTimeoutError, RequestRejectedError):
                if not counters and address == SWITCH_CYCLES:
                    raise  # Neither of the basic counters: there are no statistics.
                continue
            values = unpack_numbers(decode_message(reply.payload).get(7, []))
            if values:
                counters[address] = values[0]
        return build_statistics(counters)

    def _value(self, name: str) -> _Value:
        try:
            return _VALUES[name]
        except KeyError:
            raise NotSupportedError(f"unknown value {name!r}") from None

    async def _read_status(self) -> ToolEvents:
        async with self._lock:
            frame = await self._request(
                b"",
                (MessageId.TOOL_STATUS, Access.NOTIFY),
                "status",
                max(self._timeout, _EVENT_TIMEOUT),
            )
        fields = decode_message(frame.payload)
        return ToolEvents(
            powertrain=_events(fields, 6, _POWERTRAIN_EVENTS),
            battery=_events(fields, 7, _BATTERY_EVENTS),
            mcu=_events(fields, 8, _MCU_EVENTS),
        )

    def _handle_notification(
        self, _characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        _LOGGER.debug("RX %s", data.hex(" "))
        try:
            frame = parse_frame(bytes(data))
        except RequestRejectedError as error:
            # A refused write must not fail the read that may be waiting by now.
            self._reject(error.message_id, (error.access,), error)
            return
        except (ProtocolError, ValueError):
            _LOGGER.warning("ignoring malformed frame: %s", data.hex(" "))
            return
        key = (frame.message_id, frame.access)
        if frame.message_id == MessageId.ACCESS_TOKEN:
            self._resolve_authorization(frame)
        elif frame.message_id == MessageId.GREETING and frame.message_type == MessageType.REQUEST:
            self._greeted.set()
        elif frame.message_type == MessageType.ERROR:
            refusal = RequestRejectedError(frame.message_id, None)
            self._reject(frame.message_id, (frame.access,), refusal)
        elif frame.message_type == MessageType.RESPONSE or frame.access == Access.NOTIFY:
            if frame.access == Access.READ and frame.message_id in _POSSIBLY_AMBIGUOUS:
                self._collected.add(frame.payload)
            if frame.message_id == MessageId.DATA_LOG:
                self._resolve_counter(frame)
            else:
                self._resolve(key, frame)
        if self._on_frame:
            self._on_frame(frame)

    def _resolve_authorization(self, frame: StpFrame) -> None:
        # Only a final verdict ends the wait for the button.
        try:
            verdict = decode_message(frame.payload).get(2, [None])[-1]
        except ProtocolError:
            _LOGGER.warning("ignoring malformed authorization reply")
            return
        if verdict in (_TOKEN_GRANTED, _TOKEN_DENIED):
            self._resolve((MessageId.ACCESS_TOKEN,), frame)

    def _resolve_counter(self, frame: StpFrame) -> None:
        try:
            addresses = unpack_numbers(decode_message(frame.payload).get(6, []))
        except ProtocolError:
            _LOGGER.warning("ignoring malformed counter reply")
            return
        if addresses:
            self._resolve((frame.message_id, frame.access, addresses[0]), frame)

    def _reject(self, message_id: int, accesses: tuple[int | None, ...], error: Exception) -> None:
        """Fail the waiting request for this message, whatever else its key holds."""
        pending = self._pending
        key = pending[0] if pending else None
        if (
            isinstance(key, tuple)
            and key[0] == message_id
            and (len(key) == 1 or key[1] in accesses)
        ):
            self._fail(key, error)
