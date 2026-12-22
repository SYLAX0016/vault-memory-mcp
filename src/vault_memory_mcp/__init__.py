"""vault-memory-mcp: Local-first Markdown persistent memory with SQLite FTS5 indexing."""

__version__ = "0.1.4"

from vault_memory_mcp.consolidation import MemoryStore
from vault_memory_mcp.errors import (
    ERR_CONFLICT,
    ERR_INVALID_INPUT,
    ERR_INVALID_PATH,
    ERR_NOT_FOUND,
    ERR_POTENTIAL_DUPLICATE,
    VaultMemoryError,
)

__all__ = [
    "ERR_CONFLICT",
    "ERR_INVALID_INPUT",
    "ERR_INVALID_PATH",
    "ERR_NOT_FOUND",
    "ERR_POTENTIAL_DUPLICATE",
    "MemoryStore",
    "VaultMemoryError",
    "__version__",
]
