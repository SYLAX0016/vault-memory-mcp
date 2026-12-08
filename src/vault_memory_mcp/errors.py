"""Structured error types and error codes for vault-memory-mcp."""

from __future__ import annotations

from typing import Any

ERR_INVALID_PATH = "ERR_INVALID_PATH"
ERR_NOT_FOUND = "ERR_NOT_FOUND"
ERR_INVALID_INPUT = "ERR_INVALID_INPUT"
ERR_POTENTIAL_DUPLICATE = "ERR_POTENTIAL_DUPLICATE"
ERR_CONFLICT = "ERR_CONFLICT"


class VaultMemoryError(Exception):
    """Base structured exception raised by vault, index, and store operations."""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.details: dict[str, Any] = dict(details) if details is not None else {}
        super().__init__(f"{self.code}: {self.message}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the error into the MCP/CLI structured error envelope."""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            }
        }
