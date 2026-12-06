"""Exception hierarchy of the library."""

from __future__ import annotations


class BlueToolError(Exception):
    """Base class of every error raised by this library."""


class ProtocolError(BlueToolError):
    """A frame or payload does not match the expected format."""


class CommandTimeoutError(BlueToolError):
    """The device did not answer in time. It may not support the command."""


class DisconnectedError(BlueToolError):
    """The connection is not open or was lost."""


class NotSupportedError(BlueToolError):
    """The command does not support the requested operation."""


class ConfirmationRequiredError(BlueToolError):
    """A dangerous operation was requested without ``confirm=True``."""


class WriteVerificationError(BlueToolError):
    """Reading back a written value returned something else."""

    def __init__(self, command: str, expected: object, actual: object) -> None:
        super().__init__(f"{command}: wrote {expected!r} but the device reports {actual!r}")
        self.expected = expected
        self.actual = actual


class RequestRejectedError(BlueToolError):
    """The device answered a request with a failure.

    ``status`` 0x02 means that this client is not permitted to do it, 0x0f that
    the device cannot do it.
    """

    def __init__(self, message_id: int, status: int | None, access: int | None = None) -> None:
        detail = "" if status is None else f" with status {status:#04x}"
        if status == 0x02:
            detail += " (not permitted)"
        super().__init__(f"message {message_id} was rejected{detail}")
        self.message_id = message_id
        self.status = status
        self.access = access


class AmbiguousReplyError(BlueToolError):
    """Different answers arrived to one request and cannot be told apart."""


class NotAuthorizedError(BlueToolError):
    """The tool did not grant access, usually because no button was pressed in time."""
