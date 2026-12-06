"""Connection to a device that speaks the GCY protocol."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice

from .commands import Command, Service, SlotValue, get_command
from .connection import GattConnection
from .exceptions import (
    CommandTimeoutError,
    ConfirmationRequiredError,
    NotSupportedError,
    ProtocolError,
    WriteVerificationError,
)
from .models import Model, find_model
from .protocol import (
    CHARACTERISTIC_UUID,
    Frame,
    build_read_frame,
    build_write_frame,
    parse_frame,
)

_LOGGER = logging.getLogger(__name__)

FrameListener = Callable[[Frame], None]


class GcyDevice(GattConnection[Frame]):
    """Asynchronous access to a device.

    Requests are serialized: only one of them waits for an answer at a time.
    Frames get lost now and then, especially with a weak signal, so unanswered
    reads are repeated.

    Example:
        async with GcyDevice(address) as device:
            print(await device.read("bare_number"))

    Args:
        address: Bluetooth address or a ``BLEDevice`` obtained from a scan.
        timeout: Seconds to wait for each reply.
        retries: How often a read or an ineffective write is repeated.
        connect_timeout: Seconds to wait for the connection.
        client_factory: Replaces ``BleakClient``, mainly for testing.
        on_frame: Called for every received frame, including unsolicited ones.
    """

    _characteristic = CHARACTERISTIC_UUID

    def __init__(
        self,
        address: str | BLEDevice,
        *,
        timeout: float = 1.0,
        retries: int = 2,
        connect_timeout: float = 15.0,
        client_factory: Callable[..., Any] = BleakClient,
        on_frame: FrameListener | None = None,
    ) -> None:
        super().__init__(
            address,
            timeout=timeout,
            retries=retries,
            connect_timeout=connect_timeout,
            client_factory=client_factory,
        )
        self._on_frame = on_frame

    async def read(self, name: str) -> Any:
        """Read a value.

        Per-slot commands return a :class:`~know_your_blue_tool.commands.SlotValue`; the
        device decides which slot it reports.

        Raises:
            CommandTimeoutError: The device did not answer, often because it
                does not support the command.
        """
        command = get_command(name)
        if not command.readable:
            raise NotSupportedError(f"{name} cannot be read")
        frame = await self.read_raw(command.service, command.object_id)
        return command.decode(frame.payload)

    async def read_raw(self, service: int, object_id: int) -> Frame:
        """Request any object and return the reply frame unchanged."""
        request = build_read_frame(service, object_id)
        # A charger with a battery inserted was seen to lose every second request.
        attempts = self._attempts * (2 if service == Service.CHARGER else 1)
        async with self._lock:
            for _ in range(attempts - 1):
                try:
                    return await self._exchange(request, service, object_id)
                except CommandTimeoutError:
                    _LOGGER.debug("no reply, repeating the request")
            return await self._exchange(request, service, object_id)

    async def write(
        self,
        name: str,
        value: Any,
        *,
        slot: int | None = None,
        confirm: bool = False,
        verify: bool = True,
    ) -> None:
        """Change a value.

        A setting that reads back unchanged is written again. Dangerous commands
        are sent only once.

        Args:
            name: Command name.
            value: New value, validated before anything is sent.
            slot: Charger slot, required by per-slot commands.
            confirm: Must be ``True`` for dangerous commands.
            verify: Read the value back and compare.

        Raises:
            ConfirmationRequiredError: A dangerous command lacks ``confirm``.
            WriteVerificationError: The device reports a different value.
        """
        command = get_command(name)
        if not command.writable:
            raise NotSupportedError(f"{name} cannot be written")
        if command.dangerous and not confirm:
            raise ConfirmationRequiredError(f"{name} is dangerous, pass confirm=True")
        request = build_write_frame(
            command.service,
            command.object_id,
            command.encode(value, slot),
            expect_reply=command.replies_to_write,
        )
        if not command.replies_to_write:
            async with self._lock:
                await self._send(request)
            return

        check = verify and command.readable
        attempts = self._attempts if check and not command.dangerous else 1
        for attempt in range(1, attempts + 1):
            async with self._lock:
                try:
                    await self._exchange(request, command.service, command.object_id)
                except CommandTimeoutError:
                    # The read back below tells whether the write took effect.
                    if not check:
                        raise
            if not check:
                return
            try:
                await self._verify(command, value, slot)
                return
            except WriteVerificationError:
                if attempt == attempts:
                    raise

    async def identify(self) -> None:
        """Make the device draw attention to itself, for example by blinking."""
        await self.write("identify", True)

    async def unlock(self, pin: int, *, confirm: bool = False) -> bool:
        """Send the PIN of a locked tool and return whether it is unlocked."""
        await self.write("unlock_pin", pin, confirm=confirm)
        return not await self.read("locked")

    async def factory_reset(self, *, confirm: bool = False) -> None:
        """Restore factory settings."""
        await self.write("factory_reset", True, confirm=confirm)

    async def model(self) -> Model | None:
        """Identify the product, ``None`` if it is not in the catalogue."""
        for name in ("bare_number", "elo_number"):
            try:
                number = await self.read(name)
            except CommandTimeoutError:
                continue
            if model := find_model(number):
                return model
        return None

    async def _verify(self, command: Command[Any], value: Any, slot: int | None) -> None:
        actual = await self.read(command.name)
        if isinstance(actual, SlotValue):
            if actual.slot != slot:
                _LOGGER.warning(
                    "%s: cannot verify slot %s, the device reported slot %s",
                    command.name,
                    slot,
                    actual.slot,
                )
                return
            actual = actual.value
        if actual != value:
            raise WriteVerificationError(command.name, value, actual)

    async def _exchange(self, data: bytes, service: int, object_id: int) -> Frame:
        return await self._request(
            data, (service, object_id), f"object {object_id:#06x} of service {service:#04x}"
        )

    def _handle_notification(
        self, _characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        _LOGGER.debug("RX %s", data.hex(" "))
        try:
            frame = parse_frame(bytes(data))
        except ProtocolError:
            _LOGGER.warning("ignoring malformed frame: %s", data.hex(" "))
            return
        self._resolve((frame.service, frame.object_id), frame)
        if self._on_frame:
            self._on_frame(frame)
