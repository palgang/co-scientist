"""Workspace: the SQLite database and the model configuration used by the CLI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from co_scientist.config import AppConfig, load_config
from co_scientist.memory.sqlite_store import SQLiteMemory

DB_NAME = "co-scientist.db"


@dataclass
class Workspace:
    path: Path
    memory: SQLiteMemory
    config: AppConfig

    @classmethod
    def open(cls, path: Path, config_path: Path | None = None) -> Workspace:
        config = load_config(config_path)
        memory = SQLiteMemory(path / DB_NAME)
        return cls(path=path, memory=memory, config=config)

    def close(self) -> None:
        self.memory.close()
