from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

import pytest

from know_your_blue_tool import (
    Charger,
    ChargingMode,
    CommandTimeoutError,
    ConfirmationRequiredError,
    DisconnectedError,
    GcyDevice,
    NotSupportedError,
    SlotState,
    SlotValue,
    WriteVerificationError,
)


class FakeClient:
    """Stands in for ``BleakClient`` and answers from a table of payloads."""

    def __init__(
        self,
        address: str,
        *,
        timeout: float,
        disconnected_callback: Callable[[Any], None],
        winrt: dict[str, bool],
    ) -> None:
        self.is_connected = False
        self.sent: list[str] = []
        self.values: dict[tuple[int, int], bytes] = {}
        self.store_writes = True
        self.lose = 0
        self.drop_on_send = False
        self._on_disconnect = disconnected_callback
        self._notify: Callable[[Any, bytearray], None] | None = None

    async def connect(self) -> None:
        self.is_connected = True

    async def disconnect(self) -> None:
        self.is_connected = False

    async def start_notify(self, _uuid: str, callback: Callable[[Any, bytearray], None]) -> None:
        self._notify = callback

    async def write_gatt_char(self, _uuid: str, data: bytes, response: bool) -> None:
        self.sent.append(data.hex(" "))
        if self.drop_on_send:
            self.is_connected = False
            self._on_disconnect(self)
            return
        if self.lose:
            self.lose -= 1
            return
        key = (data[0], int.from_bytes(data[2:4], "big"))
        if data[1] >> 5 != 1 and self.store_writes:
            self.values[key] = data[4:]
        if key in self.values:
            self.notify(data[:4] + self.values[key])

    def notify(self, data: bytes) -> None:
        assert self._notify is not None
        asyncio.get_running_loop().call_soon(self._notify, None, bytearray(data))


def run(test: Callable[[GcyDevice, FakeClient], Coroutine[Any, Any, None]], **kwargs: Any) -> None:
    clients: list[FakeClient] = []

    def factory(*args: Any, **client_kwargs: Any) -> FakeClient:
        clients.append(FakeClient(*args, **client_kwargs))
        return clients[0]

    async def main() -> None:
        async with GcyDevice(
            "00:00:00:00:00:00", timeout=0.05, client_factory=factory, **kwargs
        ) as device:
            await test(device, clients[0])

    asyncio.run(main())


def test_the_same_value_can_be_read_repeatedly() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x18, 0x67)] = bytes([1, 42])
        assert await device.read("state_of_charge") == SlotValue(1, 42)
        assert await device.read("state_of_charge") == SlotValue(1, 42)

    run(scenario)


def test_concurrent_reads_do_not_mix_up() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x18, 0x67)] = bytes([1, 42])
        client.values[(0x18, 0x3A)] = bytes([1, 2])
        soc, mode = await asyncio.gather(
            device.read("state_of_charge"), device.read("charging_mode")
        )
        assert (soc.value, mode.value) == (42, ChargingMode.POWER_BOOST)

    run(scenario)


def test_unanswered_read_times_out() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        with pytest.raises(CommandTimeoutError):
            await device.read("bare_number")
        assert len(client.sent) == 3

    run(scenario)


def test_lost_read_is_repeated() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x18, 0x67)] = bytes([1, 42])
        client.lose = 2
        assert await device.read("state_of_charge") == SlotValue(1, 42)

    run(scenario)


def test_lost_write_is_repeated() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x18, 0x3A)] = bytes([1, 1])
        client.lose = 1
        await device.write("charging_mode", ChargingMode.STORAGE, slot=1)
        assert client.values[(0x18, 0x3A)] == bytes([1, 4])

    run(scenario)


def test_dangerous_write_is_sent_once() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.store_writes = False
        client.values[(0x12, 0x7D)] = b"\x00"
        with pytest.raises(WriteVerificationError):
            await device.write("motor_lock", True, confirm=True)
        assert client.sent == ["12 63 00 7d 01", "12 22 00 7d"]

    run(scenario)


def test_connection_loss_fails_the_pending_request() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.drop_on_send = True
        with pytest.raises(DisconnectedError):
            await device.read("bare_number")
        with pytest.raises(DisconnectedError):
            await device.read("bare_number")

    run(scenario)


def test_write_is_verified() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        await device.write("charging_mode", ChargingMode.STORAGE, slot=1)
        assert client.sent == ["18 64 00 3a 01 04", "18 22 00 3a"]

    run(scenario)


def test_ignored_write_is_reported() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.store_writes = False
        client.values[(0x18, 0x3A)] = bytes([1, 1])
        with pytest.raises(WriteVerificationError):
            await device.write("charging_mode", ChargingMode.STORAGE, slot=1)

    run(scenario)


@pytest.mark.parametrize(
    ("name", "value"), [("motor_lock", True), ("factory_reset", True), ("unlock_pin", 1234)]
)
def test_dangerous_writes_need_confirmation(name: str, value: Any) -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        with pytest.raises(ConfirmationRequiredError):
            await device.write(name, value)
        assert client.sent == []

    run(scenario)


def test_invalid_value_is_not_sent() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        with pytest.raises(ValueError):
            await device.write("kickback_level", 9)
        with pytest.raises(ValueError):
            await device.write("charging_mode", ChargingMode.STANDARD)
        with pytest.raises(NotSupportedError):
            await device.write("state_of_charge", 50, slot=1)
        with pytest.raises(NotSupportedError):
            await device.read("factory_reset")
        assert client.sent == []

    run(scenario)


def test_unlock_reports_the_lock_state() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x12, 0x78)] = b"\x00"
        assert await device.unlock(1234, confirm=True)
        assert client.sent == ["12 44 00 7b 04 d2", "12 22 00 78"]

    run(scenario)


def test_model_is_identified() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x12, 0x9A)] = b"2607226317"
        model = await device.model()
        assert model is not None and model.is_charger

    run(scenario)


def test_charger_snapshot_skips_what_is_not_reported() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x18, 0x12)] = bytes([4] + [0] * 15)
        client.values[(0x18, 0x67)] = bytes([1, 55])
        client.values[(0x18, 0x40)] = bytes([2, 1])  # another slot
        snapshot = await Charger(device).snapshot()
        assert snapshot.state is SlotState.CHARGING
        assert snapshot.state_of_charge == 55
        assert snapshot.charge_complete_tone is None
        assert snapshot.temperature is None

    run(scenario)


def test_frames_are_forwarded_to_the_listener() -> None:
    received: list[int] = []

    async def scenario(_device: GcyDevice, client: FakeClient) -> None:
        client.notify(bytes.fromhex("18 22 00 12 04"))
        client.notify(b"\x00")  # malformed, ignored
        await asyncio.sleep(0)
        assert received == [0x12]

    run(scenario, on_frame=lambda frame: received.append(frame.object_id))


def test_charger_reads_are_repeated_more_often() -> None:
    async def scenario(device: GcyDevice, client: FakeClient) -> None:
        client.values[(0x18, 0x67)] = bytes([1, 42])
        client.lose = 5
        assert await device.read("state_of_charge") == SlotValue(1, 42)

    run(scenario)
