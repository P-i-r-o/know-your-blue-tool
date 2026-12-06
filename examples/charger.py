"""Show the state of a charger and optionally change its settings.

Examples:
    python examples/charger.py AA:BB:CC:DD:EE:FF
    python examples/charger.py AA:BB:CC:DD:EE:FF --mode long_life --tone off
"""

import argparse
import asyncio
import logging
from dataclasses import fields

from know_your_blue_tool import Charger, ChargingMode, GcyDevice


def parse_arguments() -> argparse.Namespace:
    modes = [mode.name.lower() for mode in ChargingMode]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("address", help="Bluetooth address, see scan.py")
    parser.add_argument("--slot", type=int, default=1)
    parser.add_argument("--mode", choices=modes, help="set the current charging mode")
    parser.add_argument("--default-mode", choices=modes, help="set the default charging mode")
    parser.add_argument("--tone", choices=["on", "off"], help="charge complete tone")
    parser.add_argument("--verbose", action="store_true", help="log all frames")
    return parser.parse_args()


async def main() -> None:
    args = parse_arguments()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)

    async with GcyDevice(args.address) as device:
        model = await device.model()
        print(f"Model: {model.name if model else 'unknown'}")
        charger = Charger(device, args.slot)
        if args.mode:
            await charger.set_charging_mode(ChargingMode[args.mode.upper()])
        if args.default_mode:
            await charger.set_default_charging_mode(ChargingMode[args.default_mode.upper()])
        if args.tone:
            await charger.set_charge_complete_tone(args.tone == "on")

        snapshot = await charger.snapshot()
        for field in fields(snapshot):
            print(f"{field.name:24} {getattr(snapshot, field.name)!r}")


if __name__ == "__main__":
    asyncio.run(main())
