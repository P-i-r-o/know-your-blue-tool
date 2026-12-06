from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Coroutine
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

import pytest

from know_your_blue_tool import (
    AmbiguousReplyError,
    CommandTimeoutError,
    ConfirmationRequiredError,
    LightSetting,
    NotAuthorizedError,
    NotSupportedError,
    PanelBrightness,
    RequestRejectedError,
    StpDevice,
    WriteVerificationError,
)
from know_your_blue_tool.exceptions import ProtocolError
from know_your_blue_tool.stp import (
    Access,
    MessageType,
    build_frame,
    decode_message,
    encode_message,
    encode_numbers,
    parse_frame,
    unpack_numbers,
)

VECTORS = json.loads(Path(__file__).with_name("vectors.json").read_text("utf-8"))["stp"]


class FakeTool:
    """Stands in for ``BleakClient``: replays captured replies and keeps written values."""

    def __init__(self, address: str, *, disconnected_callback: Any, **_: Any) -> None:
        self.is_connected = False
        self.sent: list[str] = []
        self.lose = 0
        self.reject_writes = False
        self.ignore_writes = False
        self.second_answers: dict[int, bytes] = {}
        self.forbidden: set[int] = set()
        self.refuse_after_write: set[int] = set()
        self.button_pressed = True
        self.token = 0
        self.payloads: dict[int, bytes] = {}
        for vector in VECTORS["values"]:
            frame = parse_frame(bytes.fromhex(vector["frame"]))
            self.payloads[frame.message_id] = frame.payload
        self._notify: Any = None

    async def connect(self) -> None:
        self.is_connected = True

    async def disconnect(self) -> None:
        self.is_connected = False

    async def start_notify(self, _uuid: str, callback: Any) -> None:
        self._notify = callback
        self.notify(bytes.fromhex(VECTORS["greeting"]))

    async def write_gatt_char(self, _uuid: str, data: bytes, response: bool) -> None:
        self.sent.append(data.hex(" "))
        frame = parse_frame(data)
        if frame.message_type != MessageType.REQUEST:
            return
        if self.lose:
            self.lose -= 1
            return
        if frame.message_id == 113:
            self.answer_token(decode_message(frame.payload))
            return
        if frame.message_id == 108:
            self.answer_counter(frame)
            return
        if frame.access == Access.WRITE and frame.message_id in self.forbidden:
            self.refuse(frame.message_id)
            return
        if frame.access == Access.WRITE:
            if self.reject_writes:
                self.notify(build_frame(frame.message_id, frame.access, MessageType.ERROR))
                return
            if not self.ignore_writes:
                self.payloads[frame.message_id] = frame.payload
        if frame.access == Access.READ and frame.message_id in self.second_answers:
            second = self.second_answers[frame.message_id]
            self.notify(build_frame(frame.message_id, frame.access, MessageType.RESPONSE, second))
        if frame.message_id in self.payloads:
            self.notify(
                build_frame(
                    frame.message_id,
                    frame.access,
                    MessageType.RESPONSE,
                    self.payloads[frame.message_id],
                )
            )
        if frame.access == Access.WRITE and frame.message_id in self.refuse_after_write:
            self.refuse(frame.message_id)

    def answer_token(self, fields: dict[int, Any]) -> None:
        command, token = fields[1][0], fields[6][0]
        if command == 2:
            if not self.button_pressed:
                return
            self.token = token
        verdict = 1 if token == self.token else 2
        payload = encode_message({1: command, 2: verdict, 6: token})
        self.notify(build_frame(113, Access.EXECUTE, MessageType.RESPONSE, payload))

    def refuse(self, message_id: int) -> None:
        """The frame a GKT saw sends when a write is not permitted."""
        self.notify(bytes([0x04, 0x14 | message_id >> 6, 0x02, (message_id & 0x3F) << 2 | 1]))

    def answer_counter(self, frame: Any) -> None:
        address = unpack_numbers(decode_message(frame.payload)[6])[0]
        value = VECTORS["counters"]["raw"].get(str(address))
        if value is None:
            return
        payload = encode_numbers(6, [address]) + encode_numbers(7, [value])
        self.notify(build_frame(108, Access.READ, MessageType.RESPONSE, payload))

    def notify(self, data: bytes) -> None:
        asyncio.get_running_loop().call_soon(self._notify, None, bytearray(data))


