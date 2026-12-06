"""Bluetooth connection shared by the protocol specific device classes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Hashable
from types import TracebackType
from typing import Any, Generic, TypeVar

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice

from .exceptions import CommandTimeoutError, DisconnectedError

_LOGGER = logging.getLogger(__name__)

ReplyT = TypeVar("ReplyT")
ConnectionT = TypeVar("ConnectionT", bound="GattConnection[Any]")


class GattConnection(Generic[ReplyT]):
    """One command characteristic: writes without response, replies by notification.

    Requests are serialized with ``_lock``; only one waits for a reply at a time.
    """

    _characteristic: str

    def __init__(
        self,
        address: str | BLEDevice,
        *,
        timeout: float = 1.0,
        retries: int = 2,
        connect_timeout: float = 15.0,
        client_factory: Callable[..., Any] = BleakClient,
    ) -> None:
        self._timeout = timeout
        self._attempts = retries + 1
        self._client = client_factory(
            address,
            timeout=connect_timeout,
            disconnected_callback=self._handle_disconnect,
            # Windows may otherwise serve a stale GATT table without the command service.
            winrt={"use_cached_services": False},
        )
        self._lock = asyncio.Lock()
        self._pending: tuple[Hashable, asyncio.Future[ReplyT]] | None = None

    @property
    def is_connected(self) -> bool:
        return bool(self._client.is_connected)

    async def connect(self) -> None:
        await self._client.connect()
        try:
            await self._client.start_notify(self._characteristic, self._handle_notification)
            await self._after_connect()
        except BaseException:
            await self._client.disconnect()
            raise

    async def disconnect(self) -> None:
        # Disconnecting also removes the notification subscription.
        await self._client.disconnect()

    async def __aenter__(self: ConnectionT) -> ConnectionT:
        await self.connect()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.disconnect()

    async def _after_connect(self) -> None:
        """Hook for protocols that start with a handshake."""

    async def _send(self, data: bytes) -> None:
        if not self.is_connected:
            raise DisconnectedError("not connected")
        _LOGGER.debug("TX %s", data.hex(" "))
        await self._client.write_gatt_char(self._characteristic, data, response=False)

    async def _request(
        self, data: bytes, key: Hashable, description: str, timeout: float | None = None
    ) -> ReplyT:
        """Send ``data`` and wait for the reply matching ``key``. The lock must be held.

        Empty ``data`` only waits, for values the device announces by itself.
        """
        future: asyncio.Future[ReplyT] = asyncio.get_running_loop().create_future()
        self._pending = (key, future)
        try:
            if data:
                await self._send(data)
            elif not self.is_connected:
                raise DisconnectedError("not connected")
            return await asyncio.wait_for(future, timeout or self._timeout)
        except asyncio.TimeoutError:
            raise CommandTimeoutError(f"no reply for {description}") from None
        finally:
            self._pending = None

    def _resolve(self, key: Hashable, reply: ReplyT) -> None:
        """Hand a received reply to the request waiting for it, if any."""
        if self._pending and self._pending[0] == key and not self._pending[1].done():
            self._pending[1].set_result(reply)

    def _fail(self, key: Hashable, error: Exception) -> None:
        if self._pending and self._pending[0] == key and not self._pending[1].done():
            self._pending[1].set_exception(error)

    def _handle_notification(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        raise NotImplementedError

    def _handle_disconnect(self, _client: object) -> None:
        if self._pending and not self._pending[1].done():
            self._pending[1].set_exception(DisconnectedError("connection lost"))
