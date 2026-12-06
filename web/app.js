const state = {
  pendingChatImage: null,
  t: {},
  config: {},
  notes: [],
  sharedFolders: [],
  activeNoteId: null,
  noteFolders: [],
  assetBaseUrl: "",
  fileTypeFilter: "",
  dirty: false,
  programmaticEdit: false,
  editor: null,
  streamingMsgEl: null,
  streamingBuffer: "",
  ollamaStatus: { running: false, models: [] },
  bootstrapped: false,
};

function tr(key, vars = {}) {
  let text = state.t[key] || key;
  for (const [k, v] of Object.entries(vars)) {
    text = text.replace(`{${k}}`, String(v));
  }
  return text;
}

function isEmbedModelName(name) {
  const lower = (name || "").toLowerCase();
  return ["embed", "bge-", "mxbai", "minilm", "snowflake-arctic"].some((k) =>
    lower.includes(k)
  );
}

function pickDefaultOllamaModels(models) {
  const list = models || [];
  const chatModels = list.filter((m) => !isEmbedModelName(m));
  const embedModels = list.filter((m) => isEmbedModelName(m));
  return {
    chat: chatModels[0] || "qwen3.5:4b",
    embed: embedModels[0] || "bge-m3",
  };
}

function applyTranslations() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key && state.t[key]) {
      el.textContent = state.t[key];
    }
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key && state.t[key]) {
      el.placeholder = state.t[key];
    }
  });
  document.getElementById("chat-input").placeholder = tr("ask_placeholder");
  document.getElementById("note-title-input").placeholder = tr("untitled_note");
  updateSaveBadge();
  if (state.activeNoteId && isBridgeReady()) {
    window.pywebview.api.check_sync_status(state.activeNoteId).then(updateSyncButton);
  }
}

function toEditorMarkdown(md) {
  if (!state.assetBaseUrl || !md) return md || "";
  return md.replace(/!\[([^\]]*)\]\((?!https?:\/\/|data:)([^)]+)\)/g, (_, alt, rel) => {
    const cleanRel = rel.replace(/^\.?\//, "");
    return `![${alt}](${state.assetBaseUrl}/${cleanRel})`;
  });
}

function toDiskMarkdown(md) {
  if (!state.assetBaseUrl || !md) return md || "";
  const escaped = state.assetBaseUrl.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return md.replace(new RegExp(`!\\[([^\\]]*)\\]\\(${escaped}/([^)]+)\\)`, "g"), "![$1]($2)");
}

function escapeHtmlText(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function renderMarkdownSafe(md) {
  const cleaned = (md || "").replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, "");
  const mathBlocks = [];
  const protectedText = cleaned.replace(
    /(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$(?!\s)(?:\\.|[^$\n])+?(?<!\s)\$)/g,
    (match) => {
      const idx = mathBlocks.length;
      mathBlocks.push(match);
      return `@@MATH_${idx}@@`;
    }
  );
  let html = window.marked
    ? (window.marked.parse ? window.marked.parse(protectedText) : window.marked(protectedText))
    : protectedText;
  html = html.replace(/@@MATH_(\d+)@@/g, (_, idx) => escapeHtmlText(mathBlocks[Number(idx)]));
  return html;
}

function renderRichContent(el, md) {
  el.innerHTML = renderMarkdownSafe(md);
  if (window.renderMathInElement) {
    window.renderMathInElement(el, {
      delimiters: [
        { left: "$$", right: "$$", display: true },
        { left: "\\[", right: "\\]", display: true },
        { left: "$", right: "$", display: false },
        { left: "\\(", right: "\\)", display: false },
      ],
      throwOnError: false,
    });
  }
}

function updateSaveBadge() {
  const badge = document.getElementById("save-status");
  badge.textContent = state.dirty ? tr("unsaved") : tr("saved");
}

function updateSyncButton(status) {
  const dot = document.getElementById("sync-dot");
  const text = document.getElementById("sync-text");
  const btn = document.getElementById("btn-sync");
  btn.dataset.needsWarning = status.needs_warning ? "1" : "0";
  btn.dataset.totalFiles = String(status.total_files || 0);
  btn.dataset.totalMb = String(status.total_mb || 0);

  if (!status.has_folders) {
    dot.className = "dot dot-green";
    text.textContent = tr("sync_idle");
  } else if (status.has_changes) {
    dot.className = "dot dot-yellow";
    text.textContent = tr("sync_needed", { count: status.pending_count });
  } else {
    dot.className = "dot dot-green";
    text.textContent = tr("sync_idle");
  }
}

