import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any
import webview
from src.config import get_chroma_dir, get_db_path, load_config, save_config
from src.core.llm_client import LLMClient
from src.core.note_manager import NoteManager
from src.core.rag_engine import RAGEngine
from src.core.sync_manager import SyncManager
from src.storage.secret_manager import get_api_key, set_api_key
from src.storage.state_db import StateDB
from src.storage.vector_store import VectorStore, collection_name_for_model
from src.utils.asset_server import AssetServer
from src.utils.i18n import load_translations


def _find_windows_pdf_browser() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
        ) as key:
            prog_id, _ = winreg.QueryValueEx(key, "ProgId")
        with winreg.OpenKey(
            winreg.HKEY_CLASSES_ROOT,
            rf"{prog_id}\shell\open\command",
        ) as cmd_key:
            cmd, _ = winreg.QueryValueEx(cmd_key, "")
        parts = shlex.split(str(cmd), posix=False)
        exe = parts[0].strip('"')
        if Path(exe).is_file() and "msedge" not in exe.lower():
            return exe
    except Exception:
        pass

    local_app = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")

    candidates = [
        shutil.which("brave"),
        rf"{program_files}\BraveSoftware\Brave-Browser\Application\brave.exe",
        rf"{program_files_x86}\BraveSoftware\Brave-Browser\Application\brave.exe",
        shutil.which("chrome"),
        rf"{program_files}\Google\Chrome\Application\chrome.exe",
        rf"{program_files_x86}\Google\Chrome\Application\chrome.exe",
        shutil.which("firefox"),
        rf"{program_files}\Mozilla Firefox\firefox.exe",
        rf"{program_files_x86}\Mozilla Firefox\firefox.exe",
        shutil.which("opera"),
        rf"{local_app}\Programs\Opera\opera.exe" if local_app else None,
        rf"{program_files}\Opera\opera.exe",
        shutil.which("msedge"),
        rf"{program_files_x86}\Microsoft\Edge\Application\msedge.exe",
        rf"{program_files}\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def _open_pdf_macos(uri: str, fallback_path: Path) -> bool:
    mac_apps = [
        ("/Applications/Brave Browser.app", "Brave Browser"),
        ("/Applications/Google Chrome.app", "Google Chrome"),
        ("/Applications/Firefox.app", "Firefox"),
        ("/Applications/Opera.app", "Opera"),
        ("/Applications/Safari.app", "Safari"),
    ]
    for app_path, app_name in mac_apps:
        if Path(app_path).exists():
            subprocess.Popen(["open", "-a", app_name, uri])
            return True
    subprocess.Popen(["open", str(fallback_path)])
    return True


class ApiBridge:
    def __init__(self, asset_server: AssetServer) -> None:
        self._asset_server = asset_server
        self._window: webview.Window | None = None
        self._cfg = load_config()
        self._db = StateDB(get_db_path())
        self._notes = NoteManager(self._db, self._cfg["notes_dir"])
        self._notes.ensure_welcome_note()
        self._cancel_event = threading.Event()
        self._sync_running = False
        self._rag_running = False
        self._allow_close = False
        self._reload_ai_clients()

    def attach_window(self, window: webview.Window) -> None:
        self._window = window

    def _reload_ai_clients(self) -> None:
        provider = self._cfg.get("provider", "gemini")
        embed_model = self._cfg.get("embed_model", "gemini-embedding-001")
        lang = str(self._cfg.get("language", "zh_TW"))
        api_key = get_api_key(provider)
        self._store = VectorStore(
            get_chroma_dir(),
            collection_name=collection_name_for_model(embed_model),
        )
        self._llm = LLMClient(
            provider=provider,
            chat_model=self._cfg.get("chat_model", "gemini-3.5-flash-lite"),
            embed_model=embed_model,
            api_key=api_key,
            base_url=self._cfg.get("base_url") or None,
        )
        self._rag = RAGEngine(self._llm, self._store, language=lang)
        self._sync = SyncManager(
            self._db,
            self._store,
            self._llm,
            enable_pdf_vision=bool(self._cfg.get("enable_pdf_vision", False)),
            language=lang,
        )

    def _push_js(self, fn_name: str, payload: Any) -> None:
        if self._window is not None:
            data = json.dumps(payload, ensure_ascii=False)
            self._window.evaluate_js(f"window.{fn_name} && window.{fn_name}({data})")

    def check_ollama(self) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(
                "http://localhost:11434/api/tags", timeout=1.5
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = [m["name"] for m in data.get("models", []) if "name" in m]
                return {"running": True, "models": models}
        except Exception:
            return {"running": False, "models": []}

    def get_initial_state(self) -> dict[str, Any]:
        self._cfg = load_config()
        provider = self._cfg.get("provider", "gemini")
        has_key = bool(get_api_key(provider))
        ollama_status = self.check_ollama()
        needs_onboarding = (
            not ollama_status["running"] if provider == "ollama" else not has_key
        )
        notes = self._db.list_notes()
        active_id = int(notes[0]["id"]) if notes else self._notes.ensure_welcome_note()

        return {
            "config": self._cfg,
            "translations": load_translations(self._cfg.get("language", "zh_TW")),
            "has_api_key": has_key,
            "ollama_status": ollama_status,
            "needs_onboarding": needs_onboarding,
            "notes": notes,
            "shared_folders": self._db.list_shared_folders(),
            "active_bundle": self.get_note_bundle(active_id),
            "asset_base_url": self._asset_server.base_url,
        }

    def get_note_bundle(self, note_id: int) -> dict[str, Any]:
        note = self._notes.read_note(note_id)
        folders = self._db.get_note_folders(note_id)
        history = self._db.get_chat_history(note_id, limit=20)
        sync_status = self.check_sync_status(note_id)
        return {
            "note": note,
            "folders": folders,
            "history": history,
            "sync_status": sync_status,
        }

    def create_note(self, title: str) -> dict[str, Any]:
        note_id = self._notes.create_note(title)
        return {
            "notes": self._db.list_notes(),
            "active_bundle": self.get_note_bundle(note_id),
        }

    def save_note(self, note_id: int, content: str, title: str) -> dict[str, Any]:
        updated = self._notes.save_note(note_id, content, title)
        return {
            "note": updated,
            "notes": self._db.list_notes(),
            "sync_status": self.check_sync_status(note_id),
        }

    def delete_note(self, note_id: int) -> dict[str, Any]:
        self._notes.delete_note(note_id, delete_files=True)
        notes = self._db.list_notes()
        active_id = int(notes[0]["id"]) if notes else self._notes.ensure_welcome_note()
        return {
            "notes": self._db.list_notes(),
            "active_bundle": self.get_note_bundle(active_id),
        }

    def save_pasted_image(
        self, note_id: int, data_url: str, ext: str = "png"
    ) -> dict[str, str]:
        res = self._notes.save_pasted_image(note_id, data_url, ext)
        return {
            "relative_path": res["relative_path"],
            "url": f"{self._asset_server.base_url}/{res['relative_path']}",
        }

    def _pick_folder_dialog(self) -> str | None:
        if self._window is None:
            return None
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else str(result)

    def add_shared_folder(self) -> dict[str, Any]:
        folder = self._pick_folder_dialog()
        if folder:
            self._db.add_folder(folder, is_shared=True)
        return {"shared_folders": self._db.list_shared_folders()}

    def remove_shared_folder(self, folder_id: int) -> dict[str, Any]:
        self._db.remove_folder(folder_id)
        return {"shared_folders": self._db.list_shared_folders()}

    def bind_note_folder(self, note_id: int) -> dict[str, Any]:
        folder = self._pick_folder_dialog()
        if folder:
            self._db.bind_folder_to_note(note_id, folder)
        return {
            "folders": self._db.get_note_folders(note_id),
            "sync_status": self.check_sync_status(note_id),
        }

    def unbind_note_folder(self, note_id: int, folder_id: int) -> dict[str, Any]:
        self._db.unbind_folder_from_note(note_id, folder_id)
        return {
            "folders": self._db.get_note_folders(note_id),
            "sync_status": self.check_sync_status(note_id),
        }

    def pick_notes_dir(self) -> str | None:
        return self._pick_folder_dialog()

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        provider = str(payload.get("provider", "gemini"))
        api_key = payload.get("api_key")
        if api_key is not None and str(api_key).strip():
            set_api_key(provider, str(api_key))

        new_cfg = save_config(
            {
                "language": payload.get("language", self._cfg["language"]),
                "provider": provider,
                "chat_model": payload.get("chat_model", self._cfg["chat_model"]),
                "embed_model": payload.get("embed_model", self._cfg["embed_model"]),
                "base_url": payload.get("base_url", ""),
                "notes_dir": payload.get("notes_dir", self._cfg["notes_dir"]),
                "enable_pdf_vision": bool(
                    payload.get(
                        "enable_pdf_vision",
                        self._cfg.get("enable_pdf_vision", False),
                    )
                ),
            }
        )
        self._cfg = new_cfg
        self._notes = NoteManager(self._db, self._cfg["notes_dir"])
        self._asset_server.set_root(self._cfg["notes_dir"])
        self._reload_ai_clients()

        return {
            "config": self._cfg,
            "translations": load_translations(self._cfg["language"]),
            "has_api_key": bool(get_api_key(provider)),
            "ollama_status": self.check_ollama(),
        }

    def check_sync_status(self, note_id: int) -> dict[str, Any]:
        folders = self._db.get_allowed_folder_paths(note_id)
        if not folders:
            return {
                "has_folders": False,
                "has_changes": False,
                "pending_count": 0,
                "total_files": 0,
                "total_mb": 0,
                "needs_warning": False,
            }
        diff = self._sync.scan_diff(folders)
        pending_count = len(diff["added"]) + len(diff["modified"]) + len(diff["deleted"])
        return {
            "has_folders": True,
            "has_changes": diff["has_changes"],
            "pending_count": pending_count,
            "total_files": diff["total_files"],
            "total_mb": diff["total_mb"],
            "needs_warning": diff["needs_warning"],
        }

    def start_sync(self, note_id: int) -> dict[str, Any]:
        if self._sync_running:
            return {"started": False, "error": "sync_already_running"}
        if not self._llm.is_configured():
            return {"started": False, "error": "missing_api_key"}

        folders = self._db.get_allowed_folder_paths(note_id)
        if not folders:
            return {"started": False, "error": "no_folders_bound"}

        self._cancel_event.clear()
        self._sync_running = True

        def _worker() -> None:
            try:
                def _on_progress(current: int, total: int, name: str) -> None:
                    self._push_js(
                        "__onSyncProgress",
                        {"current": current, "total": total, "name": name},
                    )

                result = self._sync.sync_folders(
                    folders,
                    progress_cb=_on_progress,
                    cancel_event=self._cancel_event,
                )
                self._push_js(
                    "__onSyncComplete",
                    {**result, "sync_status": self.check_sync_status(note_id)},
                )
            except Exception as e:
                self._push_js(
                    "__onSyncComplete",
                    {
                        "synced": 0,
                        "skipped": 0,
                        "deleted": 0,
                        "errors": [{"file": "sync", "error": str(e)}],
                        "cancelled": False,
                        "sync_status": self.check_sync_status(note_id),
                    },
                )
            finally:
                self._sync_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True}

    def cancel_sync(self) -> None:
        self._cancel_event.set()

    def list_indexed_files(self, note_id: int) -> list[dict[str, str]]:
        folders = self._db.get_allowed_folder_paths(note_id)
        current_embed = self._cfg.get("embed_model", "gemini-embedding-001")
        items: list[dict[str, str]] = []
        seen: set[str] = set()
        for folder in folders:
            files = self._db.get_indexed_files_by_folder(folder)
            for fpath, info in files.items():
                if (
                    info.get("status") in {"ok", "ok_vision"}
                    and str(info.get("embed_model", "")) == current_embed
                    and fpath not in seen
                ):
                    seen.add(fpath)
                    items.append(
                        {
                            "file_path": fpath,
                            "name": Path(fpath).name,
                            "file_type": str(info.get("file_type", "pdf")),
                        }
                    )
        return sorted(items, key=lambda x: x["name"].lower())

    def ask_question(
        self,
        note_id: int,
        question: str,
        file_type: str | None = None,
        image_data_url: str | None = None,
    ) -> dict[str, Any]:
        if self._rag_running:
            return {"started": False, "error": "rag_busy"}
        if not self._llm.is_configured():
            return {"started": False, "error": "missing_api_key"}

        folders = self._db.get_allowed_folder_paths(note_id)
        if not folders and not image_data_url:
            return {"started": False, "error": "no_folders_bound"}

        raw_history = self._db.get_chat_history(note_id, limit=6)
        history = [
            {"role": str(h["role"]), "content": str(h["content"])} for h in raw_history
        ]
        img_tag = "[Image]" if self._cfg.get("language") == "en_US" else "[圖片]"
        saved_label = f"{img_tag} {question}" if image_data_url else question
        self._rag_running = True

        def _worker() -> None:
            buf: list[str] = []
            try:
                stream, citations = self._rag.ask_stream(
                    question=question,
                    allowed_folders=folders,
                    file_type=file_type or None,
                    history=history,
                    image_data_url=image_data_url,
                )
                for token in stream:
                    buf.append(token)
                    self._push_js("__onRagToken", {"token": token})

                answer = "".join(buf)
                self._db.add_chat_message(note_id, "user", saved_label)
                self._db.add_chat_message(note_id, "assistant", answer, citations)
                self._push_js(
                    "__onRagDone",
                    {"answer": answer, "citations": citations},
                )
            except Exception as e:
                self._push_js(
                    "__onRagDone",
                    {"answer": f"[錯誤: {e}]", "citations": []},
                )
            finally:
                self._rag_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True}

    def summarize_file(self, note_id: int, file_path: str) -> dict[str, Any]:
        if self._rag_running:
            return {"started": False, "error": "rag_busy"}
        if not self._llm.is_configured():
            return {"started": False, "error": "missing_api_key"}

        folders = self._db.get_allowed_folder_paths(note_id)
        if not folders:
            return {"started": False, "error": "no_folders_bound"}

        file_name = Path(file_path).name
        sum_tag = "[Summary]" if self._cfg.get("language") == "en_US" else "[全文總結]"
        prompt_label = f"{sum_tag} {file_name}"
        self._rag_running = True

        def _worker() -> None:
            buf: list[str] = []
            try:
                stream, citations = self._rag.summarize_file_stream(
                    allowed_folders=folders,
                    file_path=file_path,
                )
                for token in stream:
                    buf.append(token)
                    self._push_js("__onRagToken", {"token": token})

                answer = "".join(buf)
                self._db.add_chat_message(note_id, "user", prompt_label)
                self._db.add_chat_message(note_id, "assistant", answer, citations)
                self._push_js(
                    "__onRagDone",
                    {"answer": answer, "citations": citations},
                )
            except Exception as e:
                self._push_js(
                    "__onRagDone",
                    {"answer": f"[錯誤: {e}]", "citations": []},
                )
            finally:
                self._rag_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True}

    def clear_chat(self, note_id: int) -> None:
        self._db.clear_chat_history(note_id)

    def export_note(self, note_id: int, fmt: str) -> dict[str, Any]:
        if self._window is None:
            return {"exported": False}
        note = self._db.get_note(note_id)
        if not note:
            return {"exported": False}

        stem = Path(note["file_path"]).stem
        ext_map = {
            "txt": (f"{stem}.txt", ("Text (*.txt)",)),
            "zip": (f"{stem}.zip", ("ZIP Archive (*.zip)",)),
            "html": (f"{stem}.html", ("HTML File (*.html)",)),
        }
        if fmt not in ext_map:
            return {"exported": False}

        default_name, file_types = ext_map[fmt]
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=default_name,
            file_types=file_types,
        )
        if not result:
            return {"exported": False}

        dest = result[0] if isinstance(result, (list, tuple)) else str(result)
        if fmt == "txt":
            self._notes.export_txt(note_id, dest)
        elif fmt == "zip":
            self._notes.export_md_zip(note_id, dest)
        elif fmt == "html":
            self._notes.export_html(note_id, dest)
        return {"exported": True, "path": dest}

    def open_source_location(self, file_path: str, location: str = "") -> bool:
        target = Path(file_path)
        if not target.is_file():
            return False

        if target.suffix.lower() == ".pdf":
            match = re.search(r"(\d+)", location)
            page_num = int(match.group(1)) if match else 1
            uri = f"{target.resolve().as_uri()}#page={page_num}"
            if sys.platform == "win32":
                browser = _find_windows_pdf_browser()
                if browser:
                    subprocess.Popen([browser, uri])
                    return True
                os.startfile(str(target))
                return True
            if sys.platform == "darwin":
                return _open_pdf_macos(uri, target)
            webbrowser.open(uri)
            return True

        if sys.platform == "win32":
            os.startfile(str(target))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return True

    def open_notes_folder(self) -> None:
        folder = Path(self._cfg["notes_dir"])
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def open_external_url(self, url: str) -> None:
        if url.startswith("https://"):
            webbrowser.open(url)

    def should_allow_close(self) -> bool:
        return self._allow_close

    def request_close_confirm(self) -> None:
        self._push_js("__openCloseConfirmModal", {})

    def _destroy_window(self) -> None:
        if self._window is not None:
            self._window.destroy()

    def confirm_exit(self) -> bool:
        self._allow_close = True
        threading.Timer(0.05, self._destroy_window).start()
        return True

    def mark_tour_seen(self) -> None:
        self._cfg = save_config({"has_seen_tour": True})