def run(test: Callable[[StpDevice, FakeTool], Coroutine[Any, Any, None]]) -> None:
    tools: list[FakeTool] = []

    def factory(*args: Any, **kwargs: Any) -> FakeTool:
        tools.append(FakeTool(*args, **kwargs))
        return tools[0]

    async def main() -> None:
        async with StpDevice("00:00:00:00:00:00", timeout=0.05, client_factory=factory) as tool:
            tool.second_reply_window = 0.01
            tool.button_timeout = 0.05
            await test(tool, tools[0])

    asyncio.run(main())


def plain(value: Any) -> Any:
    """Make a result comparable with JSON."""
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    return json.loads(json.dumps(value))


@pytest.mark.parametrize("vector", VECTORS["build"])
def test_build_frame(vector: dict[str, Any]) -> None:
    frame = build_frame(
        vector["id"],
        Access(vector["access"]),
        MessageType(vector["type"]),
        bytes.fromhex(vector["payload"]),
    )
    assert frame.hex(" ") == vector["frame"]


@pytest.mark.parametrize("data", ["24 11", "24 11 05 a8 30 0a", "64 11 02 00 a8 30 0a"])
def test_malformed_frames_are_rejected(data: str) -> None:
    with pytest.raises(ProtocolError):
        parse_frame(bytes.fromhex(data))


def test_truncated_message_is_rejected() -> None:
    with pytest.raises(ProtocolError):
        decode_message(bytes.fromhex("32 05 01"))


def test_greeting_is_answered_first() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        assert fake.sent == ["24 11 02 ac 30 02"]

    run(scenario)


def test_captured_values_are_decoded() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        for vector in VECTORS["values"]:
            assert plain(await tool.read(vector["name"])) == vector["value"], vector["name"]

    run(scenario)


def test_status_is_taken_from_the_next_event() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        pending = asyncio.ensure_future(tool.read("status"))
        await asyncio.sleep(0.01)
        fake.notify(bytes.fromhex(VECTORS["status"]["frame"]))
        assert plain(await pending) == VECTORS["status"]["value"]

    run(scenario)


def test_lost_read_is_repeated_and_silence_times_out() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        fake.lose = 2
        assert await tool.read("ui_afterglow") == 10
        del fake.payloads[106]
        with pytest.raises(CommandTimeoutError):
            await tool.read("ui_afterglow")

    run(scenario)


def test_writes_are_verified() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        await tool.write("ui_afterglow", 20)
        assert "24 09 02 a9 30 14" in fake.sent
        await tool.write("ui_brightness", PanelBrightness(automatic=True))
        await tool.write("ui_brightness", PanelBrightness(automatic=False, level=40))
        assert "24 09 04 a5 30 01 38 28" in fake.sent
        fake.ignore_writes = True
        with pytest.raises(WriteVerificationError):
            await tool.write("ui_afterglow", 30)

    run(scenario)


def test_refused_and_invalid_writes() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        sent = len(fake.sent)
        for name, value in [("ui_afterglow", 4), ("ui_brightness", PanelBrightness(False, 101))]:
            with pytest.raises(ValueError):
                await tool.write(name, value)
        with pytest.raises(NotSupportedError):
            await tool.write("battery_level", 1)
        assert len(fake.sent) == sent
        fake.reject_writes = True
        with pytest.raises(RequestRejectedError):
            await tool.write("ui_afterglow", 20)

    run(scenario)


def test_statistics() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        assert plain(await tool.read("statistics")) == VECTORS["counters"]["value"]

    run(scenario)