function renderNotesList() {
  const ul = document.getElementById("note-list");
  ul.innerHTML = "";
  for (const n of state.notes) {
    const li = document.createElement("li");
    li.className = `note-item ${n.id === state.activeNoteId ? "active" : ""}`;

    const span = document.createElement("span");
    span.className = "note-item-title";
    span.textContent = n.title;
    span.onclick = () => switchNote(n.id);

    const delBtn = document.createElement("button");
    delBtn.className = "item-del";
    delBtn.textContent = "×";
    delBtn.title = tr("delete_note");
    delBtn.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(tr("confirm_delete_note"))) return;
      const res = await window.pywebview.api.delete_note(n.id);
      state.notes = res.notes;
      loadBundle(res.active_bundle);
    };

    li.appendChild(span);
    li.appendChild(delBtn);
    ul.appendChild(li);
  }
}

function renderFolderList(ulId, folders, onRemove) {
  const ul = document.getElementById(ulId);
  ul.innerHTML = "";
  for (const f of folders) {
    const li = document.createElement("li");
    li.className = "folder-item";
    li.title = f.path;

    const nameSpan = document.createElement("span");
    nameSpan.className = "folder-name";
    const parts = f.path.split(/[\\/]/).filter(Boolean);
    nameSpan.textContent = parts[parts.length - 1] || f.path;

    const delBtn = document.createElement("button");
    delBtn.className = "item-del";
    delBtn.textContent = "×";
    delBtn.onclick = () => onRemove(f.id);

    li.appendChild(nameSpan);
    li.appendChild(delBtn);
    ul.appendChild(li);
  }
}

async function removeSharedFolderHandler(fid) {
  const r = await window.pywebview.api.remove_shared_folder(fid);
  state.sharedFolders = r.shared_folders;
  renderFolderList("shared-folder-list", state.sharedFolders, removeSharedFolderHandler);
  if (state.activeNoteId) {
    const st = await window.pywebview.api.check_sync_status(state.activeNoteId);
    updateSyncButton(st);
  }
}

async function unbindNoteFolderHandler(fid) {
  if (!state.activeNoteId) return;
  const r = await window.pywebview.api.unbind_note_folder(state.activeNoteId, fid);
  state.noteFolders = r.folders;
  renderFolderList("note-folder-list", state.noteFolders, unbindNoteFolderHandler);
  updateSyncButton(r.sync_status);
}

function getDuplicateSourceSet(citations) {
  const map = new Map();
  for (const c of citations || []) {
    if (!map.has(c.source)) {
      map.set(c.source, new Set());
    }
    map.get(c.source).add(c.file_path);
  }
  const dups = new Set();
  for (const [src, paths] of map.entries()) {
    if (paths.size > 1) dups.add(src);
  }
  return dups;
}

function formatCitationLabel(c, dupSet) {
  let name = c.source;
  if (dupSet.has(c.source) && c.file_path) {
    const parts = c.file_path.split(/[\\/]/).filter(Boolean);
    if (parts.length >= 2) {
      name = `${parts[parts.length - 2]}/${c.source}`;
    }
  }
  return `[${c.index}] ${name} · ${c.location}`;
}

function simplifySimpleMath(md) {
  const map = {
    "\\uparrow": "↑",
    "\\downarrow": "↓",
    "\\rightarrow": "→",
    "\\leftarrow": "←",
    "\\leftrightarrow": "↔",
    "\\Rightarrow": "⇒",
    "\\Leftarrow": "⇐",
    "\\Leftrightarrow": "⇔",
    "\\ge": "≥",
    "\\geq": "≥",
    "\\le": "≤",
    "\\leq": "≤",
    "\\neq": "≠",
    "\\approx": "≈",
    "\\times": "×",
    "\\cdot": "·",
    "\\Delta": "Δ",
    "\\alpha": "α",
    "\\beta": "β",
    "\\lambda": "λ",
    "\\mu": "μ",
    "\\sigma": "σ",
  };
  return md.replace(/\$(?!\s)([^$\n]+?)(?<!\s)\$/g, (full, inner) => {
    let s = inner;
    s = s.replace(/\\text\{([^{}]*)\}/g, "$1");
    for (const [k, v] of Object.entries(map)) {
      s = s.split(k).join(v);
    }
    s = s.replace(/_\{([^{}]+)\}/g, "$1").replace(/\^\{([^{}]+)\}/g, "$1");
    s = s.replace(/\^\*/g, "∗").replace(/\*/g, "∗");
    if (/[\\{}]/.test(s)) return full;
    return s;
  });
}

function formatInsertMarkdown(rawText, citations) {
  const cleanText = simplifySimpleMath(rawText);
  if (!citations || !citations.length) return cleanText;
  const dupSet = getDuplicateSourceSet(citations);
  const refs = citations.map((c) => {
    let name = c.source;
    if (dupSet.has(c.source) && c.file_path) {
      const parts = c.file_path.split(/[\\/]/).filter(Boolean);
      if (parts.length >= 2) {
        name = `${parts[parts.length - 2]}/${c.source}`;
      }
    }
    return `[${c.index}] ${name} (${c.location})`;
  });
  const prefix =
    state.t.source_prefix ||
    (state.config.language === "en_US" ? "Sources: " : "來源：");
  return `${cleanText}\n\n> ${prefix}${refs.join("｜")}`;
}

