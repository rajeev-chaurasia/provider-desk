from __future__ import annotations

from typing import Any


class DeskError(Exception):
    code = "error"

    def as_dict(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, "message": str(self)}


class Invalid(DeskError):
    code = "invalid"


class NotFound(DeskError):
    code = "not_found"


class Conflict(DeskError):
    """The same idempotency key was sent with a different request."""

    code = "conflict"


class Denied(DeskError):
    """A guard refused the action; nothing was written."""

    code = "denied"

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason

    def as_dict(self) -> dict[str, Any]:
        return {**super().as_dict(), "reason": self.reason}


class NeedsApproval(Denied):
    code = "needs_approval"

    def __init__(self, message: str) -> None:
        super().__init__("approval", message)
