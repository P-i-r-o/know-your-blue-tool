"""List the Bosch devices in range."""

import asyncio

from know_your_blue_tool import scan


async def main() -> None:
    print("Scanning... (pull the trigger of a tool to wake it)")
    devices = await scan(duration=8.0)
    if not devices:
        print("No devices found.")
    for device in devices:
        model = device.model.name if device.model else "unknown model"
        print(
            f"{device.address}  {device.rssi:4d} dBm  {model}  locked={device.advertisement.locked}"
        )


if __name__ == "__main__":
    asyncio.run(main())
