```markdown
# Tabuloci

[English README](./README.md)

**Tabuloci**（取自拉丁文 *Tabula* 表格／寫字板 ＋ *Loci* 出處位置）是一款專為學生設計的輕量級、全開源、本地優先（Local-first）讀書筆記軟體。  
不需要寫程式、不用裝 Docker 或折騰複雜的外掛，只要指定電腦裡的講義資料夾，就能一邊寫表格貼圖筆記，一邊讓 AI 嚴格依據資料回答並附上可點擊跳頁的精準來源。

<img width="948" height="603" alt="image" src="https://github.com/user-attachments/assets/3d4dad8f-e00d-4744-ab8f-86d5e8bbc4d8" />


## 核心特色

- **開箱即用，免繁瑣環境設定**：內建 PDF 表格與版面解析（`PyMuPDF4LLM`）及單機向量資料庫（`ChromaDB`），下載點開即可使用。
- **「共用資料夾 ＋ 各科專屬資料夾」完美隔離**：通用教材可設為共用，每篇筆記可各自綁定獨立的科目講義資料夾，跨科複習不混亂；支援背景智慧增量同步。
- **點擊引用直接跳轉原 PDF 頁數**：點擊回答底下的 `[1] 講義.pdf · p.14`，直接呼叫慣用瀏覽器（Brave / Chrome / Firefox / Opera / Safari / Edge）跳轉到該份 PDF 第 14 頁對照圖表。
- **極簡無干擾三欄筆記空間**：暖紙白配色、左右側邊欄可收合；支援所見即所得表格編輯、`Ctrl+V` 直接貼上截圖，並可將 AI 重點一鍵插入筆記（自動附帶來源頁數與符號轉換）。
- **不被工具綁架，隨時自由匯出**：所有筆記皆以標準 `.md` 與相對圖片資料夾存在自己電腦內，隨時可匯出純文字 `.txt`、`.md + 圖片 (.zip)`、單一圖文 `.html`，或直接列印另存 PDF。
- **雙軌 AI 引擎（雲端免費額度 ／ 100% 離線本地）**：
  - **Google Gemini API**：軟體內附 30 秒申請圖解，免下載幾 GB 模型、電腦效能普通也能快速順跑。
  - **本機 Ollama**：資料完全不離機（支援 `qwen3.5:4b`、`qwen2.5:7b`、`bge-m3`、`nomic-embed-text` 等），切換不同向量模型會自動隔離索引避免維度衝突，並自動為 `qwen3` 系列關閉冗長思考模式以加快回應。
- **雙語切換與看圖能力**：支援繁體中文與全英文介面（AI 回答語言同步跟隨介面語言）；右側對話框支援直接 `Ctrl+V` 貼圖提問，設定內亦可選擇性開啟「同步時一併解讀 PDF 內圖表與掃描頁」。

## 下載使用（Windows 10 / 11）

請前往本專案的 [**Releases 發佈頁面**](https://github.com/projectlearner/Tabuloci/releases) 下載任一版本：

- **`Tabuloci-Setup-0.1.0.exe`**（約 120 MB）— **推薦一般使用者下載**：免系統管理員權限即可安裝，自動建立桌面捷徑。
- **`Tabuloci-v0.1.0-win64-portable.zip`**（約 150 MB）— **免安裝綠色版**：請先「全部解壓縮」整個資料夾後，再執行裡面的 `Tabuloci.exe`。

> **關於 Windows 藍色警告提示**：由於開源個人專案未購買付費數位簽章憑證，第一次打開時 Windows 可能會跳出「Windows 已保護您的電腦」。請點擊 **`其他資訊` ➔ `仍要執行`** 即可正常使用。

## 從原始碼啟動（Windows / macOS / Linux）

需預先安裝 Python 3.11+ 與 [`uv`](https://docs.astral.sh/uv/)：

```bash
git clone https://github.com/projectlearner/Tabuloci.git
cd Tabuloci
uv sync
uv run python src/main.py

本機 Ollama 建議模型（完全離線模式）
ollama pull qwen3.5:4b
ollama pull bge-m3

隱私與資安設計
．API 金鑰透過作業系統認證管理員（Windows Credential Manager / macOS Keychain）加密存放，絕不以明碼寫入設定檔。
．筆記本機截圖透過僅綁定 127.0.0.1 的迴環伺服器讀取，並具備路徑遍歷防護，同網段其他裝置無法存取。
．若使用 Google Gemini 免費版 API，傳送內容將依 Google 免費條款處理（Google 可能讀取或用於改善服務），請勿用於機密研究或個人隱私文件；機密文件請務必切換為 本機 Ollama。

開源授權
本專案採用 MIT 授權條款，詳見 LICENSE。
