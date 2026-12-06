"""Discovery of nearby devices."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from .advertisement import Advertisement, parse_advertisement
from .models import Model, find_model


@dataclass(frozen=True)
class DiscoveredDevice:
    """A device found while scanning."""

    address: str
    name: str | None
    rssi: int
    advertisement: Advertisement
    model: Model | None
    ble_device: BLEDevice


async def scan(duration: float = 5.0) -> list[DiscoveredDevice]:
    """Return the Bosch devices heard during ``duration`` seconds, strongest first.

    Tools may sleep until their trigger is pressed.
    """
    found: dict[str, DiscoveredDevice] = {}

    def on_advertisement(device: BLEDevice, data: AdvertisementData) -> None:
        advertisement = parse_advertisement(data.manufacturer_data)
        if advertisement is None:
            return
        # Only some packets carry the product number, keep the one seen before.
        previous = found.get(device.address)
        if previous and not advertisement.product_number:
            advertisement = replace(
                advertisement, product_number=previous.advertisement.product_number
            )
        number = advertisement.product_number
        found[device.address] = DiscoveredDevice(
            address=device.address,
            name=data.local_name or device.name or (previous.name if previous else None),
            rssi=data.rssi,
            advertisement=advertisement,
            model=find_model(number) if number else None,
            ble_device=device,
        )

    async with BleakScanner(detection_callback=on_advertisement):
        await asyncio.sleep(duration)
    return sorted(found.values(), key=lambda item: item.rssi, reverse=True)
