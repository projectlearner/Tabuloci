import threading
import time
from collections.abc import Callable
from pathlib import Path
from src.core.llm_client import LLMClient
from src.core.parser import parse_file
from src.storage.state_db import StateDB
from src.storage.vector_store import VectorStore

SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}
WARN_FILE_COUNT = 50
WARN_TOTAL_MB = 200.0

VISION_PROMPT_ZH = "請精簡客觀地條列描述這張講義頁面中的圖表、流程、座標軸與關鍵文字數據，不要任何寒暄或猜測，使用繁體中文回答。"
VISION_PROMPT_EN = "Concisely and objectively summarize the charts, diagrams, axes, and key text/data shown on this lecture page. No greeting or speculation."


def _iter_valid_files(folder: Path) -> list[Path]:
    files: list[Path] = []
    if not folder.is_dir():
        return files
    for item in folder.rglob("*"):
        if not item.is_file():
            continue
        if any(
            part.startswith(".") or part.endswith("_assets")
            for part in item.relative_to(folder).parts
        ):
            continue
        if item.suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append(item)
    return files


class SyncManager:
    def __init__(
        self,
        db: StateDB,
        store: VectorStore,
        llm: LLMClient,
        enable_pdf_vision: bool = False,
        language: str = "zh_TW",
    ) -> None:
        self.db = db
        self.store = store
        self.llm = llm
        self.enable_pdf_vision = enable_pdf_vision
        self.language = language

    def _build_vision_fn(self) -> Callable[[str], str] | None:
        if not self.enable_pdf_vision:
            return None
        prompt = VISION_PROMPT_EN if self.language == "en_US" else VISION_PROMPT_ZH

        def _describe(data_url: str) -> str:
            res = self.llm.describe_image(data_url, prompt)
            time.sleep(0.4)
            return res

        return _describe

    def scan_diff(self, folder_paths: list[str]) -> dict:
        added: list[tuple[str, Path]] = []
        modified: list[tuple[str, Path]] = []
        deleted: list[str] = []
        missing_folders: list[str] = []
        total_files = 0
        total_bytes = 0

        for raw_folder in dict.fromkeys(folder_paths):
            folder = Path(raw_folder).resolve()
            folder_id = str(folder)
            if not folder.is_dir():
                missing_folders.append(folder_id)
                continue

            db_files = self.db.get_indexed_files_by_folder(folder_id)
            disk_files = _iter_valid_files(folder)
            seen_paths: set[str] = set()

            for file_path in disk_files:
                resolved = str(file_path.resolve())
                seen_paths.add(resolved)
                stat = file_path.stat()
                total_files += 1
                total_bytes += stat.st_size

                if resolved not in db_files:
                    added.append((folder_id, file_path))
                else:
                    rec = db_files[resolved]
                    mtime_changed = abs(stat.st_mtime - float(rec["mtime"])) > 0.01
                    model_changed = str(rec.get("embed_model", "")) != self.llm.embed_model
                    needs_vision_upgrade = (
                        self.enable_pdf_vision
                        and file_path.suffix.lower() == ".pdf"
                        and rec["status"] in {"ok", "skipped_no_text"}
                    )
                    if mtime_changed or model_changed or needs_vision_upgrade:
                        modified.append((folder_id, file_path))

            for old_path in db_files:
                if old_path not in seen_paths:
                    deleted.append(old_path)

        total_mb = round(total_bytes / (1024 * 1024), 2)
        return {
            "added": added,
            "modified": modified,
            "deleted": deleted,
            "missing_folders": missing_folders,
            "total_files": total_files,
            "total_mb": total_mb,
            "needs_warning": total_files > WARN_FILE_COUNT or total_mb > WARN_TOTAL_MB,
            "has_changes": bool(added or modified or deleted),
        }

    def sync_folders(
        self,
        folder_paths: list[str],
        progress_cb: Callable[[int, int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict:
        diff = self.scan_diff(folder_paths)
        deleted_count = 0
        synced_count = 0
        skipped_count = 0
        errors: list[dict[str, str]] = []
        vision_fn = self._build_vision_fn()

        for old_path in diff["deleted"]:
            if cancel_event and cancel_event.is_set():
                return {
                    "synced": synced_count,
                    "skipped": skipped_count,
                    "deleted": deleted_count,
                    "errors": errors,
                    "cancelled": True,
                }
            self.store.delete_by_file(old_path)
            self.db.delete_indexed_file(old_path)
            deleted_count += 1

        pending: list[tuple[str, Path]] = diff["added"] + diff["modified"]
        total_pending = len(pending)

        for idx, (folder_id, file_path) in enumerate(pending, start=1):
            if cancel_event and cancel_event.is_set():
                return {
                    "synced": synced_count,
                    "skipped": skipped_count,
                    "deleted": deleted_count,
                    "errors": errors,
                    "cancelled": True,
                }

            if progress_cb:
                progress_cb(idx, total_pending, file_path.name)

            try:
                mtime = file_path.stat().st_mtime
                chunks, status = parse_file(
                    file_path, folder_id=folder_id, vision_fn=vision_fn
                )
                self.store.delete_by_file(file_path)

                file_type = "pdf" if file_path.suffix.lower() == ".pdf" else "note"
                if chunks:
                    embeddings = self.llm.get_embeddings([c["text"] for c in chunks])
                    self.store.upsert_file_chunks(file_path, chunks, embeddings)
                    synced_count += 1
                else:
                    skipped_count += 1

                self.db.upsert_indexed_file(
                    file_path=file_path,
                    folder_id=folder_id,
                    file_type=file_type,
                    mtime=mtime,
                    status=status,
                    embed_model=self.llm.embed_model,
                )
            except Exception as e:
                errors.append({"file": file_path.name, "error": str(e)})

        return {
            "synced": synced_count,
            "skipped": skipped_count,
            "deleted": deleted_count,
            "errors": errors,
            "cancelled": False,
        }