function createAssistantMessageEl(content, citations = []) {
  const wrap = document.createElement("div");
  wrap.className = "msg-assistant";

  const body = document.createElement("div");
  body.className = "msg-body";
  wrap.appendChild(body);

  const sourcesDiv = document.createElement("div");
  sourcesDiv.className = "msg-sources hidden";
  wrap.appendChild(sourcesDiv);

  const actionsDiv = document.createElement("div");
  actionsDiv.className = "msg-actions hidden";

  const insertBtn = document.createElement("button");
  insertBtn.className = "btn-link";
  insertBtn.textContent = tr("insert_to_note");
  insertBtn.onclick = () => {
    const rawText = wrap.dataset.rawAnswer || "";
    if (!rawText || !state.editor) return;
    let savedCitations = [];
    try {
      savedCitations = JSON.parse(wrap.dataset.citationsJson || "[]");
    } catch (_) {}
    const blockToInsert = formatInsertMarkdown(rawText, savedCitations);
    const current = state.editor.getMarkdown();
    state.editor.setMarkdown(`${current}\n\n${blockToInsert}\n`);
    state.dirty = true;
    updateSaveBadge();
  };

  const copyBtn = document.createElement("button");
  copyBtn.className = "btn-link";
  copyBtn.textContent = tr("copy");
  copyBtn.onclick = async () => {
    const rawText = wrap.dataset.rawAnswer || "";
    await navigator.clipboard.writeText(rawText);
    copyBtn.textContent = tr("copied");
    setTimeout(() => {
      copyBtn.textContent = tr("copy");
    }, 1500);
  };

  actionsDiv.appendChild(insertBtn);
  actionsDiv.appendChild(copyBtn);
  wrap.appendChild(actionsDiv);

  if (content) {
    finalizeAssistantMessageEl(wrap, content, citations);
  }
  return wrap;
}

function finalizeAssistantMessageEl(wrap, content, citations) {
  wrap.dataset.rawAnswer = content;
  wrap.dataset.citationsJson = JSON.stringify(citations || []);
  renderRichContent(wrap.querySelector(".msg-body"), content);

  const sourcesDiv = wrap.querySelector(".msg-sources");
  sourcesDiv.innerHTML = "";
  if (citations && citations.length > 0) {
    const dupSet = getDuplicateSourceSet(citations);
    for (const c of citations) {
      const pill = document.createElement("button");
      pill.className = "source-pill";
      pill.textContent = formatCitationLabel(c, dupSet);
      pill.title = `${c.file_path}\n${c.snippet || ""}`;
      pill.onclick = () => window.pywebview.api.open_source_location(c.file_path, c.location);
      sourcesDiv.appendChild(pill);
    }
    sourcesDiv.classList.remove("hidden");
  }
  wrap.querySelector(".msg-actions").classList.remove("hidden");
}

function renderChatHistory(history) {
  const box = document.getElementById("chat-messages");
  box.innerHTML = "";
  for (const msg of history || []) {
    if (msg.role === "user") {
      const div = document.createElement("div");
      div.className = "msg-user";
      div.textContent = msg.content;
      box.appendChild(div);
    } else {
      box.appendChild(createAssistantMessageEl(msg.content, msg.citations || []));
    }
  }
  box.scrollTop = box.scrollHeight;
}

function loadBundle(bundle) {
  const note = bundle.note;
  state.activeNoteId = note.id;
  state.noteFolders = bundle.folders || [];
  document.getElementById("note-title-input").value = note.title;
  document.getElementById("print-title").textContent = note.title;

  if (state.editor) {
    state.programmaticEdit = true;
    state.editor.setMarkdown(toEditorMarkdown(note.content));
    state.programmaticEdit = false;
  }
  state.dirty = false;

  updateSaveBadge();
  renderNotesList();
  renderFolderList("note-folder-list", state.noteFolders, unbindNoteFolderHandler);
  renderChatHistory(bundle.history);
  updateSyncButton(bundle.sync_status);
}

async function saveCurrentNote() {
  if (!state.activeNoteId || !state.editor) return;
  const title = document.getElementById("note-title-input").value.trim() || tr("untitled_note");
  const diskMd = toDiskMarkdown(state.editor.getMarkdown());
  const res = await window.pywebview.api.save_note(state.activeNoteId, diskMd, title);
  state.dirty = false;
  state.notes = res.notes;
  document.getElementById("print-title").textContent = title;
  updateSaveBadge();
  renderNotesList();
  updateSyncButton(res.sync_status);
}

async function switchNote(noteId) {
  if (noteId === state.activeNoteId) return;
  if (state.dirty) {
    await saveCurrentNote();
  }
  const bundle = await window.pywebview.api.get_note_bundle(noteId);
  loadBundle(bundle);
}

