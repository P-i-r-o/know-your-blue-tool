"""Recognition and parsing of Bluetooth LE advertisements."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

BOSCH_COMPANY_ID = 0x02A6

_MASK_COIN_CELL_LOW = 0x01
_MASK_LOCKED = 0x02
_PRODUCT_NUMBER_LENGTH = 10

_GCY_VARIANT = 1
# Module generations whose advertisements and protocol are alike.
_STP_VARIANTS = frozenset({2, 13, 15})
_STP_MASK_COIN_CELL_LOW = 0x80
_STP_MASK_LOCKED = 0x08
_STP_LENGTH = 9

# The first four characters of a product number are transferred as a position
# in this table, counting from one.
_NUMBER_PREFIXES = (  # noqa: SIM905 - a literal list is far longer
    "0600 0601 0602 0603 0607 0608 0611 0612 0613 0614 0615 0616 0617 0618 0619 "
    "1600 1601 1602 1603 1604 1605 1606 1607 1608 1609 1610 1611 1612 1613 1614 "
    "1615 1616 1617 1618 1619 1981 2600 2601 2602 2603 2604 2605 2606 2607 2608 "
    "2609 2610 2615 3600 3601 3602 3603 3604 3605 3606 3607 3608 3609 3610 3611 "
    "3612 3613 3614 3615 3616 3617 3618 3619 6035 6082 6800 6801 6802 6803 6804 "
    "6805 6806 6807 6808 6809 F00Y F012 F013 F015 F016 F034 F035 F03E F03F"
).split()


@dataclass(frozen=True)
class Advertisement:
    """Information a device broadcasts before any connection.

    Attributes:
        protocol: ``"gcy"`` for :class:`~know_your_blue_tool.device.GcyDevice`, ``"stp"``
            for :class:`~know_your_blue_tool.stp_device.StpDevice`, ``None`` if unsupported.
        battery_level: Percent, only broadcast by STP modules.
    """

    product_number: str | None
    locked: bool
    coin_cell_low: bool
    protocol: str | None = "gcy"
    battery_level: int | None = None


def _find_product_number(manufacturer_data: Mapping[int, bytes]) -> str | None:
    """Find the product number.

    The module places it in a second manufacturer specific field that has no
    company identifier: one type byte followed by ten characters. Bluetooth
    stacks treat the first two bytes as the identifier, so the field has to be
    glued together again.
    """
    for company_id, data in manufacturer_data.items():
        if company_id == BOSCH_COMPANY_ID:
            continue
        field = company_id.to_bytes(2, "little") + data
        number = field[1 : 1 + _PRODUCT_NUMBER_LENGTH]
        if len(number) == _PRODUCT_NUMBER_LENGTH and number.isalnum():
            return number.decode("ascii")
    return None


def decode_stp_number(data: bytes) -> str | None:
    """Decode the six bytes in which STP modules send a product number.

    They hold a position in a table of prefixes and six bit characters.
    """
    prefix, value = data[0], int.from_bytes(data[1:6], "big")
    if not 1 <= prefix <= len(_NUMBER_PREFIXES):
        return None
    characters = ""
    while value:
        characters = chr((value & 0x3F) + 32) + characters
        value >>= 6
    number = _NUMBER_PREFIXES[prefix - 1] + characters
    return number if len(number) == _PRODUCT_NUMBER_LENGTH else None


def parse_advertisement(manufacturer_data: Mapping[int, bytes]) -> Advertisement | None:
    """Parse advertised manufacturer data, return ``None`` for foreign devices.

    The product number travels in a separate packet which is not always
    received, so it may be missing.

    The product number is returned as broadcast, which may be reversed.
    :func:`know_your_blue_tool.models.find_model` accepts both directions.
    """
    data = manufacturer_data.get(BOSCH_COMPANY_ID)
    if data is None:
        return None
    variant = data[0] if data else None
    if variant in _STP_VARIANTS and len(data) >= _STP_LENGTH:
        return Advertisement(
            product_number=decode_stp_number(data[3:9]),
            locked=bool(data[2] & _STP_MASK_LOCKED),
            coin_cell_low=bool(data[1] & _STP_MASK_COIN_CELL_LOW),
            protocol="stp",
            battery_level=data[1] & 0x7F,
        )
    flags = data[-1] if data else 0
    return Advertisement(
        product_number=_find_product_number(manufacturer_data),
        locked=bool(flags & _MASK_LOCKED),
        coin_cell_low=bool(flags & _MASK_COIN_CELL_LOW),
        protocol="gcy" if variant == _GCY_VARIANT else None,
    )
