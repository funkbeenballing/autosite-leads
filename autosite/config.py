"""Settings from environment variables, with an optional .env file.

The app is often started from a desktop shortcut or a .bat file whose
working directory is not the project folder. So when the current folder has
no .env, the project root (the folder holding pyproject.toml) is used
instead, both for .env and for relative database paths.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def base_dir(cwd: Path | None = None, root: Path | None = None) -> Path:
    """Folder that .env and relative paths are resolved against.

    The current folder wins when it has a .env (the old behaviour); otherwise
    the project root, if this is a source checkout; otherwise the current
    folder.
    """
    cwd = Path.cwd() if cwd is None else cwd
    root = PROJECT_ROOT if root is None else root
    if (cwd / ".env").is_file():
        return cwd
    if (root / "pyproject.toml").is_file():
        return root
    return cwd


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE lines into os.environ without overriding existing values."""
    if path is None:
        path = base_dir() / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def resolve_path(value: str | os.PathLike, base: Path | None = None) -> Path:
    """Expand ~ and make a relative path absolute against base_dir()."""
    p = Path(value).expanduser()
    if p.is_absolute():
        return p
    return (base_dir() if base is None else base) / p


@dataclass(frozen=True)
class Settings:
    api_key: str
    db_path: Path
    daily_limit: int
    monthly_limit: int

    @classmethod
    def from_env(cls) -> "Settings":
        base = base_dir()
        load_dotenv(base / ".env")
        return cls(
            api_key=os.environ.get("GOOGLE_PLACES_API_KEY", "").strip(),
            db_path=resolve_path(os.environ.get("AUTOSITE_DB", "data/leads.db"), base),
            daily_limit=int(os.environ.get("PLACES_DAILY_LIMIT", "32")),
            monthly_limit=int(os.environ.get("PLACES_MONTHLY_LIMIT", "900")),
        )
