"""Read a tool nearby that speaks STP."""

import asyncio

from know_your_blue_tool import STP_VALUES, BlueToolError, StpDevice, scan


async def main() -> None:
    print("Searching, pull the trigger of the tool...")
    tools = [found for found in await scan(10.0) if found.advertisement.protocol == "stp"]
    if not tools:
        print("No tool found.")
        return

    found = tools[0]
    print(found.model.name if found.model else "Unknown model")
    async with StpDevice(found.ble_device) as tool:
        for name in STP_VALUES:
            try:
                print(f"{name}: {await tool.read(name)}")
            except BlueToolError as error:
                print(f"{name}: {error}")


asyncio.run(main())
