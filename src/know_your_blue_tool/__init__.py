"""Unofficial library for Bosch Professional chargers and power tools with Bluetooth."""

from .advertisement import Advertisement, parse_advertisement
from .charger import Charger, SlotSnapshot
from .codecs import HealthStatus, InsertedBattery, LightSetting, ProductionDate
from .commands import COMMANDS, Command, Service, SlotValue
from .device import GcyDevice
from .enums import ChargingMode, SlotError, SlotState, ToolStatus
from .exceptions import (
    AmbiguousReplyError,
    BlueToolError,
    CommandTimeoutError,
    ConfirmationRequiredError,
    DisconnectedError,
    NotAuthorizedError,
    NotSupportedError,
    ProtocolError,
    RequestRejectedError,
    WriteVerificationError,
)
from .models import Model, all_models, find_model
from .protocol import Frame
from .scanner import DiscoveredDevice, scan
from .stp import StpFrame
from .stp_device import (
    FAVORITE_CHOICES,
    STP_VALUES,
    KickBackSetting,
    PanelBrightness,
    PrecisionSetting,
    StpDevice,
    ToolEvents,
    Versions,
)
from .stp_statistics import ToolStatistics

__version__ = "0.1.0"

__all__ = [
    "COMMANDS",
    "FAVORITE_CHOICES",
    "STP_VALUES",
    "Advertisement",
    "AmbiguousReplyError",
    "BlueToolError",
    "Charger",
    "ChargingMode",
    "Command",
    "CommandTimeoutError",
    "ConfirmationRequiredError",
    "DisconnectedError",
    "DiscoveredDevice",
    "Frame",
    "GcyDevice",
    "HealthStatus",
    "InsertedBattery",
    "KickBackSetting",
    "LightSetting",
    "Model",
    "NotAuthorizedError",
    "NotSupportedError",
    "PanelBrightness",
    "PrecisionSetting",
    "ProductionDate",
    "ProtocolError",
    "RequestRejectedError",
    "Service",
    "SlotError",
    "SlotSnapshot",
    "SlotState",
    "SlotValue",
    "StpDevice",
    "StpFrame",
    "ToolEvents",
    "ToolStatistics",
    "ToolStatus",
    "Versions",
    "WriteVerificationError",
    "all_models",
    "find_model",
    "parse_advertisement",
    "scan",
]