function updateSettingsHints() {
  const provider = document.getElementById("set-provider").value;
  const privacyBox = document.getElementById("set-privacy-hint");
  const ollamaHint = document.getElementById("set-ollama-hint");
  const keyGroup = document.getElementById("group-api-key");

  if (provider === "ollama") {
    privacyBox.textContent = tr("privacy_ollama");
    keyGroup.classList.add("hidden");
    const modelsText = state.ollamaStatus.models.length
      ? ` (${state.ollamaStatus.models.join(", ")})`
      : "";
    ollamaHint.textContent =
      (state.ollamaStatus.running ? tr("ollama_detected") : tr("ollama_not_detected")) +
      modelsText;
  } else {
    privacyBox.textContent = tr("privacy_gemini");
    keyGroup.classList.remove("hidden");
    ollamaHint.textContent = "";
  }
}

function openSettingsModal() {
  document.getElementById("set-language").value = state.config.language || "zh_TW";
  document.getElementById("set-provider").value = state.config.provider || "gemini";
  document.getElementById("set-api-key").value = "";
  document.getElementById("set-chat-model").value = state.config.chat_model || "";
  document.getElementById("set-embed-model").value = state.config.embed_model || "";
  document.getElementById("set-base-url").value = state.config.base_url || "";
  document.getElementById("set-notes-dir").value = state.config.notes_dir || "";
  document.getElementById("set-pdf-vision").checked = Boolean(state.config.enable_pdf_vision);
  updateSettingsHints();
  document.getElementById("modal-settings").classList.remove("hidden");
}

function initEditor() {
  if (!window.toastui || !window.toastui.Editor) {
    throw new Error("Toast UI Editor 未載入，請確認 web/vendor/ 檔案是否下載完整");
  }
  state.editor = new toastui.Editor({
    el: document.getElementById("editor-container"),
    height: "100%",
    initialEditType: "wysiwyg",
    previewStyle: "vertical",
    usageStatistics: false,
    toolbarItems: [
      ["heading", "bold", "italic", "strike"],
      ["hr", "quote"],
      ["ul", "ol", "task"],
      ["table", "image", "link"],
      ["code", "codeblock"],
    ],
    hooks: {
      addImageBlobHook: async (blob, callback) => {
        if (!state.activeNoteId) return;
        const reader = new FileReader();
        reader.onload = async () => {
          const ext = (blob.type && blob.type.split("/")[1]) || "png";
          const res = await window.pywebview.api.save_pasted_image(
            state.activeNoteId,
            reader.result,
            ext
          );
          callback(res.url, "image");
          state.dirty = true;
          updateSaveBadge();
        };
        reader.readAsDataURL(blob);
      },
    },
  });

  state.editor.on("change", () => {
    if (!state.programmaticEdit) {
      state.dirty = true;
      updateSaveBadge();
    }
  });
}

window.__onSyncProgress = (data) => {
  document.getElementById("sync-progress-wrap").classList.remove("hidden");
  document.getElementById("sync-progress-text").textContent = tr("syncing", data);
};

window.__onSyncComplete = (data) => {
  document.getElementById("sync-progress-wrap").classList.add("hidden");
  document.getElementById("btn-sync").disabled = false;
  updateSyncButton(data.sync_status);
  const box = document.getElementById("chat-messages");
  const info = document.createElement("div");
  info.className = "muted-sm";
  info.textContent = data.cancelled ? tr("sync_cancelled") : tr("sync_done", data);
  box.appendChild(info);
  box.scrollTop = box.scrollHeight;
};

window.__onRagToken = (data) => {
  if (!state.streamingMsgEl) return;
  state.streamingBuffer += data.token;
  renderRichContent(state.streamingMsgEl.querySelector(".msg-body"), state.streamingBuffer);
  const box = document.getElementById("chat-messages");
  box.scrollTop = box.scrollHeight;
};

window.__onRagDone = (data) => {
  document.getElementById("btn-send-chat").disabled = false;
  if (state.streamingMsgEl) {
    finalizeAssistantMessageEl(state.streamingMsgEl, data.answer, data.citations || []);
    state.streamingMsgEl = null;
    state.streamingBuffer = "";
  }
  const box = document.getElementById("chat-messages");
  box.scrollTop = box.scrollHeight;
};

window.__flushUnsavedNote = () => {
  if (state.dirty) {
    saveCurrentNote();
  }
};

window.__openCloseConfirmModal = () => {
  const modal = document.getElementById("modal-close-confirm");
  const msg = document.getElementById("close-confirm-msg");
  const discardBtn = document.getElementById("btn-exit-discard");
  const saveBtn = document.getElementById("btn-exit-save");

  if (state.dirty) {
    msg.textContent = tr("exit_confirm_unsaved");
    discardBtn.textContent = tr("exit_discard_btn");
    saveBtn.classList.remove("hidden");
  } else {
    msg.textContent = tr("exit_confirm_saved");
    discardBtn.textContent = tr("exit_btn");
    saveBtn.classList.add("hidden");
  }
  modal.classList.remove("hidden");
};

