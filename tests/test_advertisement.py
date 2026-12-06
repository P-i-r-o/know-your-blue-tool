from __future__ import annotations

from know_your_blue_tool.advertisement import BOSCH_COMPANY_ID, parse_advertisement
from know_your_blue_tool.commands import COMMANDS
from know_your_blue_tool.models import all_models, find_model

# Variant, reversed (made up) MAC address, flags.
BOSCH_FIELD = bytes.fromhex("01 66 55 44 33 22 11 08")


def test_product_number_field_is_reassembled() -> None:
    # One type byte and ten characters; the stack splits off two bytes as company id.
    field = b"\x00" + b"7136227062"
    data = {BOSCH_COMPANY_ID: BOSCH_FIELD, int.from_bytes(field[:2], "little"): field[2:]}

    advertisement = parse_advertisement(data)

    assert advertisement is not None
    assert advertisement.product_number == "7136227062"
    assert not advertisement.locked
    assert not advertisement.coin_cell_low


def test_flags() -> None:
    advertisement = parse_advertisement({BOSCH_COMPANY_ID: BOSCH_FIELD[:-1] + b"\x03"})
    assert advertisement is not None
    assert (advertisement.locked, advertisement.coin_cell_low) == (True, True)
    assert advertisement.product_number is None


def test_foreign_device() -> None:
    assert parse_advertisement({0x004C: b"\x01\x02"}) is None


def test_model_lookup_accepts_both_directions() -> None:
    forwards, backwards = find_model("2607226317"), find_model("7136227062")
    assert forwards is not None and forwards == backwards
    assert forwards.is_charger
    assert "charging_mode" in forwards.features


def test_unknown_model() -> None:
    assert find_model("0000000000") is None
    assert find_model("") is None


def test_catalogue_only_names_known_commands() -> None:
    assert {feature for model in all_models() for feature in model.features} <= set(COMMANDS)


def test_stp_advertisement() -> None:
    # Variant, battery level, flags, product number, made up serial number.
    data = bytes.fromhex("02 16 03 32 09 a2 51 04 10 11 22 33 44")

    advertisement = parse_advertisement({BOSCH_COMPANY_ID: data})

    assert advertisement is not None
    assert advertisement.protocol == "stp"
    assert advertisement.product_number == "3601FB4000"
    assert advertisement.battery_level == 22
    assert (advertisement.locked, advertisement.coin_cell_low) == (False, False)
    model = find_model(advertisement.product_number)
    assert model is not None and model.name == "GKT 18V-52 GC Professional"
