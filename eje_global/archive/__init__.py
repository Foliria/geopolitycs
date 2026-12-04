"""Capa de archivo acumulativo inmutable (JSON en Git) e índice relacional SQLite+FTS5."""

from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore

__all__ = ["ArchiveStore", "SQLiteArchiveIndex"]