function openApiGuideAndLaunch() {
  window.pywebview.api.open_external_url("https://aistudio.google.com/apikey");
  document.getElementById("modal-api-guide").classList.remove("hidden");
}

function getBoxAnchor(aRect, bRect) {
  const ax = aRect.left + aRect.width / 2;
  const ay = aRect.top + aRect.height / 2;
  const bx = bRect.left + bRect.width / 2;
  const by = bRect.top + bRect.height / 2;
  const dx = bx - ax;
  const dy = by - ay;
  if (Math.abs(dx) > Math.abs(dy)) {
    return dx > 0
      ? { x: aRect.right, y: ay }
      : { x: aRect.left, y: ay };
  }
  return dy > 0
    ? { x: ax, y: aRect.bottom }
    : { x: ax, y: aRect.top };
}

function renderTourOverlay() {
  const overlay = document.getElementById("tour-overlay");
  if (overlay.classList.contains("hidden")) return;

  const svg = document.getElementById("tour-svg");
  const cardsBox = document.getElementById("tour-cards");
  svg.innerHTML = "";
  cardsBox.innerHTML = "";

  const ws = document.getElementById("workspace").getBoundingClientRect();
  const syncRect = document.getElementById("btn-sync").getBoundingClientRect();
  const w = window.innerWidth;
  const h = window.innerHeight;
  const cardW = Math.min(220, Math.max(170, Math.floor(ws.width * 0.44)));

  const items = [
    {
      targetId: "btn-new-note",
      textKey: "tour_folders",
      x: ws.left + 18,
      y: 62,
    },
    {
      targetId: "btn-sync",
      textKey: "tour_sync",
      x: Math.max(ws.left + 18, Math.min(ws.right - cardW - 14, syncRect.left - 30)),
      y: ws.width >= 540 ? 84 : 148,
    },
    {
      targetId: "editor-container",
      textKey: "tour_editor",
      x: ws.left + Math.max(14, (ws.width - cardW) / 2),
      y: Math.round(h * 0.38),
      highlightPad: -24,
    },
    {
      targetId: "btn-export-menu",
      textKey: "tour_export",
      x: ws.left + 18,
      y: Math.max(Math.round(h * 0.74), h - 140),
    },
    {
      targetId: "chat-input",
      textKey: "tour_ai",
      x: Math.max(ws.left + 18, ws.right - cardW - 18),
      y: Math.round(h * 0.56),
    },
  ];

  const ns = "http://www.w3.org/2000/svg";

  for (const item of items) {
    const targetEl = document.getElementById(item.targetId);
    if (!targetEl) continue;
    const rawRect = targetEl.getBoundingClientRect();
    const pad = item.highlightPad ?? 4;
    const tRect = {
      left: rawRect.left - pad,
      top: rawRect.top - pad,
      right: rawRect.right + pad,
      bottom: rawRect.bottom + pad,
      width: rawRect.width + pad * 2,
      height: rawRect.height + pad * 2,
    };

    const card = document.createElement("div");
    card.className = "tour-card";
    card.style.width = `${cardW}px`;
    card.style.left = `${Math.max(12, Math.min(w - cardW - 12, item.x))}px`;
    card.style.top = `${Math.max(12, Math.min(h - 90, item.y))}px`;
    card.textContent = tr(item.textKey);
    cardsBox.appendChild(card);

    const cRect = card.getBoundingClientRect();
    const p1 = getBoxAnchor(cRect, tRect);
    const p2 = getBoxAnchor(tRect, cRect);

    const box = document.createElementNS(ns, "rect");
    box.setAttribute("x", String(tRect.left));
    box.setAttribute("y", String(tRect.top));
    box.setAttribute("width", String(Math.max(10, tRect.width)));
    box.setAttribute("height", String(Math.max(10, tRect.height)));
    box.setAttribute("rx", "6");
    box.setAttribute("fill", "rgba(255,255,255,0.06)");
    box.setAttribute("stroke", "rgba(255,255,255,0.85)");
    box.setAttribute("stroke-width", "1.5");
    box.setAttribute("stroke-dasharray", "5,4");
    svg.appendChild(box);

    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", String(p1.x));
    line.setAttribute("y1", String(p1.y));
    line.setAttribute("x2", String(p2.x));
    line.setAttribute("y2", String(p2.y));
    line.setAttribute("stroke", "#FFFFFF");
    line.setAttribute("stroke-width", "1.8");
    line.setAttribute("stroke-dasharray", "6,4");
    svg.appendChild(line);

    const dot = document.createElementNS(ns, "circle");
    dot.setAttribute("cx", String(p2.x));
    dot.setAttribute("cy", String(p2.y));
    dot.setAttribute("r", "3.5");
    dot.setAttribute("fill", "#FFFFFF");
    svg.appendChild(dot);
  }
}

