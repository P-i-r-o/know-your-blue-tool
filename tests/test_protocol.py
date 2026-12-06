from __future__ import annotations

from dataclasses import asdict, is_dataclass
from enum import IntFlag
from typing import Any

import pytest

from know_your_blue_tool.codecs import LightSetting, decode_ntc_temperature
from know_your_blue_tool.commands import get_command
from know_your_blue_tool.exceptions import BlueToolError, ProtocolError
from know_your_blue_tool.protocol import build_read_frame, build_write_frame, parse_frame


def to_plain(value: Any) -> Any:
    """Convert decoded values into what ``vectors.json`` can express."""
    if isinstance(value, IntFlag):
        return [flag.name.lower() for flag in type(value) if flag & value and flag.name]
    if is_dataclass(value) and not isinstance(value, type):
        return {key: to_plain(getattr(value, key)) for key in asdict(value)}
    if isinstance(value, tuple):
        return [to_plain(item) for item in value]
    return value


def from_plain(value: Any) -> Any:
    return LightSetting(**value) if isinstance(value, dict) else value


def test_read_frames(vectors: dict[str, list[dict[str, Any]]]) -> None:
    for case in vectors["read_frames"]:
        command = get_command(case["command"])
        frame = build_read_frame(command.service, command.object_id)
        assert frame.hex(" ") == case["frame"], case


def test_write_frames(vectors: dict[str, list[dict[str, Any]]]) -> None:
    for case in vectors["write_frames"]:
        command = get_command(case["command"])
        payload = command.encode(from_plain(case["value"]), case.get("slot"))
        frame = build_write_frame(
            command.service, command.object_id, payload, expect_reply=command.replies_to_write
        )
        assert frame.hex(" ") == case["frame"], case


def test_invalid_writes_are_rejected(vectors: dict[str, list[dict[str, Any]]]) -> None:
    for case in vectors["invalid_writes"]:
        command = get_command(case["command"])
        with pytest.raises((ValueError, TypeError, BlueToolError)):
            command.encode(from_plain(case["value"]), case.get("slot"))


def test_decoding(vectors: dict[str, list[dict[str, Any]]]) -> None:
    for case in vectors["decode"]:
        value = get_command(case["command"]).decode(bytes.fromhex(case["payload"]))
        assert to_plain(value) == case["value"], case


def test_short_payloads_are_rejected(vectors: dict[str, list[dict[str, Any]]]) -> None:
    for case in vectors["short_payloads"]:
        with pytest.raises(ProtocolError):
            get_command(case["command"]).decode(bytes.fromhex(case["payload"]))


def test_parse_frame() -> None:
    frame = parse_frame(bytes.fromhex("18 64 00 67 01 50"))
    assert (frame.service, frame.message_type, frame.object_id) == (0x18, 3, 0x67)
    assert frame.payload == bytes([1, 80])
    with pytest.raises(ProtocolError):
        parse_frame(b"\x18\x22")


def test_oversized_payload_is_rejected() -> None:
    with pytest.raises(ProtocolError):
        build_write_frame(0x12, 1, bytes(30))


@pytest.mark.parametrize("raw", [0, 255])
def test_temperature_out_of_range(raw: int) -> None:
    assert decode_ntc_temperature(raw) is None


def test_temperature_rises_when_reading_falls() -> None:
    warm, cold = decode_ntc_temperature(60), decode_ntc_temperature(200)
    assert warm is not None and cold is not None and warm > cold


def test_unknown_command() -> None:
    with pytest.raises(ValueError, match="unknown command"):
        get_command("nonsense")
