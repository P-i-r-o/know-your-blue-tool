# Developer notes

Everything that is not needed to simply use the web page: the Python library,
what was verified on which device, the protocols and how to work on the code.
The instructions for users are in the [README](../README.md).

## Development

```bash
poetry install
poetry run pytest
poetry run ruff check
poetry run ruff format --check
poetry run mypy
node --test tests/test_web_protocol.mjs
```

The web page repeats both protocols in JavaScript. Both implementations are
tested against [`tests/vectors.json`](../tests/vectors.json); extend it when you
change either of them.

The product catalogue is in `models.json`, with a copy inside the page; the
tests check that the two agree.

The web page is a single file without dependencies. It can also be hosted on any
HTTPS server, for example GitHub Pages. The page is available in English, German and Polish. It follows the browser language and remembers your choice. To add a language, extend `TRANSLATIONS` and the selector in [`web/know-your-blue-tool.html`](../web/know-your-blue-tool.html); the tests report missing keys.

## Python library

Requires Python 3.10 or newer and [Poetry](https://python-poetry.org/).

```bash
poetry install                       # to work on this project
poetry run python examples/scan.py
poetry add path/to/know-your-blue-tool         # to use the library in another project
```

```python
import asyncio

from know_your_blue_tool import GcyDevice, Charger, ChargingMode, scan


async def main() -> None:
    devices = await scan(duration=8.0)
    async with GcyDevice(devices[0].ble_device) as device:
        print(await device.model())

        charger = Charger(device, slot=1)
        print(await charger.snapshot())
        await charger.set_charging_mode(ChargingMode.LONG_LIFE)


asyncio.run(main())
```

Lower level access uses the names of the command table in
[`commands.py`](../src/know_your_blue_tool/commands.py):

```python
await device.read("serial_number")
await device.write("charge_complete_tone", False, slot=1)
await device.write("motor_lock", True, confirm=True)  # dangerous commands
```

Errors derive from `BlueToolError`. A `CommandTimeoutError` usually means that
the device does not support the command. Enable `DEBUG` logging to see all
frames. See [`examples/`](../examples) for complete scripts.

### Tools speaking STP

Newer modules use another protocol. A scan tells which class to use:

```python
from know_your_blue_tool import PanelBrightness, StpDevice, scan

found = (await scan(duration=8.0))[0]
if found.advertisement.protocol == "stp":  # otherwise GcyDevice
    async with StpDevice(found.ble_device) as tool:
        print(await tool.read("speed_rpm"))
        await tool.write("ui_brightness", PanelBrightness(automatic=False, level=60))
        await tool.write("ui_afterglow", 15)  # seconds
        print(await tool.read("statistics"))
        # Speed settings need authorization: press a button on the tool.
        token = await tool.authorize(confirm=True)  # later: tool.authorize(token)
        await tool.write("speed_level_count", 5, confirm=True)
```

`STP_VALUES` lists what can be read; see [`examples/tool.py`](../examples/tool.py).

## What was verified

The protocols were worked out by reverse engineering and by observing real
devices.

| Device | Works | Not verified |
| --- | --- | --- |
| GAL 18V-160 C charger (GCY) | identification; slot state; inserted battery, charge, temperature, health; charging mode and charge complete tone (also changed) | changing the default mode, error values. With a battery inserted about every second request got lost, so reads are repeated |
| GSR 18V-85 C drill (GCY) | readings and settings in the web page, motor lock, factory reset | PIN unlock |
| GKT 18V-52 GC saw (STP) | readings, panel light, authorization (kept across restarts), speed levels and speeds, factory reset, statistics. It has no work light, although it answers requests for one (with two different values, so it is not offered) | soft start |
| GBH 18V-34 CF rotary hammer (STP) | favourite mode (read and written), statistics, diagnostics | |
| GWS angle grinders (STP) | readings, speed levels and speeds, statistics, diagnostics | |
| Other devices | | untested |

Handle motor lock, PIN unlock and factory reset with care; on other devices they are
untested. Connecting several
devices to the web page at once works; an idle one may drop its connection. The
model name of STP tools is decoded from data seen on real tools but was only
shown with a simulated one so far.

Usage statistics are the least certain part:

| Statistic | Status |
| --- | --- |
| Runtime, switch-on count, load ranges, run durations, powered time | confirmed |
| Overload, restart protection, KickBack and Drop Control counters | confirmed or consistent with how the tool was used |
| Time by mode (rotary hammer), time in eco mode (saw) | confirmed |
| Shutdown counters and the heat related power reductions | inferred, not confirmed |

Not implemented: adaptive speed control, KickBack settings outside the favourite
mode, impact and precision control of other tools, and a few other functions of
the official application. The oldest module generation, measuring tools and
floodlights are not supported.

## Protocol

### GCY

GATT characteristic `02a6c0b1-0451-4000-b000-fb3210111989`: requests are
written without response, replies arrive as notifications.

```
| service | header | object id (2 bytes) | payload |
header = message type << 5 | (payload length + 2)
message type: 1 read, 2 write, 3 write with reply
```

Per-slot charger objects start their payload with the slot number.

| Service | Meaning |
| --- | --- |
| `0x12` | identification, tool settings |
| `0x13` | LED |
| `0x14` | usage statistics |
| `0x18` | charger |

For example `18 22 00 67` asks for the state of charge, and
`18 64 00 3a 01 03` selects the long life mode in slot 1.

Devices advertise company identifier `0x02A6`. The last byte of that field holds
flags (`0x01` coin cell low, `0x02` locked). The product number arrives only in
some packets.

The characteristic offers only writes without response and frames get lost now
and then, so requests have to be repeated. Devices stay silent when asked for an
object they do not support.

### STP

GATT characteristic `02a6c0a1-0451-4000-b000-fb3210111989`, again written without
response with replies as notifications.

```
| transport | control | payload length | service | payload |
transport: 0x04, plus 0x20 when there is a payload
control:   message type << 3 | bit 6 of the message id
           message type: 0 event, 1 request, 2 response, 3 error
service:   (message id & 0x3F) << 2 | access (0 read, 1 write, 2 execute, 3 notify)
payload:   protobuf (version 2) message
```

A refusal has bit 0x04 set in the control byte and a status byte before the
service byte: `0x02` not permitted, `0x0f` not possible.

Protected settings are accepted after registering a random token, which has to be
confirmed with a button of the tool within ten seconds. Later connections only
present the token. The official application also asks for a button press after
changing speeds, so a reply to that write may take up to ten seconds. A factory
reset, also possible on the tool, removes the registration.

Changing the number of speed levels makes the tool pick new speeds; going back to
the previous number restored the previous (default) speeds.

Messages 118, 119 and 123 hold several settings; the request names one with
fields 1 to 3, which the reply repeats. The favourite mode of a rotary hammer is
mode 4: performance in percent and ramp-up in 10 ms (119), KickBack Control on
and "earlier" (123), soft start when idling (118). Message 89 holds the six bytes
of the product number, followed by the serial number.

Usage counters (message 108), times in steps of 100 ms. Two 16 bit halves are
written as low / high.

| Address | Meaning |
| --- | --- |
| 80 | motor runtime |
| 81 | time the electronics were on |
| 87 | times switched on |
| 107 to 112 | runs by duration, shortest first. Seen: about 1 s in 107, 2 to 4 s in 108, 5 to 10 s in 109, 20 s in 110, 40 s in 111, 45 s or longer in 112 |
| 125 to 132 | time per input power range, lowest first |
| 133 to 135 | shutdowns: hot battery or electronics, hot motor, unknown |
| 137, 138 | power reductions: hot battery or electronics, overload |
| 139 | KickBack / Drop Control activations |
| 140 | restart protection activations |
| 148 to 153 | motor speeds of the speed levels; divided by the tool speeds: 3.05 on a GKT 18V-52 GC, 2.15 on GWS grinders |
| 158, 159 | motor time without and with eco mode |
| 160 to 162 | motor time in the modes auto, favourite and soft (GBH 18V-34 CF) |

Seen but not understood: on a GBH 18V-34 CF, 82 + 83 also add up to the runtime
and 88 + 89 to the switch-on count; 174 follows the runtime; 146 and 147 are not
counters but state (favourite mode settings, selected mode).

After subscribing, the tool asks who connected (`04 09 ac`) and expects
`24 11 02 ac 30 02`; without it the link is dropped.

| Message | Id | Fields |
| --- | --- | --- |
| soft start | 76 | 6 on |
| identifier | 88 | 6 bytes |
| tool status (event) | 82 | 6 motor, 7 battery, 8 tool event codes; 4 means fine |
| tool information | 84 | 6 battery percentage |
| speed per level | 93 | 6 revolutions per minute divided by ten, repeated |
| number of speed levels | 94 | 6 |
| versions | 97 | 6 software, 7 hardware, 8 bootloader |
| panel brightness | 105 | 6 mode (0 automatic, 1 manual), 7 percent |
| panel afterglow | 106 | 6 seconds |
| greeting | 107 | 6 kind of client (2: application) |
| access token (execute) | 113 | 1 command (1 present, 2 register), 2 verdict (1 granted), 6 token |
| permission | 120 | 6 access level (1: protected settings may be changed) |
| usage counters | 108 | 6 addresses asked for (in the request), 7 values |
| command (execute) | 110 | 1 command (1: factory reset) |
| work light brightness | 121 | 6 on, 7 percent |
| work light afterglow | 122 | 6 seconds |

The advertisement of these modules holds, after the company identifier: module
generation, battery level (bit 7: coin cell low), flags (`0x08` locked), the
product number in six bytes and the serial number.

The module also offers a firmware update service, which this project never
touches.
