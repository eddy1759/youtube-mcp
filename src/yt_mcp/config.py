"""Process-independent runtime configuration."""
import os
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_dir


@dataclass(frozen=True)
class Settings:
    data_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        override = os.environ.get("YT_MCP_DATA_DIR")
        root = Path(override).expanduser() if override else Path(user_data_dir("youtube-mcp"))
        if not root.is_absolute():
            raise ValueError("YT_MCP_DATA_DIR must be an absolute path")
        return cls(root.resolve())

    @property
    def database_path(self) -> Path:
        return self.data_dir / "state.sqlite3"

    @property
    def workspace(self) -> Path:
        return self.data_dir / "workspace"

    def prepare(self) -> None:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
