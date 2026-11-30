import re
from pathlib import Path
from typing import Any, cast
import pymupdf4llm


def _split_markdown_preserving_tables(
    text: str, chunk_size: int = 600, overlap: int = 80
) -> list[str]:
    blocks = [b.strip() for b in re.split(r"\n{2,}", text) if b.strip()]
    chunks: list[str] = []
    current = ""

    for block in blocks:
        is_table = block.startswith("|")
        candidate = f"{current}\n\n{block}" if current else block

        if len(candidate) <= chunk_size:
            current = candidate
            continue

        if current:
            chunks.append(current)
            tail = "" if is_table or current.startswith("|") else current[-overlap:]
            current = f"{tail}\n\n{block}".strip() if tail else block
        else:
            current = block

        if len(current) > chunk_size and not is_table:
            start = 0
            while start < len(current):
                end = start + chunk_size
                chunks.append(current[start:end].strip())
                if end >= len(current):
                    break
                start = max(0, end - overlap)
            current = ""

    if current:
        chunks.append(current)

    return chunks


def parse_pdf(
    file_path: Path, folder_id: str, chunk_size: int = 600, overlap: int = 80
) -> tuple[list[dict], str]:
    try:
        pages = cast(
            list[dict[str, Any]],
            pymupdf4llm.to_markdown(
                str(file_path), page_chunks=True, write_images=False
            ),
        )
    except Exception:
        return [], "error_or_encrypted"

    total_chars = sum(len(p.get("text", "").strip()) for p in pages)
    if total_chars < 50:
        return [], "skipped_no_text"

    results: list[dict] = []
    file_path_str = str(file_path.resolve())
    file_name = file_path.name
    chunk_idx = 0

    for idx, page_data in enumerate(pages):
        page_text = page_data.get("text", "").strip()
        if not page_text:
            continue

        meta = page_data.get("metadata", {})
        page_num = meta.get("page") or meta.get("page_number") or (idx + 1)
        location = f"p.{page_num}"

        for chunk in _split_markdown_preserving_tables(page_text, chunk_size, overlap):
            tagged_text = f"[出處：{file_name} | {location}]\n{chunk}"
            results.append(
                {
                    "text": tagged_text,
                    "metadata": {
                        "folder_id": folder_id,
                        "file_path": file_path_str,
                        "source": file_name,
                        "location": location,
                        "file_type": "pdf",
                        "chunk_index": chunk_idx,
                    },
                }
            )
            chunk_idx += 1

    return results, "ok"


def parse_note(
    file_path: Path, folder_id: str, chunk_size: int = 600, overlap: int = 80
) -> tuple[list[dict], str]:
    try:
        raw_text = file_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return [], "error_or_encrypted"

    cleaned_text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", raw_text).strip()
    if not cleaned_text:
        return [], "skipped_no_text"

    sections = re.split(r"(?=^#{1,3}\s+.+$)", cleaned_text, flags=re.MULTILINE)
    results: list[dict] = []
    file_path_str = str(file_path.resolve())
    file_name = file_path.name
    chunk_idx = 0

    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue

        first_line = sec.splitlines()[0]
        if re.match(r"^#{1,3}\s+", first_line):
            location = re.sub(r"^#{1,3}\s+", "", first_line).strip()
        else:
            location = "本文"

        for chunk in _split_markdown_preserving_tables(sec, chunk_size, overlap):
            tagged_text = f"[出處：{file_name} | {location}]\n{chunk}"
            results.append(
                {
                    "text": tagged_text,
                    "metadata": {
                        "folder_id": folder_id,
                        "file_path": file_path_str,
                        "source": file_name,
                        "location": location,
                        "file_type": "note",
                        "chunk_index": chunk_idx,
                    },
                }
            )
            chunk_idx += 1

    return results, "ok"


def parse_file(
    file_path: str | Path, folder_id: str, chunk_size: int = 600, overlap: int = 80
) -> tuple[list[dict], str]:
    path = Path(file_path)
    if not path.is_file():
        return [], "not_found"

    suffix = path.suffix.lower()

    if suffix == ".pdf":
        return parse_pdf(path, folder_id, chunk_size, overlap)
    if suffix in {".md", ".txt"}:
        return parse_note(path, folder_id, chunk_size, overlap)
    return [], "unsupported"