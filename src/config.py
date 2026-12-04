import json
import sys
from pathlib import Path
from typing import Any
from platformdirs import user_data_dir

APP_NAME = "Tabuloci"


def get_data_dir() -> Path:
    path = Path(user_data_dir(APP_NAME, appauthor=False))
    path.mkdir(parents=True, exist_ok=True)
    return path


DEFAULT_CONFIG: dict[str, Any] = {
    "language": "zh_TW",
    "provider": "gemini",
    "chat_model": "gemini-3.5-flash-lite",
    "embed_model": "gemini-embedding-001",
    "base_url": "",
    "notes_dir": str(get_data_dir() / "MyStudyNotes"),
    "enable_pdf_vision": False,"has_seen_tour": False,
}


def get_config_path() -> Path:
    return get_data_dir() / "config.json"


def get_db_path() -> Path:
    return get_data_dir() / "state.db"


def get_chroma_dir() -> Path:
    path = get_data_dir() / "chroma_db"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _ensure_notes_dir(candidate: Path) -> Path:
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate
    except OSError:
        fallback = get_data_dir() / "MyStudyNotes"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def load_config() -> dict[str, Any]:
    cfg_path = get_config_path()
    config = DEFAULT_CONFIG.copy()
    if cfg_path.is_file():
        try:
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                config.update(saved)
        except Exception:
            pass
    config["notes_dir"] = str(_ensure_notes_dir(Path(config["notes_dir"])))
    return config


def save_config(data: dict[str, Any]) -> dict[str, Any]:
    config = load_config()
    config.update(data)
    config["notes_dir"] = str(_ensure_notes_dir(Path(config["notes_dir"])))
    get_config_path().write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return config


def get_notes_dir() -> Path:
    return Path(load_config()["notes_dir"])


def get_resource_path(relative_path: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative_path
    return Path(__file__).resolve().parent.parent / relative_path