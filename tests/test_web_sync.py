"""The page repeats the command table, make sure both agree."""

from __future__ import annotations

import re

from conftest import ROOT

from know_your_blue_tool.commands import COMMANDS

ENTRY = re.compile(r"^    (\w+): command\((\w+), 0x([0-9a-f]{4}),(.*)$", re.MULTILINE)
SERVICES = {"MCU": 0x12, "LED": 0x13, "LOGGING": 0x14, "CHARGER": 0x18}


def test_command_tables_match() -> None:
    html = (ROOT / "web" / "know-your-blue-tool.html").read_text("utf-8")
    page = {
        name: (SERVICES[service], int(object_id, 16), "perSlot" in rest, "dangerous" in rest)
        for name, service, object_id, rest in ENTRY.findall(html)
    }
    library = {
        name: (int(c.service), c.object_id, c.per_slot, c.dangerous) for name, c in COMMANDS.items()
    }
    assert page == library
