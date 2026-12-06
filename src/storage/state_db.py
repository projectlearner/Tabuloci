import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class StateDB:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    file_path TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL UNIQUE,
                    is_shared INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS note_folders (
                    note_id INTEGER NOT NULL,
                    folder_id INTEGER NOT NULL,
                    PRIMARY KEY (note_id, folder_id),
                    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE CASCADE,
                    FOREIGN KEY (folder_id) REFERENCES folders(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS indexed_files (
                    file_path TEXT PRIMARY KEY,
                    folder_id TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    mtime REAL NOT NULL,
                    status TEXT NOT NULL,
                    embed_model TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    note_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE CASCADE
                );
                """
            )
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(indexed_files)").fetchall()
            }
            if "embed_model" not in cols:
                conn.execute(
                    "ALTER TABLE indexed_files ADD COLUMN embed_model TEXT NOT NULL DEFAULT ''"
                )

    def create_note(self, title: str, file_path: str | Path) -> int:
        resolved = str(Path(file_path).resolve())
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO notes (title, file_path, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (title, resolved, now, now),
            )
            return int(cur.lastrowid or 0)

    def list_notes(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM notes ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_note(self, note_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM notes WHERE id = ?", (note_id,)
            ).fetchone()
            return dict(row) if row else None

    def rename_note(self, note_id: int, title: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE notes SET title = ?, updated_at = ? WHERE id = ?",
                (title, _now_iso(), note_id),
            )

    def touch_note(self, note_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE notes SET updated_at = ? WHERE id = ?",
                (_now_iso(), note_id),
            )

    def delete_note(self, note_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    def add_folder(self, path: str | Path, is_shared: bool = False) -> int:
        resolved = str(Path(path).resolve())
        shared_flag = 1 if is_shared else 0
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO folders (path, is_shared) VALUES (?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    is_shared = CASE WHEN excluded.is_shared = 1 THEN 1 ELSE folders.is_shared END
                """,
                (resolved, shared_flag),
            )
            row = conn.execute(
                "SELECT id FROM folders WHERE path = ?", (resolved,)
            ).fetchone()
            return int(row["id"])

    def remove_folder(self, folder_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))

    def list_shared_folders(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM folders WHERE is_shared = 1 ORDER BY id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def set_folder_shared(self, folder_id: int, is_shared: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE folders SET is_shared = ? WHERE id = ?",
                (1 if is_shared else 0, folder_id),
            )

    def bind_folder_to_note(self, note_id: int, folder_path: str | Path) -> int:
        folder_id = self.add_folder(folder_path, is_shared=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO note_folders (note_id, folder_id)
                VALUES (?, ?)
                """,
                (note_id, folder_id),
            )
        return folder_id

    def unbind_folder_from_note(self, note_id: int, folder_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM note_folders WHERE note_id = ? AND folder_id = ?",
                (note_id, folder_id),
            )

    def get_note_folders(self, note_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT f.* FROM folders f
                JOIN note_folders nf ON f.id = nf.folder_id
                WHERE nf.note_id = ?
                ORDER BY f.id ASC
                """,
                (note_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_allowed_folder_paths(self, note_id: int) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT f.path FROM folders f
                LEFT JOIN note_folders nf ON f.id = nf.folder_id
                WHERE f.is_shared = 1 OR nf.note_id = ?
                ORDER BY f.id ASC
                """,
                (note_id,),
            ).fetchall()
            return [str(r["path"]) for r in rows]

    def get_indexed_files_by_folder(self, folder_path: str | Path) -> dict[str, dict]:
        resolved = str(Path(folder_path).resolve())
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM indexed_files WHERE folder_id = ?", (resolved,)
            ).fetchall()
            return {str(r["file_path"]): dict(r) for r in rows}

    def upsert_indexed_file(
        self,
        file_path: str | Path,
        folder_id: str | Path,
        file_type: str,
        mtime: float,
        status: str,
        embed_model: str = "",
    ) -> None:
        resolved_file = str(Path(file_path).resolve())
        resolved_folder = str(Path(folder_id).resolve())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO indexed_files (file_path, folder_id, file_type, mtime, status, embed_model)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    folder_id = excluded.folder_id,
                    file_type = excluded.file_type,
                    mtime = excluded.mtime,
                    status = excluded.status,
                    embed_model = excluded.embed_model
                """,
                (resolved_file, resolved_folder, file_type, mtime, status, embed_model),
            )

    def delete_indexed_file(self, file_path: str | Path) -> None:
        resolved = str(Path(file_path).resolve())
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM indexed_files WHERE file_path = ?", (resolved,)
            )

    def add_chat_message(
        self,
        note_id: int,
        role: str,
        content: str,
        citations: list[dict] | None = None,
    ) -> None:
        citations_json = json.dumps(citations or [], ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_history (note_id, role, content, citations_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (note_id, role, content, citations_json, _now_iso()),
            )

    def get_chat_history(self, note_id: int, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM chat_history
                WHERE note_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (note_id, limit),
            ).fetchall()
        items = []
        for r in reversed(rows):
            item = dict(r)
            try:
                item["citations"] = json.loads(item.pop("citations_json"))
            except Exception:
                item["citations"] = []
            items.append(item)
        return items

    def clear_chat_history(self, note_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chat_history WHERE note_id = ?", (note_id,))