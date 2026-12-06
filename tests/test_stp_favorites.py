"""Favourite mode and raw counters, with payloads captured from a GBH 18V-34 CF."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from test_stp import FakeTool

from know_your_blue_tool import (
    ConfirmationRequiredError,
    KickBackSetting,
    PrecisionSetting,
    StpDevice,
    find_model,
)
from know_your_blue_tool.stp import Access, MessageType, build_frame, decode_message, parse_frame
from know_your_blue_tool.stp_device import _decode_product_number
from know_your_blue_tool.stp_statistics import build_statistics


class FakeHammer(FakeTool):
    """A tool whose messages 118, 119 and 123 are addressed by fields 1 to 3."""

    CAPTURED = (
        (119, "08 04 10 01 18 02 30 64 38 0a"),
        (119, "08 04 10 01 18 01 30 64 38 0a"),
        (119, "08 04 10 02 18 03 30 64 38 0f"),
        (123, "08 04 10 01 18 7f 30 01 38 00"),
        (118, "08 04 10 02 18 03 30 00"),
    )

    def __init__(self, address: str, **kwargs: Any) -> None:
        super().__init__(address, **kwargs)
        self.parts = {
            (message_id, bytes.fromhex(payload)[:6]): bytes.fromhex(payload)
            for message_id, payload in self.CAPTURED
        }

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool) -> None:
        frame = parse_frame(data)
        part = (frame.message_id, frame.payload[:6])
        if part not in self.parts:
            await super().write_gatt_char(uuid, data, response)
            return
        self.sent.append(data.hex(" "))
        if frame.access == Access.WRITE:
            self.parts[part] = frame.payload
        reply = build_frame(frame.message_id, frame.access, MessageType.RESPONSE, self.parts[part])
        self.notify(reply)


def run(test: Any) -> None:
    async def session() -> None:
        async with StpDevice("00:00", timeout=0.05, client_factory=FakeHammer) as tool:
            await test(tool, tool._client)

    asyncio.run(session())


def test_favorite_mode_is_read() -> None:
    async def check(tool: StpDevice, fake: FakeHammer) -> None:
        assert await tool.read("favorite_forward") == PrecisionSetting(100, 100)
        assert await tool.read("favorite_chiseling") == PrecisionSetting(100, 150)
        assert await tool.read("favorite_kickback") == KickBackSetting(True, False)
        assert await tool.read("favorite_idle_soft_start") is False

    run(check)


def test_favorite_mode_is_written_to_the_selected_part() -> None:
    async def check(tool: StpDevice, fake: FakeHammer) -> None:
        with pytest.raises(ConfirmationRequiredError):
            await tool.write("favorite_forward", PrecisionSetting(85, 500))
        await tool.write("favorite_forward", PrecisionSetting(85, 500), confirm=True)
        assert fake.sent[-2] == "24 09 0a dd 08 04 10 01 18 02 30 55 38 32"
        assert await tool.read("favorite_reverse") == PrecisionSetting(100, 100)
        await tool.write("favorite_kickback", KickBackSetting(True, True), confirm=True)
        assert await tool.read("favorite_kickback") == KickBackSetting(True, True)

    run(check)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("favorite_forward", PrecisionSetting(60, 100)),
        ("favorite_forward", PrecisionSetting(85, 200)),
        ("favorite_chiseling", PrecisionSetting(80, 500)),
        ("favorite_kickback", KickBackSetting(False, True)),
    ],
)
def test_values_the_application_does_not_offer_are_not_sent(name: str, value: Any) -> None:
    async def check(tool: StpDevice, fake: FakeHammer) -> None:
        with pytest.raises(ValueError):
            await tool.write(name, value, confirm=True)
        assert not any(parse_frame(bytes.fromhex(f)).access == Access.WRITE for f in fake.sent[1:])

    run(check)


def test_counters_that_do_not_answer_are_left_out() -> None:
    async def check(tool: StpDevice, fake: FakeHammer) -> None:
        counters = await tool.read_counters((80, 81, 87))
        assert set(counters) <= {80, 87}
        assert 80 in counters

    run(check)


@pytest.mark.parametrize(
    ("counters", "expected"),
    [
        ({80: 395101, 160: 357499, 161: 37564, 162: 38}, (35749.9, 3756.4, 3.8)),
        ({80: 395101, 160: 357499, 161: 37564, 162: 900}, None),
        ({80: 500, 160: 500, 161: 0, 162: 0}, None),
        ({80: 500}, None),
    ],
)
def test_mode_times_need_matching_counters(counters: dict[int, int], expected: Any) -> None:
    assert build_statistics(counters).mode_times == expected


def test_run_lengths_need_to_fit_the_switch_cycles() -> None:
    runs = (2622, 1829, 418, 341, 393, 189)
    counters = {87: 5997, **dict(zip(range(107, 113), runs, strict=True))}
    assert build_statistics(counters).run_lengths == runs
    assert build_statistics({**counters, 87: 100}).run_lengths is None
    assert build_statistics({**counters, 87: 9000}).run_lengths is None


@pytest.mark.parametrize(
    ("counters", "expected"),
    [
        ({80: 534309, 158: 430948, 159: 103361}, (43094.8, 10336.1)),
        ({80: 406141, 158: 406141, 159: 0}, None),
        ({80: 395101, 158: 0, 159: 0}, None),
    ],
)
def test_eco_times_need_matching_counters(counters: dict[int, int], expected: Any) -> None:
    assert build_statistics(counters).eco_times == expected


def test_product_number_names_the_model() -> None:
    # Product number of a GKT 18V-52 GC followed by a made up serial number.
    payload = bytes.fromhex("32 0a 32 09 a2 51 04 10 11 22 33 44")

    number = _decode_product_number(decode_message(payload))

    model = find_model(number)
    assert number == "3601FB4000"
    assert model is not None
    assert model.name == "GKT 18V-52 GC Professional"