function startFeatureTour() {
  document.getElementById("sidebar-left").classList.remove("collapsed");
  document.getElementById("sidebar-right").classList.remove("collapsed");
  document.getElementById("tour-overlay").classList.remove("hidden");
  setTimeout(renderTourOverlay, 180);
}

function closeFeatureTour() {
  const overlay = document.getElementById("tour-overlay");
  if (overlay.classList.contains("hidden")) return;
  overlay.classList.add("hidden");
  if (!state.config.has_seen_tour) {
    state.config.has_seen_tour = true;
    window.pywebview.api.mark_tour_seen();
  }
}

function bindEvents() {
  document.getElementById("btn-toggle-left").onclick = () => {
    document.getElementById("sidebar-left").classList.toggle("collapsed");
  };
  document.getElementById("btn-toggle-right").onclick = () => {
    document.getElementById("sidebar-right").classList.toggle("collapsed");
  };

  document.getElementById("note-title-input").addEventListener("input", () => {
    state.dirty = true;
    updateSaveBadge();
  });

  document.getElementById("btn-save-note").onclick = saveCurrentNote;

  document.getElementById("btn-exit-cancel").onclick = () => {
    document.getElementById("modal-close-confirm").classList.add("hidden");
  };

  document.getElementById("btn-exit-discard").onclick = async () => {
    await window.pywebview.api.confirm_exit();
  };

  document.getElementById("btn-exit-save").onclick = async () => {
    await saveCurrentNote();
    await window.pywebview.api.confirm_exit();
  };

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveCurrentNote();
    }
  });

  document.getElementById("btn-new-note").onclick = async () => {
    if (!isBridgeReady()) return;
    if (state.dirty) await saveCurrentNote();
    const res = await window.pywebview.api.create_note(tr("untitled_note"));
    state.notes = res.notes;
    loadBundle(res.active_bundle);
  };

  document.getElementById("btn-add-shared-folder").onclick = async () => {
    if (!isBridgeReady()) return;
    const res = await window.pywebview.api.add_shared_folder();
    state.sharedFolders = res.shared_folders;
    renderFolderList("shared-folder-list", state.sharedFolders, removeSharedFolderHandler);
    if (state.activeNoteId) {
      const st = await window.pywebview.api.check_sync_status(state.activeNoteId);
      updateSyncButton(st);
    }
  };

  document.getElementById("btn-bind-note-folder").onclick = async () => {
    if (!state.activeNoteId || !isBridgeReady()) return;
    const res = await window.pywebview.api.bind_note_folder(state.activeNoteId);
    state.noteFolders = res.folders;
    renderFolderList("note-folder-list", state.noteFolders, unbindNoteFolderHandler);
    updateSyncButton(res.sync_status);
  };

  document.getElementById("btn-sync").onclick = async () => {
    if (!state.activeNoteId) return;
    if (state.dirty) await saveCurrentNote();
    const btn = document.getElementById("btn-sync");
    if (btn.dataset.needsWarning === "1") {
      const ok = confirm(
        tr("sync_warn_large", {
          files: btn.dataset.totalFiles,
          mb: btn.dataset.totalMb,
        })
      );
      if (!ok) return;
    }
    btn.disabled = true;
    const res = await window.pywebview.api.start_sync(state.activeNoteId);
    if (!res.started) {
      btn.disabled = false;
      if (res.error === "missing_api_key") openSettingsModal();
      else if (res.error === "no_folders_bound") alert(tr("no_folders_bound"));
    }
  };

  document.getElementById("btn-cancel-sync").onclick = () => {
    window.pywebview.api.cancel_sync();
  };

  document.querySelectorAll(".scope-btn").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".scope-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.fileTypeFilter = btn.dataset.scope || "";
    };
  });

  function setPendingChatImage(dataUrl) {
    state.pendingChatImage = dataUrl || null;
    const wrap = document.getElementById("chat-image-preview-wrap");
    const img = document.getElementById("chat-image-preview");
    if (state.pendingChatImage) {
      img.src = state.pendingChatImage;
      wrap.classList.remove("hidden");
    } else {
      img.src = "";
      wrap.classList.add("hidden");
    }
  }

  document.getElementById("btn-attach-image").onclick = () => {
    document.getElementById("chat-image-file").click();
  };

  document.getElementById("chat-image-file").onchange = (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setPendingChatImage(reader.result);
    reader.readAsDataURL(file);
    e.target.value = "";
  };

  document.getElementById("btn-remove-chat-image").onclick = () => {
    setPendingChatImage(null);
  };

  document.getElementById("chat-input").addEventListener("paste", (e) => {
    const items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        e.preventDefault();
        const blob = item.getAsFile();
        if (!blob) return;
        const reader = new FileReader();
        reader.onload = () => setPendingChatImage(reader.result);
        reader.readAsDataURL(blob);
        break;
      }
    }
  });

  async function sendQuestion() {
    const input = document.getElementById("chat-input");
    const rawQ = input.value.trim();
    const attachedImg = state.pendingChatImage;
    if ((!rawQ && !attachedImg) || !state.activeNoteId) return;
    const q = rawQ || tr("image_default_prompt");
    const sendBtn = document.getElementById("btn-send-chat");
    if (sendBtn.disabled) return;

    const box = document.getElementById("chat-messages");
    const userDiv = document.createElement("div");
    userDiv.className = "msg-user";
    userDiv.textContent = attachedImg ? `${tr("image_prefix")} ${q}` : q;
    box.appendChild(userDiv);

    state.streamingBuffer = "";
    state.streamingMsgEl = createAssistantMessageEl("");
    box.appendChild(state.streamingMsgEl);
    box.scrollTop = box.scrollHeight;

    input.value = "";
    setPendingChatImage(null);
    sendBtn.disabled = true;

    const res = await window.pywebview.api.ask_question(
      state.activeNoteId,
      q,
      state.fileTypeFilter || null,
      attachedImg
    );
    if (!res.started) {
      sendBtn.disabled = false;
      state.streamingMsgEl.remove();
      state.streamingMsgEl = null;
      if (res.error === "missing_api_key") openSettingsModal();
      else if (res.error === "no_folders_bound") alert(tr("no_folders_bound"));
    }
  }

  document.getElementById("btn-send-chat").onclick = sendQuestion;
  document.getElementById("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQuestion();
    }
  });

  document.getElementById("btn-clear-chat").onclick = async () => {
    if (!state.activeNoteId) return;
    await window.pywebview.api.clear_chat(state.activeNoteId);
    document.getElementById("chat-messages").innerHTML = "";
  };

  document.getElementById("btn-summarize-file").onclick = async () => {
    if (!state.activeNoteId) return;
    const files = await window.pywebview.api.list_indexed_files(state.activeNoteId);
    const ul = document.getElementById("summarize-file-list");
    ul.innerHTML = "";
    if (!files.length) {
      const li = document.createElement("li");
      li.textContent = tr("no_indexed_files");
      ul.appendChild(li);
    } else {
      for (const f of files) {
        const li = document.createElement("li");
        li.textContent = f.name;
        li.onclick = async () => {
          document.getElementById("modal-summarize").classList.add("hidden");
          const box = document.getElementById("chat-messages");
          const u = document.createElement("div");
          u.className = "msg-user";
          u.textContent = `${tr("summary_prefix")} ${f.name}`;
          box.appendChild(u);

          state.streamingBuffer = "";
          state.streamingMsgEl = createAssistantMessageEl("");
          box.appendChild(state.streamingMsgEl);
          document.getElementById("btn-send-chat").disabled = true;

          const res = await window.pywebview.api.summarize_file(state.activeNoteId, f.file_path);
          if (!res.started) {
            document.getElementById("btn-send-chat").disabled = false;
            state.streamingMsgEl.remove();
            state.streamingMsgEl = null;
          }
        };
        ul.appendChild(li);
      }
    }
    document.getElementById("modal-summarize").classList.remove("hidden");
  };

  document.getElementById("btn-close-summarize").onclick = () => {
    document.getElementById("modal-summarize").classList.add("hidden");
  };

  document.getElementById("btn-open-notes-dir").onclick = () => {
    window.pywebview.api.open_notes_folder();
  };

  document.getElementById("btn-export-menu").onclick = (e) => {
    e.stopPropagation();
    document.getElementById("export-dropdown").classList.toggle("hidden");
  };

  document.addEventListener("click", () => {
    document.getElementById("export-dropdown").classList.add("hidden");
  });

  document.querySelectorAll(".export-item").forEach((btn) => {
    btn.onclick = async () => {
      document.getElementById("export-dropdown").classList.add("hidden");
      if (state.dirty) await saveCurrentNote();
      const fmt = btn.dataset.fmt;
      if (fmt === "pdf") {
        window.print();
      } else {
        await window.pywebview.api.export_note(state.activeNoteId, fmt);
      }
    };
  });

  document.getElementById("btn-open-settings").onclick = openSettingsModal;
  document.getElementById("btn-close-settings").onclick = () => {
    document.getElementById("modal-settings").classList.add("hidden");
  };

  document.getElementById("set-provider").onchange = () => {
    const p = document.getElementById("set-provider").value;
    if (p === "ollama") {
      const picked = pickDefaultOllamaModels(state.ollamaStatus.models);
      document.getElementById("set-chat-model").value = picked.chat;
      document.getElementById("set-embed-model").value = picked.embed;
      document.getElementById("set-base-url").value = "http://localhost:11434/v1";
    } else if (p === "gemini") {
      document.getElementById("set-chat-model").value = "gemini-3.5-flash-lite";
      document.getElementById("set-embed-model").value = "gemini-embedding-001";
      document.getElementById("set-base-url").value = "";
    }
    updateSettingsHints();
  };

  document.getElementById("btn-pick-notes-dir").onclick = async () => {
    const dir = await window.pywebview.api.pick_notes_dir();
    if (dir) document.getElementById("set-notes-dir").value = dir;
  };

  document.getElementById("btn-save-settings").onclick = async () => {
    const res = await window.pywebview.api.save_settings({
      language: document.getElementById("set-language").value,
      provider: document.getElementById("set-provider").value,
      api_key: document.getElementById("set-api-key").value,
      chat_model: document.getElementById("set-chat-model").value,
      embed_model: document.getElementById("set-embed-model").value,
      base_url: document.getElementById("set-base-url").value,
      notes_dir: document.getElementById("set-notes-dir").value,
      enable_pdf_vision: document.getElementById("set-pdf-vision").checked,
    });
    state.config = res.config;
    state.t = res.translations;
    state.ollamaStatus = res.ollama_status;
    applyTranslations();
    document.getElementById("modal-settings").classList.add("hidden");
  };

  document.getElementById("btn-open-aistudio").onclick = openApiGuideAndLaunch;
  document.getElementById("btn-settings-aistudio").onclick = openApiGuideAndLaunch;

  document.getElementById("btn-guide-reopen").onclick = () => {
    window.pywebview.api.open_external_url("https://aistudio.google.com/apikey");
  };

  document.getElementById("btn-guide-done").onclick = () => {
    document.getElementById("modal-api-guide").classList.add("hidden");
  };

  document.getElementById("btn-show-tour").onclick = () => {
    document.getElementById("modal-settings").classList.add("hidden");
    startFeatureTour();
  };

  document.getElementById("tour-overlay").onclick = closeFeatureTour;
  window.addEventListener("resize", renderTourOverlay);

  document.getElementById("btn-onboard-save-api").onclick = async () => {
    const key = document.getElementById("onboard-api-key").value.trim();
    if (!key) return;
    const res = await window.pywebview.api.save_settings({
      provider: "gemini",
      api_key: key,
      chat_model: "gemini-3.5-flash-lite",
      embed_model: "gemini-embedding-001",
      base_url: "",
    });
    state.config = res.config;
    document.getElementById("modal-onboarding").classList.add("hidden");
    if (!state.config.has_seen_tour) startFeatureTour();
  };

  document.getElementById("btn-onboard-use-ollama").onclick = async () => {
    const status = await window.pywebview.api.check_ollama();
    state.ollamaStatus = status;
    if (!status.running) {
      document.getElementById("onboard-ollama-status").textContent = tr("ollama_not_detected");
      return;
    }
    const picked = pickDefaultOllamaModels(status.models);
    const res = await window.pywebview.api.save_settings({
      provider: "ollama",
      chat_model: picked.chat,
      embed_model: picked.embed,
      base_url: "http://localhost:11434/v1",
    });
    state.config = res.config;
    document.getElementById("modal-onboarding").classList.add("hidden");
    if (!state.config.has_seen_tour) startFeatureTour();
  };

  document.getElementById("btn-onboard-skip").onclick = () => {
    document.getElementById("modal-onboarding").classList.add("hidden");
    if (!state.config.has_seen_tour) startFeatureTour();
  };
}

