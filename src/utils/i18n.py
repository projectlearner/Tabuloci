import json
from src.config import get_resource_path


def load_translations(lang: str) -> dict[str, str]:
    locales_dir = get_resource_path("locales")
    fallback_path = locales_dir / "zh_TW.json"
    target_path = locales_dir / f"{lang}.json"

    data: dict[str, str] = {}
    if fallback_path.is_file():
        data.update(json.loads(fallback_path.read_text(encoding="utf-8")))
    if target_path.is_file() and target_path != fallback_path:
        data.update(json.loads(target_path.read_text(encoding="utf-8")))
    return data