def test_speeds_need_confirmation_and_stay_within_limits() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        speeds = (2800, 3300, 3900, 4400, 5000, 5400)
        with pytest.raises(ConfirmationRequiredError):
            await tool.write("speed_rpm", speeds)
        for wrong in [
            (2700, 3300, 3900, 4400, 5000, 5500),
            (2800, 3300, 3900, 4400, 5000, 5600),
            (2800, 3300, 3900, 4400, 5000, 4900),
            (2800, 3300, 3900, 4400, 5000, 5450),
            (2800, 5500),
        ]:
            with pytest.raises(ValueError):
                await tool.write("speed_rpm", wrong, confirm=True)
        assert not [frame for frame in fake.sent if frame.startswith("24 09")]
        await tool.write("speed_rpm", speeds, confirm=True)
        assert await tool.read("speed_rpm") == speeds
        # The range of the tool has shrunk; explicit limits widen it again.
        factory = (2800, 3300, 3900, 4400, 5000, 5500)
        await tool.write("speed_rpm", factory, confirm=True, limits=(2800, 5500))
        await tool.write("speed_level_count", 5, confirm=True)
        with pytest.raises(ValueError):
            await tool.write("speed_level_count", 7, confirm=True)

    run(scenario)


def test_work_light_and_soft_start() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        await tool.write("work_light_brightness", LightSetting(enabled=True, level=30))
        await tool.write("work_light_brightness", LightSetting(enabled=False, level=30))
        await tool.write("work_light_afterglow", 0)
        fake.payloads[76] = bytes.fromhex("30 00")
        await tool.write("soft_start", True)
        assert await tool.read("soft_start") is True

    run(scenario)


def test_factory_reset_needs_confirmation_and_is_sent_once() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        with pytest.raises(ConfirmationRequiredError):
            await tool.factory_reset()
        sent = len(fake.sent)
        await tool.factory_reset(confirm=True)
        assert fake.sent[sent:] == ["24 09 02 ba 08 01"]

    run(scenario)


def test_write_that_is_not_permitted() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        fake.forbidden.add(94)
        with pytest.raises(RequestRejectedError) as caught:
            await tool.write("speed_level_count", 5, confirm=True)
        assert (caught.value.status, caught.value.message_id) == (2, 94)

    run(scenario)


def test_additional_refusal_after_a_successful_write_is_ignored() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        fake.refuse_after_write.add(121)
        await tool.write("work_light_brightness", LightSetting(enabled=True, level=40))
        assert await tool.read("work_light_brightness") == LightSetting(True, 40)

    run(scenario)


def test_conflicting_answers_are_reported_and_nothing_is_written() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        fake.second_answers[122] = bytes.fromhex("30 0a")
        with pytest.raises(AmbiguousReplyError):
            await tool.read("work_light_afterglow")
        with pytest.raises(AmbiguousReplyError):
            await tool.write("work_light_afterglow", 6)
        assert not [frame for frame in fake.sent if frame.startswith("24 09")]

    run(scenario)


def test_authorization() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        with pytest.raises(ConfirmationRequiredError):
            await tool.authorize()
        fake.button_pressed = False
        with pytest.raises(NotAuthorizedError):
            await tool.authorize(confirm=True)
        fake.button_pressed = True
        token = await tool.authorize(confirm=True)
        assert token == fake.token > 0
        assert await tool.authorize(token) == token
        with pytest.raises(NotAuthorizedError):
            await tool.authorize(token + 1)
        fake.payloads[120] = bytes.fromhex("30 01")
        assert await tool.is_authorized()
        fake.payloads[120] = bytes.fromhex("30 00")
        assert not await tool.is_authorized()

    run(scenario)


def test_speeds_are_sent_only_once() -> None:
    async def scenario(tool: StpDevice, fake: FakeTool) -> None:
        fake.ignore_writes = True
        with pytest.raises(WriteVerificationError):
            await tool.write("speed_rpm", (2800, 3300, 3900, 4400, 5000, 5400), confirm=True)
        assert len([frame for frame in fake.sent if frame.startswith("24 09")]) == 1

    run(scenario)
