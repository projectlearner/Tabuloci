# Tabuloci

[繁體中文說明](./README_zh-TW.md)

**Tabuloci** (*Tabula* + *Loci*) is a lightweight, open-source, local-first study workspace for students. Point it to your course PDF folders, write distraction-free Markdown notes with tables and screenshots, and ask an AI assistant that answers strictly from your materials with clickable page citations.

<!-- TODO: Drag and drop your app screenshot or 30s GIF demo here -->

## Why Tabuloci?

- **Zero Setup, No Docker, No Plugin Hunting**: Download and run. Built-in PDF table parsing (`PyMuPDF4LLM`) and local vector storage (`ChromaDB`) work out of the box.
- **Shared + Per-Note Folder Isolation**: Bind shared reference folders across all courses while keeping each note's lecture folder strictly isolated.
- **Click to Jump to the Exact PDF Page**: Clicking `[1] Lecture.pdf · p.14` opens the PDF directly in your browser at page 14 so you can inspect original charts and diagrams immediately.
- **Distraction-Free Note Workspace**: Collapsible 3-pane Notion-like paper interface with WYSIWYG tables, `Ctrl+V` local image pasting, and one-click insertion of AI summaries with formatted source references.
- **No Vendor Lock-In**: All notes are saved locally as standard `.md` files with relative `_assets/` image folders. Export anytime to `.txt`, `.md + images (.zip)`, self-contained `.html`, or Print/Save as PDF.
- **Flexible AI Engine (Cloud API or 100% Offline)**:
  - **Google Gemini API**: Paste a free key (zero local model downloads, fast responses).
  - **Local Ollama**: 100% offline privacy mode (supports `qwen3.5:4b`, `qwen2.5:7b`, `bge-m3`, `nomic-embed-text`, etc.) with automatic collection isolation per embedding model.
- **Bilingual & Vision-Ready**: Full English and Traditional Chinese UI (AI output matches your selected language), plus `Ctrl+V` image questioning in chat and an optional toggle to interpret charts/scanned pages inside PDFs.

## Download (Windows 10 / 11)

Go to the [**Releases**](https://github.com/projectlearner/Tabuloci/releases) page and download one of the following:

- **`Tabuloci-Setup-0.1.0.exe`** (~120 MB) — Recommended installer (no administrator rights required, creates desktop shortcut).
- **`Tabuloci-v0.1.0-win64-portable.zip`** (~150 MB) — Portable version (extract all files first, then run `Tabuloci.exe`).

> **Note on Windows SmartScreen**: Because this is an unsigned open-source release, Windows may show *"Windows protected your PC"* on first launch. Click **More info** -> **Run anyway**.

## Run from Source (Windows / macOS / Linux)

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/projectlearner/Tabuloci.git
cd Tabuloci
uv sync
uv run python src/main.py

Recommended Local Ollama Models

ollama pull qwen3.5:4b
ollama pull bge-m3

Privacy & Security
．API keys are stored encrypted via your OS Credential Manager (keyring), never in plaintext config files.
．Local pasted images are served strictly over 127.0.0.1 loopback with path-traversal protection.
．When using the Google Gemini Free Tier, submitted text/images are processed by Google under their free-tier terms—do not submit confidential or sensitive personal data. Switch to Local Ollama for 100% offline confidentiality.

License
MIT License. See LICENSE for details.