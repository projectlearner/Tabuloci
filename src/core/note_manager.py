import base64
import mimetypes
import re
import shutil
import time
import uuid
import zipfile
from pathlib import Path
import markdown
from src.storage.state_db import StateDB

ALLOWED_IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}

WELCOME_CONTENT = """# 歡迎使用 StudyRagNote

這是一份簡潔的本機讀書筆記示範，你可以直接修改或刪除它。

## 三步驟開始使用
1. **綁定資料夾**：點開左側欄，設定「共用資料夾」或為這份筆記綁定「個別講義資料夾」。
2. **一鍵同步知識庫**：點擊右上方黃色同步按鈕，系統會自動解析資料夾內的 PDF 與筆記。
3. **提問與對照頁數**：拉開右側欄向 AI 發問，點擊引用標籤可直接跳到原 PDF 該頁。

## 表格支援示範

| 項目 | 說明 | 備註 |
| :--- | :--- | :--- |
| 圖片貼上 | 支援 Ctrl+V 直接貼上截圖 | 圖片會安全儲存在筆記旁的 `_assets` 資料夾 |
| 自由匯出 | 支援 `.txt`、`.md (zip)`、`.html` 與列印 PDF | 資料完全存在自己電腦，不被工具綁架 |
"""

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 820px; margin: 40px auto; padding: 0 20px; color: #37352F; line-height: 1.7; }}
  h1, h2, h3 {{ margin-top: 1.4em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 16px 0; }}
  th, td {{ border: 1px solid #E9E9E7; padding: 8px 12px; text-align: left; }}
  th {{ background: #F7F7F5; }}
  img {{ max-width: 100%; border-radius: 4px; }}
  code {{ background: #F1F1EF; padding: 2px 5px; border-radius: 3px; }}
  pre {{ background: #F7F7F5; padding: 12px; border-radius: 6px; overflow-x: auto; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""


def _sanitize_filename(title: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")
    return cleaned or f"note_{int(time.time())}"


def _safe_resolve_under(base_dir: Path, target_path: Path) -> Path:
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise ValueError("拒絕存取允許目錄以外的路徑")
    return resolved_target


class NoteManager:
    def __init__(self, db: StateDB, notes_dir: str | Path) -> None:
        self.db = db
        self.notes_dir = Path(notes_dir).resolve()
        self.notes_dir.mkdir(parents=True, exist_ok=True)

    def ensure_welcome_note(self) -> int:
        existing = self.db.list_notes()
        if existing:
            return int(existing[0]["id"])
        return self.create_note("歡迎使用 StudyRagNote", WELCOME_CONTENT)

    def create_note(self, title: str, initial_content: str = "") -> int:
        safe_stem = _sanitize_filename(title)
        candidate = self.notes_dir / f"{safe_stem}.md"
        counter = 1
        while candidate.exists():
            candidate = self.notes_dir / f"{safe_stem}_{counter}.md"
            counter += 1

        content = initial_content if initial_content else f"# {title}\n\n"
        candidate.write_text(content, encoding="utf-8")
        return self.db.create_note(title=title.strip() or safe_stem, file_path=candidate)

    def read_note(self, note_id: int) -> dict:
        note = self.db.get_note(note_id)
        if not note:
            raise ValueError("找不到指定的筆記")
        path = Path(note["file_path"])
        content = path.read_text(encoding="utf-8") if path.is_file() else ""
        return {**note, "content": content}

    def save_note(self, note_id: int, content: str, title: str | None = None) -> dict:
        note = self.db.get_note(note_id)
        if not note:
            raise ValueError("找不到指定的筆記")
        path = Path(note["file_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        if title is not None and title.strip():
            self.db.rename_note(note_id, title.strip())
        else:
            self.db.touch_note(note_id)
        return self.read_note(note_id)

    def delete_note(self, note_id: int, delete_files: bool = False) -> None:
        note = self.db.get_note(note_id)
        if not note:
            return
        self.db.delete_note(note_id)
        if delete_files:
            path = Path(note["file_path"])
            if path.is_file():
                path.unlink()
            assets_dir = path.parent / f"{path.stem}_assets"
            if assets_dir.is_dir():
                shutil.rmtree(assets_dir, ignore_errors=True)

    def save_pasted_image(
        self, note_id: int, data_url_or_b64: str, ext: str = "png"
    ) -> dict[str, str]:
        note = self.db.get_note(note_id)
        if not note:
            raise ValueError("找不到指定的筆記")

        clean_ext = ext.lower().lstrip(".")
        if clean_ext not in ALLOWED_IMAGE_EXTS:
            clean_ext = "png"

        raw_b64 = data_url_or_b64
        if "," in data_url_or_b64 and data_url_or_b64.startswith("data:image/"):
            header, raw_b64 = data_url_or_b64.split(",", 1)
            matched = re.search(r"data:image/([a-zA-Z0-9]+)", header)
            if matched and matched.group(1).lower() in ALLOWED_IMAGE_EXTS:
                clean_ext = matched.group(1).lower()

        note_path = Path(note["file_path"])
        assets_dir = note_path.parent / f"{note_path.stem}_assets"
        assets_dir.mkdir(parents=True, exist_ok=True)

        img_name = f"img_{int(time.time())}_{uuid.uuid4().hex[:6]}.{clean_ext}"
        target_path = _safe_resolve_under(assets_dir, assets_dir / img_name)
        target_path.write_bytes(base64.b64decode(raw_b64))

        rel_path = f"{assets_dir.name}/{img_name}"
        return {"relative_path": rel_path, "absolute_path": str(target_path)}

    def export_txt(self, note_id: int, dest_path: str | Path) -> Path:
        note_data = self.read_note(note_id)
        text = note_data["content"]
        text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "[圖片]", text)
        text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
        text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
        text = re.sub(r"`([^`]+)`", r"\1", text)
        out = Path(dest_path)
        out.write_text(text.strip() + "\n", encoding="utf-8")
        return out

    def export_md_zip(self, note_id: int, dest_zip_path: str | Path) -> Path:
        note = self.db.get_note(note_id)
        if not note:
            raise ValueError("找不到指定的筆記")
        note_path = Path(note["file_path"])
        assets_dir = note_path.parent / f"{note_path.stem}_assets"

        out = Path(dest_zip_path)
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if note_path.is_file():
                zf.write(note_path, arcname=note_path.name)
            if assets_dir.is_dir():
                for img in assets_dir.rglob("*"):
                    if img.is_file():
                        zf.write(
                            img,
                            arcname=f"{assets_dir.name}/{img.relative_to(assets_dir).as_posix()}",
                        )
        return out

    def export_html(self, note_id: int, dest_html_path: str | Path) -> Path:
        note_data = self.read_note(note_id)
        note_path = Path(note_data["file_path"])
        body_html = markdown.markdown(
            note_data["content"], extensions=["tables", "fenced_code"]
        )

        def _embed_local_img(match: re.Match[str]) -> str:
            src = match.group(1)
            if src.startswith(("http://", "https://", "data:")):
                return match.group(0)
            try:
                img_path = _safe_resolve_under(note_path.parent, note_path.parent / src)
                if not img_path.is_file():
                    return match.group(0)
                mime, _ = mimetypes.guess_type(img_path.name)
                mime = mime or "image/png"
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                return f'src="data:{mime};base64,{b64}"'
            except Exception:
                return match.group(0)

        body_html = re.sub(r'src="([^"]+)"', _embed_local_img, body_html)
        full_html = HTML_TEMPLATE.format(title=note_data["title"], body=body_html)
        out = Path(dest_html_path)
        out.write_text(full_html, encoding="utf-8")
        return out