function isBridgeReady() {
  return Boolean(
    window.pywebview &&
    window.pywebview.api &&
    typeof window.pywebview.api.get_initial_state === "function"
  );
}

async function bootstrap() {
  if (state.bootstrapped) return;
  if (!isBridgeReady()) return;
  state.bootstrapped = true;

  try {
    initEditor();
  } catch (err) {
    alert("編輯器載入失敗：" + err);
  }

  try {
    const init = await window.pywebview.api.get_initial_state();
    state.config = init.config;
    state.t = init.translations;
    state.notes = init.notes;
    state.sharedFolders = init.shared_folders;
    state.assetBaseUrl = init.asset_base_url;
    state.ollamaStatus = init.ollama_status;

    applyTranslations();
    renderFolderList("shared-folder-list", state.sharedFolders, removeSharedFolderHandler);
    loadBundle(init.active_bundle);

    if (init.needs_onboarding) {
      document.getElementById("onboard-ollama-status").textContent = state.ollamaStatus.running
        ? tr("ollama_detected")
        : tr("ollama_not_detected");
      document.getElementById("modal-onboarding").classList.remove("hidden");
    } else if (!state.config.has_seen_tour) {
      startFeatureTour();
    }
  } catch (err) {
    alert("初始化資料失敗：" + err);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  if (isBridgeReady()) {
    bootstrap();
  } else {
    window.addEventListener("pywebviewready", bootstrap, { once: true });
    const timer = setInterval(() => {
      if (isBridgeReady()) {
        clearInterval(timer);
        bootstrap();
      }
    }, 50);
    setTimeout(() => clearInterval(timer), 8000);
  }
});