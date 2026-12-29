(() => {
  const state = {
    cfg: {},
    outputRoot: "",
    vaultFiles: [],
    vaultFilter: "",
    selectedFile: null,
    activeJob: null,
    translationPoll: null,
    dlPollTimer: null,
    livePollTimer: null,
    ttsPoll: null,
    narPollTimer: null,
    edPollTimer: null,
    activeEditId: null,
    extraSubLangs: new Set([]),
    activeViewLang: "vi",
    activeVariantDiskPath: null,
    trInputTab: "url",

    // Global Unlimited Navigation Back / Forward Stack
    currentWs: "creator",
    currentTtsSubTab: "video",
    currentCreatorTab: "c-plan",
    liveSourceMode: "live_url_relay",
    liveUploadedLogoPath: "",
    savedLiveNicks: [],
    navBackStack: [],
    navFwdStack: [],
    suppressNavPush: false,

    // Interactive Video Editor Layers & Unlimited Undo/Redo + Render Version Rollback
    edTool: "blur", // blur | mosaic | delogo | solid_bar | move
    eraseRegions: [], // [{id, x, y, w, h, mode, blur_strength}]
    logoLayers: [],   // [{id, name, logo_path, preview_url, imgObj, x, y, scale_pct, opacity}]
    selectedItem: null, // {kind: 'logo'|'region', id}
    edMirror: false,
    edVertFlip: false,
    edRotate: 0,
    edFreeAngle: 0.0,
    trUploadedLogoPath: "",
    resLogoX: 0.80,
    resLogoY: 0.04,
    trCustomSrtText: "",
    spUploadedLogoPath: "",
    edUndoStack: [],
    edRedoStack: [],
    edRenderHistory: [], // [{label, videoPath, streamUrl, downloadUrl}]
    interaction: null,   // active canvas drag / resize / draw

    // Transcript & TTS Script Unlimited Undo/Redo Stacks
    segUndoStack: [],
    segRedoStack: [],
    ttsUndoStack: [],
    ttsRedoStack: [],

    // Multi-Clip Video Splicer / Cutter / Merger Studio
    spClips: [],
    spSelectedId: null,
    spUndoStack: [],
    spRedoStack: [],
    spUploadedBgmPath: "",
    spPollTimer: null,
    activeSpJobId: null,
    spPreviewStopAt: null,

    // AI Creator
    aiScenes: [],
    activeProfileId: null,
    lastBatchClips: [],
    precomputedTryOnModelPath: "",
    danceFaceSeed: 2026,
  };

  const uid = (p = "id") => `${p}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // ===========================================================================
  // HELPERS: ERROR FORMATTER, MAC FINDER REVEAL, DIRECT DOWNLOADS & 10GB+ PICKER
  // ===========================================================================
  function parseApiError(d, fallback = "Đã xảy ra lỗi xử lý.") {
    if (!d) return fallback;
    if (typeof d === "string") return d;
    if (typeof d.detail === "string") return d.detail;
    if (Array.isArray(d.detail)) {
      return d.detail.map((it) => `${(it.loc || []).join(".")}: ${it.msg}`).join(" | ");
    }
    if (d.error) return String(d.error);
    return fallback;
  }

  async function checkedRequest(url, options) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) throw new Error(parseApiError(data, `Không xử lý được yêu cầu (HTTP ${response.status}).`));
    return data;
  }

  async function removeHistoryItem(url, button, refresh, onDeleted) {
    if (button.disabled) return;
    button.disabled = true;
    try {
      await checkedRequest(url, { method: "DELETE" });
      onDeleted?.();
      await refresh();
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function clearHistory(url, reload, onDeleted) {
    try {
      const data = await checkedRequest(url, { method: "POST" });
      if (data.deleted_count) onDeleted?.();
      await Promise.all([reload(), refreshVaultData()]);
      const kept = data.skipped_count ? ` Giữ lại ${data.skipped_count} mục đang xử lý.` : "";
      showAppToast(`Đã xóa ${data.deleted_count} mục.${kept}`);
    } catch (err) {
      showAppToast(err.message, true);
    }
  }

  // Custom Toast & Modal (100% immune to embedded WebView blocking window.confirm / window.prompt)
  let _toastTimer = null;
  function showAppToast(msg, isError = false) {
    const el = document.getElementById("appToast");
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle("error", Boolean(isError));
    el.classList.remove("hidden");
    if (_toastTimer) clearTimeout(_toastTimer);
    _toastTimer = setTimeout(() => el.classList.add("hidden"), isError ? 4200 : 3000);
  }

  // Lazy metadata loader so 40-80 cards in Vault/Downloader never saturate TCP connections!
  const _lazyVidObserver =
    typeof IntersectionObserver !== "undefined"
      ? new IntersectionObserver(
          (entries, obs) => {
            entries.forEach((en) => {
              if (en.isIntersecting) {
                const v = en.target;
                if (v.getAttribute("preload") === "none") {
                  v.setAttribute("preload", "metadata");
                }
                obs.unobserve(v);
              }
            });
          },
          { rootMargin: "140px" }
        )
      : null;

  function observeLazyVideos(rootEl) {
    if (!_lazyVidObserver || !rootEl) return;
    rootEl.querySelectorAll("video[data-lazy-vid='1']").forEach((v) => _lazyVidObserver.observe(v));
  }

  function releaseMediaInCard(containerEl) {
    if (!containerEl) return;
    containerEl.querySelectorAll("video, audio").forEach((m) => {
      try {
        _lazyVidObserver?.unobserve(m);
        m.pause();
        m.removeAttribute("src");
        m.load();
      } catch (_) {}
    });
  }

  function openCustomConfirmModal(title, message, confirmLabel = "🗑️ Xoá ngay") {
    return new Promise((resolve) => {
      const backdrop = document.getElementById("appCustomModal");
      const titleEl = document.getElementById("appModalTitle");
      const msgEl = document.getElementById("appModalMessage");
      const inpEl = document.getElementById("appModalInput");
      const cancelBtn = document.getElementById("appModalCancelBtn");
      const okBtn = document.getElementById("appModalConfirmBtn");

      titleEl.textContent = title;
      msgEl.textContent = message;
      inpEl.classList.add("hidden");
      okBtn.textContent = confirmLabel;
      backdrop.classList.remove("hidden");

      const cleanup = (val) => {
        backdrop.classList.add("hidden");
        cancelBtn.onclick = null;
        okBtn.onclick = null;
        resolve(val);
      };
      cancelBtn.onclick = () => cleanup(false);
      okBtn.onclick = () => cleanup(true);
    });
  }

  function openCustomPromptModal(title, defaultValue = "", message = "Nhập tên mới (không cần gõ đuôi mở rộng):") {
    return new Promise((resolve) => {
      const backdrop = document.getElementById("appCustomModal");
      const titleEl = document.getElementById("appModalTitle");
      const msgEl = document.getElementById("appModalMessage");
      const inpEl = document.getElementById("appModalInput");
      const cancelBtn = document.getElementById("appModalCancelBtn");
      const okBtn = document.getElementById("appModalConfirmBtn");

      titleEl.textContent = title;
      msgEl.textContent = message;
      inpEl.value = defaultValue;
      inpEl.classList.remove("hidden");
      okBtn.textContent = "💾 Lưu tên mới";
      backdrop.classList.remove("hidden");
      setTimeout(() => {
        inpEl.focus();
        inpEl.select();
      }, 40);

      const cleanup = (val) => {
        backdrop.classList.add("hidden");
        inpEl.classList.add("hidden");
        cancelBtn.onclick = null;
        okBtn.onclick = null;
        inpEl.onkeydown = null;
        resolve(val);
      };
      cancelBtn.onclick = () => cleanup(null);
      okBtn.onclick = () => cleanup(inpEl.value.trim());
      inpEl.onkeydown = (ev) => {
        if (ev.key === "Enter") cleanup(inpEl.value.trim());
        else if (ev.key === "Escape") cleanup(null);
      };
    });
  }

  async function pickLocalVideo() {
    try {
      return await checkedRequest("/api/storage/pick-local-file", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "video" }),
      });
    } catch (err) {
      showAppToast(`${err.message} Bạn có thể chọn video qua trình duyệt.`, true);
      return { picked: false };
    }
  }

  async function revealPathInFinder(pathStr = null) {
    try {
      await checkedRequest("/api/storage/reveal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: pathStr }),
      });
    } catch (err) {
      showAppToast(err.message, true);
    }
  }

  async function saveToMacDownloads(pathStr, btnEl = null) {
    if (!pathStr) return showAppToast("Chưa có đường dẫn tệp để lưu.", true);
    const orig = btnEl ? btnEl.textContent : "";
    if (btnEl) btnEl.textContent = "⏳ Đang lưu...";
    try {
      const r = await fetch("/api/storage/save-to-downloads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: pathStr }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      if (btnEl) {
        btnEl.textContent = "✓ Đã lưu vào Downloads!";
        setTimeout(() => (btnEl.textContent = orig), 2000);
      }
    } catch (err) {
      if (btnEl) btnEl.textContent = orig;
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    }
  }

  function ensureOptionInSelect(sel, val, label, streamUrl = "") {
    let opt = Array.from(sel.options).find((o) => o.value === val);
    if (!opt) {
      opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      if (streamUrl) opt.dataset.stream = streamUrl;
      // The second option may be nested in <optgroup>, not a direct child of <select>.
      opt.dataset.picked = "1";
      sel.appendChild(opt);
    }
    sel.value = val;
    // Uploaded files take precedence on the server. Remove stale inputs when a new
    // file is handed across rooms or selected by Finder.
    if (sel === edVaultVideoSelect) edVideoFileInput.value = "";
    if (sel === edVaultAudioSelect) {
      document.getElementById("edBgmFileInput").value = "";
      document.getElementById("edBgmUrlInput").value = "";
    }
  }

  // ===========================================================================
  // GLOBAL UNLIMITED BACK / FORWARD NAVIGATION STACK
  // ===========================================================================
  const globalBackBtn = document.getElementById("globalBackBtn");
  const globalFwdBtn = document.getElementById("globalFwdBtn");
  const outputFolderLabel = document.getElementById("outputFolderLabel");
  const chooseFolderBtn = document.getElementById("chooseFolderBtn");
  const openFolderBtn = document.getElementById("openFolderBtn");

  function captureNavSnapshot() {
    return {
      ws: state.currentWs,
      trTab: state.trInputTab,
      ttsSub: state.currentTtsSubTab,
      cTab: state.currentCreatorTab,
      scrollY: window.scrollY || 0,
    };
  }

  function updateGlobalNavButtons() {
    globalBackBtn.disabled = state.navBackStack.length === 0;
    globalBackBtn.title = state.navBackStack.length ? `Quay lại (${state.navBackStack.length})` : "Quay lại";
    globalFwdBtn.disabled = state.navFwdStack.length === 0;
  }

  function pushNavHistory() {
    if (state.suppressNavPush) return;
    const snap = captureNavSnapshot();
    const last = state.navBackStack[state.navBackStack.length - 1];
    if (last && last.ws === snap.ws && last.trTab === snap.trTab && last.ttsSub === snap.ttsSub && last.cTab === snap.cTab) return;
    state.navBackStack.push(snap);
    state.navFwdStack = [];
    updateGlobalNavButtons();
  }

  function applyNavSnapshot(snap) {
    state.suppressNavPush = true;
    try {
      switchWorkspace(snap.ws, false);
      if (snap.trTab) switchTranslatorTab(snap.trTab, false);
      if (snap.ttsSub) switchTtsSubTab(snap.ttsSub, false);
      if (snap.cTab) switchCreatorTab(snap.cTab, false);
      setTimeout(() => window.scrollTo({ top: snap.scrollY || 0, behavior: "smooth" }), 50);
    } finally {
      state.suppressNavPush = false;
      updateGlobalNavButtons();
    }
  }

  globalBackBtn.addEventListener("click", () => {
    if (!state.navBackStack.length) return;
    state.navFwdStack.push(captureNavSnapshot());
    const prev = state.navBackStack.pop();
    applyNavSnapshot(prev);
  });

  globalFwdBtn.addEventListener("click", () => {
    if (!state.navFwdStack.length) return;
    state.navBackStack.push(captureNavSnapshot());
    const nxt = state.navFwdStack.pop();
    applyNavSnapshot(nxt);
  });

  // Each workspace keeps its own sections and their form values when collapsed.
  document.querySelectorAll("[data-toggle-panels]").forEach(button => {
    const panels = Array.from(button.closest(".ws-pane").querySelectorAll(".tool-panel"));
    const anyOpen = () => panels.some(panel => panel.open);
    const update = () => {
      button.textContent = anyOpen() ? "Thu gọn tất cả" : "Mở tất cả";
    };
    button.addEventListener("click", () => {
      const open = !anyOpen();
      panels.forEach(panel => { panel.open = open; });
      update();
    });
    panels.forEach(panel => panel.addEventListener("toggle", update));
    update();
  });

  function switchWorkspace(ws, recordHistory = true) {
    if (recordHistory && ws !== state.currentWs) pushNavHistory();
    state.currentWs = ws;
    document.querySelectorAll(".super-nav .ws-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.ws === ws);
      b.setAttribute("aria-pressed", String(b.dataset.ws === ws));
    });
    const tools = document.getElementById("studioTools");
    const selected = tools.querySelector(".ws-btn.active span");
    document.getElementById("studioToolsLabel").textContent = selected?.textContent || "Công cụ";
    tools.classList.toggle("is-current", Boolean(selected));
    closeStudioMenus();
    document.querySelectorAll(".ws-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `ws-${ws}`);
    });
    if (["vault", "editor", "splicer", "livepub", "translator", "tts", "dramahub"].includes(ws)) {
      refreshVaultData();
    }
    if (ws === "editor") {
      setTimeout(syncCanvasSize, 80);
    }
    if (ws === "tts") {
      loadTtsHistory();
    }
    if (ws === "creator") {
      loadAiCreatorHistory();
    }
    if (recordHistory) window.scrollTo?.({ top: 0, behavior: "instant" });
    if (ws === "livepub") {
      loadSavedLiveNicks();
      loadLiveSessions();
      loadPubHistory();
      loadTelegramHub();
    }
  }

  function closeStudioMenus(except) {
    document.querySelectorAll(".studio-menu[open]").forEach(menu => {
      if (menu !== except) menu.open = false;
    });
  }
  document.addEventListener("click", ev => {
    closeStudioMenus(ev.target.closest?.("summary")?.closest(".studio-menu"));
  });
  document.addEventListener("focusin", ev => closeStudioMenus(ev.target.closest?.(".studio-menu")));
  document.getElementById("studioHome").addEventListener("click", () => {
    if (state.currentWs !== "creator" || state.currentCreatorTab !== "c-plan") pushNavHistory();
    switchWorkspace("creator", false);
    switchCreatorTab("c-plan", false);
    window.scrollTo?.({ top: 0, behavior: "instant" });
  });

  document.querySelectorAll(".super-nav .ws-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchWorkspace(btn.dataset.ws, true));
  });

  chooseFolderBtn.addEventListener("click", async () => {
    chooseFolderBtn.disabled = true;
    try {
      const d = await checkedRequest("/api/storage/choose-folder", { method: "POST" });
      if (d.output_root) {
        state.outputRoot = d.output_root;
        outputFolderLabel.textContent = `📂 ${d.output_root}`;
        refreshVaultData();
      }
    } catch (_) {
      const manual = await openCustomPromptModal(
        "📁 Đổi thư mục lưu tệp trên máy",
        state.outputRoot,
        "Nhập đường dẫn đầy đủ đến thư mục lưu tệp"
      );
      if (manual && manual.trim()) {
        try {
          const d2 = await checkedRequest("/api/storage/set-folder", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: manual.trim() }),
          });
          state.outputRoot = d2.output_root;
          outputFolderLabel.textContent = `📂 ${d2.output_root}`;
          refreshVaultData();
        } catch (err) {
          showAppToast(err.message, true);
        }
      }
    } finally {
      chooseFolderBtn.disabled = false;
    }
  });
  openFolderBtn.addEventListener("click", () => revealPathInFinder(null));

  const quickCleanCacheTopBtn = document.getElementById("quickCleanCacheTopBtn");
  if (quickCleanCacheTopBtn) {
    quickCleanCacheTopBtn.addEventListener("click", async () => {
      quickCleanCacheTopBtn.disabled = true;
      const origTxt = quickCleanCacheTopBtn.textContent;
      quickCleanCacheTopBtn.textContent = "⏳ Đang dọn...";
      try {
        const r = await fetch("/api/storage/clean-cache", { method: "POST" });
        const d = await r.json();
        if (r.ok) {
          showAppToast(`⚡ Đã dọn sạch tệp tạm (giải phóng ${d.freed_mb ?? 0} MB)!`);
          refreshVaultData();
        } else {
          showAppToast(parseApiError(d), true);
        }
      } catch (err) {
        showAppToast(err.message || "Không thể dọn tệp tạm.", true);
      } finally {
        quickCleanCacheTopBtn.textContent = origTxt;
        quickCleanCacheTopBtn.disabled = false;
      }
    });
  }

  // Phím tắt chuyển nhanh 9 Phòng (Option/Alt + 1..9) & Escape đóng hộp thoại
  const _WS_SHORTCUT_ORDER = ["downloader", "translator", "tts", "splicer", "editor", "creator", "livepub", "vault", "dramahub"];
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      const menu = document.querySelector(".studio-menu[open]");
      if (menu) {
        closeStudioMenus();
        menu.querySelector("summary").focus();
        return;
      }
      ["aiHubModal", "capcutHubModal"].forEach((mid) => {
        const m = document.getElementById(mid);
        if (m && !m.classList.contains("hidden")) m.classList.add("hidden");
      });
      const cancelCustom = document.getElementById("appModalCancelBtn");
      const customWrap = document.getElementById("appCustomModal");
      if (customWrap && !customWrap.classList.contains("hidden") && cancelCustom) cancelCustom.click();
      return;
    }
    if (ev.altKey && !ev.metaKey && !ev.ctrlKey && /^Digit[1-9]$/.test(ev.code)) {
      const tag = (document.activeElement?.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || document.activeElement?.isContentEditable) return;
      const idx = parseInt(ev.code.slice(5), 10) - 1;
      const targetWs = _WS_SHORTCUT_ORDER[idx];
      if (targetWs) {
        ev.preventDefault();
        switchWorkspace(targetWs, true);
      }
    }
  });

  // ===========================================================================
  // VAULT DATA SYNC (VIDEO & AUDIO DROPDOWNS ACROSS ALL ROOMS)
  // ===========================================================================
  const vaultGrid = document.getElementById("vaultGrid");
  const trVaultVideoSelect = document.getElementById("trVaultVideoSelect");
  const narVaultVideoSelect = document.getElementById("narVaultVideoSelect");
  const edVaultVideoSelect = document.getElementById("edVaultVideoSelect");
  const edVaultAudioSelect = document.getElementById("edVaultAudioSelect");
  const spVaultSelect = document.getElementById("spVaultSelect");
  const spBgmVaultSelect = document.getElementById("spBgmVaultSelect");
  const ssVid1Select = document.getElementById("ssVid1Select");
  const ssVid2Select = document.getElementById("ssVid2Select");
  const liveVideosSelect = document.getElementById("liveVideosSelect");
  const pubVideoSelect = document.getElementById("pubVideoSelect");

  let vaultRequest = 0;
  async function refreshVaultData() {
    const request = ++vaultRequest;
    try {
      const q = state.vaultFilter ? `?category=${state.vaultFilter}` : "";
      const d = await checkedRequest(`/api/storage/info${q}`);
      if (request !== vaultRequest) return;
      const allResp = q ? await checkedRequest("/api/storage/info") : d;
      if (request !== vaultRequest) return;
      state.outputRoot = d.output_root;
      outputFolderLabel.textContent = `📂 ${d.output_root}`;
      state.vaultFiles = d.files || [];
      const fullList = allResp.files || [];
      const allVideos = fullList.filter((f) => f.media_type === "video");
      const allAudios = fullList.filter((f) => f.media_type === "audio");

      const finVideos = allVideos.filter((v) => v.category === "finished");
      const otherVideos = allVideos.filter((v) => v.category !== "finished");
      const fillVideoSelect = (sel, placeholder) => {
        const prev = sel.value;
        const picked = sel.selectedOptions[0];
        sel.innerHTML = placeholder ? `<option value="">${placeholder}</option>` : "";
        if (finVideos.length) {
          const ogFin = document.createElement("optgroup");
          ogFin.label = "⭐ VIDEO ĐÃ LÀM (Mở Chỉnh Sửa Tiếp)";
          finVideos.forEach((v) => {
            const opt = document.createElement("option");
            opt.value = v.abs_path;
            opt.dataset.stream = v.stream_url;
            const tag = v.meta?.origin_label ? `${v.meta.origin_label} • ` : "⭐ ";
            opt.textContent = `${tag}${v.name} (${v.size_mb} MB)`;
            if (v.abs_path === prev) opt.selected = true;
            ogFin.appendChild(opt);
          });
          sel.appendChild(ogFin);
        }
        if (otherVideos.length) {
          const ogOth = document.createElement("optgroup");
          ogOth.label = "📂 Video Tải Về & Tệp Nguyên Liệu Khác";
          otherVideos.forEach((v) => {
            const opt = document.createElement("option");
            opt.value = v.abs_path;
            opt.dataset.stream = v.stream_url;
            opt.textContent = `[${v.subfolder.slice(3)}] ${v.name} (${v.size_mb} MB)`;
            if (v.abs_path === prev) opt.selected = true;
            ogOth.appendChild(opt);
          });
          sel.appendChild(ogOth);
        }
        if (prev && picked?.dataset.picked && !allVideos.some(v => v.abs_path === prev)) {
          sel.appendChild(picked);
          sel.value = prev;
        }
      };

      fillVideoSelect(trVaultVideoSelect, "-- Chọn Video từ Kho Tệp Đã Lưu --");
      fillVideoSelect(narVaultVideoSelect, "-- Chọn Video có sẵn trong Kho Tệp --");
      fillVideoSelect(edVaultVideoSelect, "-- Chọn Video từ Kho Tệp Đã Lưu --");
      if (spVaultSelect) fillVideoSelect(spVaultSelect, "-- Chọn Video đã lưu trong Kho Tệp --");
      if (ssVid1Select) fillVideoSelect(ssVid1Select, "-- Chọn Video 1 (Chính) --");
      if (ssVid2Select) fillVideoSelect(ssVid2Select, "-- Chọn Video 2 (Phụ / Cam PiP) --");
      fillVideoSelect(pubVideoSelect, "-- Chọn Video cần Đăng Tự Động --");
      const dhAutoVaultSelect = document.getElementById("dhAutoVaultSelect");
      if (dhAutoVaultSelect) fillVideoSelect(dhAutoVaultSelect, "-- Hoặc chọn Video có sẵn từ Kho tệp --");
      const dhPosterVaultVideoSelect = document.getElementById("dhPosterVaultVideoSelect");
      if (dhPosterVaultVideoSelect) fillVideoSelect(dhPosterVaultVideoSelect, "-- Nền Studio mặc định hoặc lấy từ ảnh tải lên --");

      fetch("/api/storage/stats")
        .then((rs) => (rs.ok ? rs.json() : null))
        .then((st) => {
          const lbl = document.getElementById("vaultDiskStatsLbl");
          if (st && lbl) lbl.textContent = `📦 Kho: ${st.vault_mb} MB • Nháp tạm: ${st.temp_cache_mb} MB`;
        })
        .catch(() => {});

      const prevAud = edVaultAudioSelect.value;
      const pickedAudio = edVaultAudioSelect.selectedOptions[0];
      edVaultAudioSelect.innerHTML = `<option value="">-- Chọn Nhạc / Giọng TTS trong Kho --</option>`;
      const prevSpAud = spBgmVaultSelect ? spBgmVaultSelect.value : "";
      if (spBgmVaultSelect) spBgmVaultSelect.innerHTML = `<option value="">-- Hoặc chọn Nhạc / TTS trong Kho --</option>`;
      allAudios.forEach((a) => {
        const opt = document.createElement("option");
        opt.value = a.abs_path;
        opt.textContent = `[${a.subfolder.slice(3)}] ${a.name} (${a.size_mb} MB)`;
        if (a.abs_path === prevAud) opt.selected = true;
        edVaultAudioSelect.appendChild(opt);
        if (spBgmVaultSelect) {
          const opt2 = opt.cloneNode(true);
          opt2.selected = a.abs_path === prevSpAud;
          spBgmVaultSelect.appendChild(opt2);
        }
      });

      if (prevAud && pickedAudio?.dataset.picked && !allAudios.some(a => a.abs_path === prevAud)) {
        edVaultAudioSelect.appendChild(pickedAudio);
        edVaultAudioSelect.value = prevAud;
      }
      const prevMulti = new Set(Array.from(liveVideosSelect.selectedOptions).map((o) => o.value));
      liveVideosSelect.innerHTML = "";
      const dhBatchMulti = document.getElementById("dhBatchVaultMultiSelect");
      const prevDhMulti = dhBatchMulti ? new Set(Array.from(dhBatchMulti.selectedOptions).map((o) => o.value)) : new Set();
      if (dhBatchMulti) dhBatchMulti.innerHTML = "";
      allVideos.forEach((v, idx) => {
        const opt = document.createElement("option");
        opt.value = v.abs_path;
        opt.textContent = `${v.name} (${v.size_mb} MB)`;
        if (prevMulti.has(v.abs_path) || (!prevMulti.size && idx === 0)) opt.selected = true;
        liveVideosSelect.appendChild(opt);
        if (dhBatchMulti) {
          const optDh = document.createElement("option");
          optDh.value = v.abs_path;
          optDh.textContent = `${v.name} (${v.size_mb} MB)`;
          if (prevDhMulti.has(v.abs_path)) optDh.selected = true;
          dhBatchMulti.appendChild(optDh);
        }
      });

      renderVaultGrid();
    } catch (err) {
      if (request === vaultRequest) showAppToast(`Không tải được Kho Tệp. ${err.message}`, true);
    }
  }

  function sendVideoToTranslator(absPath, titleLabel) {
    switchWorkspace("translator", true);
    switchTranslatorTab("file", false);
    state.selectedFile = null;
    setTimeout(() => {
      if (absPath) ensureOptionInSelect(trVaultVideoSelect, absPath, titleLabel);
      const banner = document.getElementById("trSelectedBanner");
      if (banner) {
        banner.textContent = `✅ Đã nạp video: "${titleLabel}" — Hãy chọn Ngôn ngữ muốn dịch/sub ở mục (2) bên dưới rồi bấm "🚀 Bắt đầu"!`;
        banner.classList.remove("hidden");
      }
      document.getElementById("ws-translator").scrollIntoView({ behavior: "smooth", block: "start" });
    }, 100);
  }

  function sendVideoToEditor(absPath, streamUrl, label = "") {
    switchWorkspace("editor", true);
    setTimeout(() => {
      if (absPath) ensureOptionInSelect(edVaultVideoSelect, absPath, label || absPath.split(/[\\/]/).pop(), streamUrl);
      loadEditorPreviewFromStream(streamUrl, absPath, label);
    }, 120);
  }

  function sendVideoToNarrator(absPath, label = "") {
    switchWorkspace("tts", true);
    switchTtsSubTab("video", false);
    setTimeout(() => {
      if (absPath) {
        ensureOptionInSelect(narVaultVideoSelect, absPath, label || absPath.split(/[\\/]/).pop());
        document.getElementById("narVideoFileInput").value = "";
        document.getElementById("narVideoUrlInput").value = "";
      }
      const sc = document.getElementById("narScriptInput");
      sc.focus();
      document.getElementById("ttsPanelVideo").scrollIntoView({ behavior: "smooth", block: "start" });
    }, 120);
  }

  const vaultPageSize = 24;
  let vaultPage = 0;
  let vaultPageFilter = "";
  function renderVaultGrid() {
    const qTxt = (document.getElementById("vaultSearchInput")?.value || "").trim().toLowerCase();
    const filtered = qTxt
      ? state.vaultFiles.filter((f) => f.name.toLowerCase().includes(qTxt) || f.subfolder.toLowerCase().includes(qTxt))
      : state.vaultFiles;
    const filter = JSON.stringify([state.vaultFilter, qTxt]);
    if (filter !== vaultPageFilter) vaultPage = 0;
    vaultPageFilter = filter;
    const pages = Math.max(1, Math.ceil(filtered.length / vaultPageSize));
    vaultPage = Math.min(Math.max(0, vaultPage), pages - 1);
    const start = vaultPage * vaultPageSize;
    const end = Math.min(filtered.length, start + vaultPageSize);
    document.getElementById("vaultPagination").hidden = pages <= 1;
    document.getElementById("vaultPageLabel").textContent = `${start + 1}–${end} / ${filtered.length} tệp · Trang ${vaultPage + 1}/${pages}`;
    document.getElementById("vaultPrevBtn").disabled = vaultPage === 0;
    document.getElementById("vaultNextBtn").disabled = vaultPage === pages - 1;
    releaseMediaInCard(vaultGrid);
    if (!filtered.length) {
      vaultGrid.innerHTML = `<p class="empty-text">${qTxt ? "Không tìm thấy tệp nào khớp từ khoá tìm kiếm." : "Chưa có tệp nào trong ngăn này."}</p>`;
      return;
    }
    vaultGrid.innerHTML = "";
    filtered.slice(start, end).forEach((f) => {
      const card = document.createElement("div");
      card.className = "dl-card";
      let mediaHtml = "";
      if (f.media_type === "video") {
        mediaHtml = `<video controls preload="none" data-lazy-vid="1" playsinline src="${f.stream_url}"></video>`;
      } else if (f.media_type === "image") {
        mediaHtml = `<img src="${f.stream_url}" style="width:100%;max-height:200px;object-fit:contain;border-radius:9px;background:#000;" />`;
      } else if (f.media_type === "audio") {
        mediaHtml = `<audio controls preload="metadata" src="${f.stream_url}" style="width:100%;"></audio>`;
      }

      const isFinishedItem = f.category === "finished";
      const originBadgeTxt = isFinishedItem ? (f.meta?.origin_label || "⭐ Video Đã Làm") : f.subfolder;
      const hasSrtBadge = f.meta?.has_srt ? ` <span style="color:#6ee7b7;font-size:11px;font-weight:700;">• 💬 Có Sub .SRT</span>` : "";
      const jobIdMeta = f.meta?.job_id || "";
      card.innerHTML = `
        <div class="dl-card-top">
          <span class="dl-plat-tag" ${isFinishedItem ? 'style="background:rgba(245,158,11,0.22);color:#fef08a;border:1px solid rgba(250,204,21,0.45);"' : ""}>${escapeHtml(originBadgeTxt)}${hasSrtBadge}</span>
          <span class="dl-res-tag">${f.size_mb} MB</span>
        </div>
        <div class="dl-title"></div>
        <div class="dl-preview-media">${mediaHtml}</div>
        <div class="dl-btn-row">
          ${
            f.media_type === "video"
              ? `${jobIdMeta ? `<button type="button" class="btn-probe v-open-job" style="padding:5px 10px;font-size:12px;border-color:#facc15;color:#fef08a;">📝 Mở Sửa Sub / Giọng / Khung</button>` : ""}
                 <button type="button" class="btn-send-tr v-edit" ${isFinishedItem ? 'style="border-color:rgba(250,204,21,0.65);color:#fef08a;font-weight:700;"' : ""}>✏️ ${isFinishedItem ? "Chỉnh Sửa Tiếp (Edit Pro)" : "Đóng Khung / Edit Pro"}</button>
                 <button type="button" class="btn-send-tr v-capcut" style="border-color:rgba(16,185,129,0.5);color:#6ee7b7;">✂️ CapCut</button>
                 <button type="button" class="btn-send-tr v-splice">🎞️ Cắt Ghép</button>
                 <button type="button" class="btn-send-tr v-nar">🎬 Đọc & Sub</button>
                 <button type="button" class="btn-send-tr v-tr">🌐 Dịch</button>
                 <button type="button" class="btn-send-tr v-live">📡 Phát Live</button>
                 ${!isFinishedItem ? `<button type="button" class="btn-ghost-sm v-pin-fin" style="color:#fef08a;border-color:rgba(250,204,21,0.4);">⭐ Lưu Vào Đã Làm</button>` : ""}`
              : f.media_type === "audio"
              ? `<button type="button" class="btn-send-tr v-use-bgm">🎬 Ghép Nhạc Này Vào Video</button>`
              : `<a class="btn-ghost-sm" href="${f.download_url}" download>⬇️ Tải</a>`
          }
          <button type="button" class="btn-ghost-sm v-reveal">📂 Thư mục</button>
          <button type="button" class="btn-save-dl v-mac-dl">💾 Lưu Downloads</button>
          <button type="button" class="btn-ghost-sm v-tg-send" style="color:#7dd3fc;border-color:rgba(56,189,248,0.4);" title="Gửi tệp này thẳng lên Kênh / Nhóm / Chat Telegram">✈️ Telegram</button>
          <button type="button" class="btn-ghost-sm v-rename" title="Đổi tên tệp">✏️ Đổi tên</button>
          <button type="button" class="btn-ghost-sm v-del" style="color:#fda4af;" title="Xoá tệp này khỏi Kho">🗑️ Xoá</button>
        </div>
      `;
      card.querySelector(".dl-title").textContent = f.name;
      card.querySelector(".v-reveal").addEventListener("click", () => revealPathInFinder(f.abs_path));
      card.querySelector(".v-mac-dl").addEventListener("click", (ev) => saveToMacDownloads(f.abs_path, ev.target));
      card.querySelector(".v-tg-send").addEventListener("click", (ev) => quickSendFileToTelegram(f.abs_path, f.name, ev.currentTarget));
      card.querySelector(".v-rename").addEventListener("click", async () => {
        const curStem = f.name.replace(/\.[^.]+$/, "");
        const nextName = await openCustomPromptModal("✏️ Đổi tên tệp", curStem);
        if (!nextName || !nextName.trim() || nextName.trim() === curStem) return;
        try {
          const r = await fetch("/api/storage/rename", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: f.abs_path, new_name: nextName.trim() }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(parseApiError(d));
          showAppToast(`✓ Đã đổi tên thành: ${d.name}`);
          await refreshVaultData();
        } catch (err) {
          showAppToast(err.message, true);
        }
      });
      card.querySelector(".v-del").addEventListener("click", async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        btn.textContent = "⏳ Đang xoá...";
        try {
          const r = await fetch("/api/storage/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: f.abs_path }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(parseApiError(d));
          releaseMediaInCard(card);
          card.remove();
          showAppToast(`✓ Đã xoá: ${f.name}`);
          await refreshVaultData();
          await loadDownloadsList();
        } catch (err) {
          btn.disabled = false;
          btn.textContent = "🗑️ Xoá";
          showAppToast(err.message, true);
        }
      });
      if (f.media_type === "video") {
        const openJobBtn = card.querySelector(".v-open-job");
        if (openJobBtn && jobIdMeta) {
          openJobBtn.addEventListener("click", async () => {
            try {
              const rj = await fetch(`/api/jobs/${encodeURIComponent(jobIdMeta)}`);
              if (!rj.ok) throw new Error("Dự án gốc đã bị xoá khỏi lịch sử — hãy dùng nút '✏️ Chỉnh Sửa Tiếp (Edit Pro)'!");
              const jobObj = await rj.json();
              stopJobPoll("translationPoll");
              state.activeJob = jobObj;
              switchWorkspace("translator", true);
              setTimeout(() => {
                if (jobObj.status === "completed") showCompletedTranslate(jobObj);
                else watchTranslateJob(jobObj.job_id);
                document.getElementById("resultWorkspace")?.scrollIntoView({ behavior: "smooth", block: "start" });
              }, 100);
            } catch (err) {
              showAppToast(err.message, true);
            }
          });
        }
        const pinFinBtn = card.querySelector(".v-pin-fin");
        if (pinFinBtn) {
          pinFinBtn.addEventListener("click", async (ev) => {
            const b = ev.currentTarget;
            b.disabled = true;
            try {
              const rp = await fetch("/api/storage/save-finished", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ path: f.abs_path, origin_label: "⭐ Video Đã Lưu Riêng" }),
              });
              const dp = await rp.json();
              if (!rp.ok) throw new Error(parseApiError(dp));
              showAppToast(`⭐ Đã lưu riêng "${dp.name}" vào ngăn 00. Video Đã Làm!`);
              await refreshVaultData();
            } catch (err) {
              showAppToast(err.message, true);
            } finally {
              b.disabled = false;
            }
          });
        }
        card.querySelector(".v-capcut").addEventListener("click", (ev) => quickExportToCapcut({ video_path: f.abs_path, draft_title: f.name, open_capcut_after: true }, ev.currentTarget));
        card.querySelector(".v-splice").addEventListener("click", () => sendVideoToSplicer(f.abs_path));
        card.querySelector(".v-nar").addEventListener("click", () => sendVideoToNarrator(f.abs_path, f.name));
        card.querySelector(".v-tr").addEventListener("click", () => sendVideoToTranslator(f.abs_path, f.name));
        card.querySelector(".v-edit").addEventListener("click", () => sendVideoToEditor(f.abs_path, f.stream_url, f.name));
        card.querySelector(".v-live").addEventListener("click", () => {
          switchWorkspace("livepub", true);
          switchLiveSourceMode("playlist_files");
          setTimeout(() => {
            Array.from(liveVideosSelect.options).forEach((o) => (o.selected = o.value === f.abs_path));
            pubVideoSelect.value = f.abs_path;
          }, 120);
        });
      } else if (f.media_type === "audio") {
        card.querySelector(".v-use-bgm").addEventListener("click", () => {
          switchWorkspace("editor", true);
          setTimeout(() => {
            document.getElementById("edAudioPanel").open = true;
            document.getElementById("edAudioModeSelect").value = "replace_music";
            updateEditorAudioModeUI();
            ensureOptionInSelect(edVaultAudioSelect, f.abs_path, f.name);
          }, 120);
        });
      }
      vaultGrid.appendChild(card);
    });
    observeLazyVideos(vaultGrid);
  }
  for (const [id, delta] of [["vaultPrevBtn", -1], ["vaultNextBtn", 1]]) {
    document.getElementById(id).addEventListener("click", () => {
      vaultPage += delta;
      renderVaultGrid();
      vaultGrid.scrollTop = 0;
    });
  }

  document.querySelectorAll("#vaultFilterChips .lang-chip").forEach((ch) => {
    ch.addEventListener("click", () => {
      document.querySelectorAll("#vaultFilterChips .lang-chip").forEach((c) => c.classList.remove("active"));
      ch.classList.add("active");
      state.vaultFilter = ch.dataset.vcat || "";
      refreshVaultData();
    });
  });

  document.getElementById("openFinishedVaultBtn").addEventListener("click", () => {
    state.vaultFilter = "finished";
    switchWorkspace("vault", true);
    document.querySelectorAll("#vaultFilterChips .lang-chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.vcat === "finished");
    });
    showAppToast("⭐ Đang mở ngăn lưu riêng Video Đã Làm (dễ chọn chỉnh sửa tiếp)!");
  });

  document.getElementById("vaultOpenFinishedFinderBtn").addEventListener("click", async () => {
    try {
      await checkedRequest("/api/storage/reveal-finished", { method: "POST" });
      showAppToast("📂 Đã mở thư mục video đã làm.");
    } catch (err) {
      showAppToast(err.message, true);
    }
  });

  document.getElementById("vaultSyncFinishedBtn").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const r = await fetch("/api/storage/sync-finished", { method: "POST" });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      state.vaultFilter = "finished";
      document.querySelectorAll("#vaultFilterChips .lang-chip").forEach((c) => {
        c.classList.toggle("active", c.dataset.vcat === "finished");
      });
      await refreshVaultData();
      showAppToast(`📥 Đã gom thêm ${d.synced} video đã làm (Tổng: ${d.total_finished} video trong ngăn Video Đã Làm)!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  const vaultUploadTriggerBtn = document.getElementById("vaultUploadTriggerBtn");
  const vaultFilesInput = document.getElementById("vaultFilesInput");
  vaultUploadTriggerBtn.addEventListener("click", () => vaultFilesInput.click());
  vaultFilesInput.addEventListener("change", async () => {
    if (!vaultFilesInput.files?.length) return;
    const fd = new FormData();
    Array.from(vaultFilesInput.files).forEach((f) => fd.append("files", f));
    const orig = vaultUploadTriggerBtn.textContent;
    vaultUploadTriggerBtn.disabled = true;
    vaultUploadTriggerBtn.textContent = "⏳ Đang lưu tệp vào kho...";
    try {
      await checkedRequest("/api/storage/upload", { method: "POST", body: fd });
      await refreshVaultData();
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      vaultFilesInput.value = "";
      vaultUploadTriggerBtn.textContent = orig;
      vaultUploadTriggerBtn.disabled = false;
    }
  });
  document.getElementById("refreshVaultBtn").addEventListener("click", refreshVaultData);

  // ===========================================================================
  // ROOM 1: UNIVERSAL 4K & WEB VIDEO DOWNLOADER
  // ===========================================================================
  const dlUrlsInput = document.getElementById("dlUrlsInput");
  const dlQualitySelect = document.getElementById("dlQualitySelect");
  const dlClipStartInput = document.getElementById("dlClipStartInput");
  const dlClipEndInput = document.getElementById("dlClipEndInput");
  const dlCookieSelect = document.getElementById("dlCookieSelect");
  const dlItemsList = document.getElementById("dlItemsList");

  document.getElementById("dlPasteBtn").addEventListener("click", async () => {
    try {
      const t = await navigator.clipboard.readText();
      if (t) dlUrlsInput.value = dlUrlsInput.value.trim() ? `${dlUrlsInput.value.trim()}\n${t.trim()}` : t.trim();
    } catch (_) {}
  });

  document.getElementById("dlProbeBtn").addEventListener("click", async (e) => {
    const firstUrl = dlUrlsInput.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)[0];
    if (!firstUrl) return showAppToast("Hãy dán link vào ô trước!", true);
    const btn = e.target;
    btn.disabled = true;
    btn.textContent = "⏳ Đang dò...";
    try {
      const r = await fetch("/api/downloader/probe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: firstUrl, cookies_browser: dlCookieSelect.value }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không dò được link."));
      document.getElementById("probePreviewCard").classList.remove("hidden");
      const th = document.getElementById("probeThumb");
      th.src = d.thumbnail || "";
      th.style.display = d.thumbnail ? "block" : "none";
      document.getElementById("probePlatformBadge").textContent = d.platform;
      const hs = (d.available_heights || []).slice(0, 6).map((h) => (h >= 2160 ? `4K (${h}p)` : `${h}p`));
      document.getElementById("probeResBadges").textContent = hs.length ? hs.join(" • ") : "Luồng Web";
      document.getElementById("probeTitle").textContent = d.title;
      document.getElementById("probeMeta").textContent = `${d.uploader ? "Kênh: " + d.uploader + " • " : ""}Thời lượng: ${Math.round(d.duration || 0)}s`;
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔍 Kiểm tra Độ phân giải";
    }
  });

  document.getElementById("startDownloadBtn").addEventListener("click", async (e) => {
    const urls = dlUrlsInput.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!urls.length) return showAppToast("Hãy dán ít nhất 1 đường dẫn!", true);
    if (urls.length > 20) return showAppToast("Mỗi lần tải tối đa 20 đường dẫn. Hãy chia danh sách thành các nhóm nhỏ hơn.", true);
    e.target.disabled = true;
    try {
      const r = await fetch("/api/downloader/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          urls,
          quality: dlQualitySelect.value || "best_4k",
          cookies_browser: dlCookieSelect.value || "none",
          clip_start: dlClipStartInput.value.trim(),
          clip_end: dlClipEndInput.value.trim(),
        }),
      });
      if (!r.ok) throw new Error(parseApiError(await r.json(), "Lỗi tải."));
      dlUrlsInput.value = "";
      document.getElementById("probePreviewCard").classList.add("hidden");
      await loadDownloadsList();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      e.target.disabled = false;
    }
  });

  async function loadDownloadsList() {
    const items = await checkedRequest("/api/downloader/list");
    releaseMediaInCard(dlItemsList);
    if (!items.length) {
      dlItemsList.innerHTML = `<p class="empty-text">Chưa có mục tải nào.</p>`;
      return false;
    }
    const anyActive = items.some((x) => x.status === "queued" || x.status === "running");
    dlItemsList.innerHTML = "";
    items.forEach((it) => {
      const isDone = it.status === "completed";
      const isErr = it.status === "failed";
      const card = document.createElement("div");
      card.className = "dl-card";
      card.innerHTML = `
        <div class="dl-card-top">
          <span class="dl-plat-tag">${it.platform || "Web"}</span>
          <span class="dl-res-tag">${isDone ? `${it.resolution_label} • ${it.file_size_mb} MB` : isErr ? "❌ Lỗi" : `⏳ ${it.progress}%`}</span>
        </div>
        <div class="dl-title"></div>
        ${
          !isDone
            ? `<div class="progress-bar-track"><div class="progress-bar-fill" style="width:${it.progress}%"></div></div>
               <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:6px;">
                 <div class="small-note"></div>
                 <div style="display:flex;gap:6px;flex-shrink:0;">
                   ${isErr ? `<button type="button" class="btn-probe dl-retry" style="padding:5px 10px;font-size:12px;">🔄 Tải lại</button>` : ""}
                   <button type="button" class="btn-del-vid dl-del">🗑️ Xoá</button>
                 </div>
               </div>`
            : `<div class="dl-preview-media">${
                it.is_audio_only
                  ? `<audio controls preload="metadata" src="${it.stream_url}"></audio>`
                  : `<video controls preload="none" data-lazy-vid="1" playsinline src="${it.stream_url}"></video>`
              }</div>
              <div class="dl-btn-row">
                <button type="button" class="btn-save-dl dl-mac-save">💾 Lưu Về Downloads</button>
                <a class="btn-ghost-sm" href="${it.download_url}" download>⬇️ Tải Trình Duyệt</a>
                <button type="button" class="btn-ghost-sm dl-finder">📂 Thư mục</button>
                ${
                  !it.is_audio_only
                    ? `<button type="button" class="btn-send-tr dl-to-splice">🎞️ Cắt Ghép</button>
                       <button type="button" class="btn-send-tr dl-to-nar">🎬 Đọc & Sub</button>
                       <button type="button" class="btn-send-tr dl-to-edit">🖼️ Đóng Khung / Edit Pro</button>
                       <button type="button" class="btn-send-tr dl-to-tr">🌐 Dịch / Sub</button>
                       <button type="button" class="btn-send-tr dl-to-capcut" style="color:#6ee7b7;border-color:rgba(16,185,129,0.5);">✂️ CapCut</button>`
                    : ""
                }
                <button type="button" class="btn-del-vid dl-del" title="Xoá video này khỏi danh sách và ổ đĩa">🗑️ Xoá Video</button>
              </div>`
        }
      `;
      card.querySelector(".dl-title").textContent = it.title || it.url;
      card.querySelector(".dl-del").addEventListener("click", async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        btn.textContent = "⏳ Đang xoá...";
        try {
          const rDel = await fetch(`/api/downloader/${encodeURIComponent(it.dl_id)}`, { method: "DELETE" });
          if (!rDel.ok) {
            const errJson = await rDel.json().catch(() => ({}));
            throw new Error(parseApiError(errJson, "Không xoá được video."));
          }
          releaseMediaInCard(card);
          card.remove();
          if (!dlItemsList.children.length) {
            dlItemsList.innerHTML = `<p class="empty-text">Chưa có mục tải nào.</p>`;
          }
          showAppToast("✓ Đã xoá video đã tải!");
          await refreshVaultData();
        } catch (err) {
          btn.disabled = false;
          btn.textContent = "🗑️ Xoá Video";
          showAppToast(err.message, true);
        }
      });
      if (!isDone) {
        card.querySelector(".small-note").textContent = it.error || it.message;
        const retryBtn = card.querySelector(".dl-retry");
        if (retryBtn) {
          retryBtn.addEventListener("click", async () => {
            retryBtn.disabled = true;
            retryBtn.textContent = "⏳ Đang nối tải...";
            try {
              await checkedRequest("/api/downloader/start", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  urls: [it.url],
                  quality: dlQualitySelect.value || "best_4k",
                  cookies_browser: dlCookieSelect.value || "none",
                  clip_start: dlClipStartInput.value.trim(),
                  clip_end: dlClipEndInput.value.trim(),
                }),
              });
              // Keep the failed entry until the replacement has actually been accepted.
              await checkedRequest(`/api/downloader/${encodeURIComponent(it.dl_id)}`, { method: "DELETE" });
            } catch (err) {
              retryBtn.disabled = false;
              retryBtn.textContent = "🔄 Tải lại";
              showAppToast(err.message, true);
            }
            await loadDownloadsList();
          });
        }
      } else {
        card.querySelector(".dl-mac-save").addEventListener("click", (ev) => saveToMacDownloads(it.saved_disk_path, ev.target));
        card.querySelector(".dl-finder").addEventListener("click", () => revealPathInFinder(it.saved_disk_path));
        if (!it.is_audio_only) {
          card.querySelector(".dl-to-splice").addEventListener("click", async () => {
            await refreshVaultData();
            sendVideoToSplicer(it.saved_disk_path);
          });
          card.querySelector(".dl-to-nar").addEventListener("click", async () => {
            await refreshVaultData();
            sendVideoToNarrator(it.saved_disk_path, it.title || "Video đã tải");
          });
          card.querySelector(".dl-to-edit").addEventListener("click", async () => {
            await refreshVaultData();
            sendVideoToEditor(it.saved_disk_path, it.stream_url, it.title);
          });
          card.querySelector(".dl-to-tr").addEventListener("click", async () => {
            await refreshVaultData();
            sendVideoToTranslator(it.saved_disk_path, it.title || "Video đã tải");
          });
          card.querySelector(".dl-to-capcut").addEventListener("click", (ev) => {
            quickExportToCapcut(
              {
                video_path: it.saved_disk_path,
                draft_title: it.title || "NovaCut_Video",
                open_capcut_after: true,
              },
              ev.currentTarget
            );
          });
        }
      }
      dlItemsList.appendChild(card);
    });
    observeLazyVideos(dlItemsList);
    if (anyActive && !state.dlPollTimer) {
      state.dlPollTimer = setTimeout(async () => {
        state.dlPollTimer = null;
        try {
          if (!await loadDownloadsList()) await refreshVaultData();
        } catch (err) {
          showAppToast(err.message, true);
        }
      }, 1200);
    }
    return anyActive;
  }
  document.getElementById("refreshDownloadsBtn").addEventListener("click", () => {
    loadDownloadsList().catch(err => showAppToast(err.message, true));
  });
  document.getElementById("clearDownloadsBtn").addEventListener("click", async () => {
    const ok = await openCustomConfirmModal(
      "🧹 Xoá tất cả video đã tải?",
      "Xóa các mục tải đã kết thúc và tệp đã tải trong Kho. Các mục đang chờ hoặc đang tải được giữ lại.",
      "🗑️ Xoá sạch tất cả"
    );
    if (!ok) return;
    await clearHistory("/api/downloader/clear", loadDownloadsList);
  });

  // ===========================================================================
  // ROOM 2: MULTI-LANGUAGE TRANSLATOR & DUBBER (SUPPORTS 10GB+ FILES & UNDO)
  // ===========================================================================
  const sourceLangSelect = document.getElementById("sourceLangSelect");
  const targetLangSelect = document.getElementById("targetLangSelect");
  const voiceSelect = document.getElementById("voiceSelect");
  const subThemeSelect = document.getElementById("subThemeSelect");
  const extraSubChips = document.getElementById("extraSubChips");

  function switchTranslatorTab(tabLower, recordNav = true) {
    if (recordNav && tabLower !== state.trInputTab) pushNavHistory();
    state.trInputTab = tabLower;
    ["Url", "Batch", "File"].forEach((k) => {
      const match = k.toLowerCase() === tabLower;
      document.getElementById(`tab${k}Btn`).classList.toggle("active", match);
      document.getElementById(`panel${k}`).classList.toggle("active", match);
    });
  }

  ["Url", "Batch", "File"].forEach((t) => {
    document.getElementById(`tab${t}Btn`).addEventListener("click", () => switchTranslatorTab(t.toLowerCase(), true));
  });

  document.getElementById("pasteClipboardBtn").addEventListener("click", async () => {
    try {
      document.getElementById("biliUrlInput").value = (await navigator.clipboard.readText()).trim();
    } catch (_) {}
  });

  const dropzone = document.getElementById("dropzone");
  const videoFileInput = document.getElementById("videoFileInput");
  dropzone.addEventListener("click", () => videoFileInput.click());
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "#00aeec";
  });
  dropzone.addEventListener("dragleave", () => (dropzone.style.borderColor = ""));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "";
    if (e.dataTransfer?.files?.[0]) {
      state.selectedFile = e.dataTransfer.files[0];
      trVaultVideoSelect.value = "";
      document.getElementById("dropzoneTitle").textContent = `Đã chọn: ${state.selectedFile.name}`;
    }
  });
  videoFileInput.addEventListener("change", () => {
    if (videoFileInput.files[0]) {
      state.selectedFile = videoFileInput.files[0];
      trVaultVideoSelect.value = "";
      document.getElementById("dropzoneTitle").textContent = `Đã chọn: ${state.selectedFile.name}`;
    }
  });
  trVaultVideoSelect.addEventListener("change", () => {
    if (trVaultVideoSelect.value) {
      state.selectedFile = null;
      document.getElementById("dropzoneTitle").textContent = "Kéo thả hoặc bấm chọn tệp Video từ máy";
    }
  });

  // Native file picker in Translator!
  document.getElementById("trPickBigFileBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true;
    try {
      const d = await pickLocalVideo();
      if (d.picked) {
        state.selectedFile = null;
        ensureOptionInSelect(trVaultVideoSelect, d.abs_path, `[Trên máy] ${d.name} (${d.size_mb} MB)`, d.stream_url);
        const banner = document.getElementById("trSelectedBanner");
        banner.textContent = `⚡ Đã kết nối trực tiếp tệp gốc: ${d.name} (${d.size_mb} MB • dùng trực tiếp tệp gốc)`;
        banner.classList.remove("hidden");
      }
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("duckVolRange").addEventListener("input", (e) => {
    document.getElementById("duckVolLabel").textContent = `${e.target.value}%`;
  });
  document.getElementById("speechRateRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("speechRateLabel").textContent = `${v >= 0 ? "+" : ""}${v}%`;
  });
  document.getElementById("fontSizeRange").addEventListener("input", (e) => {
    document.getElementById("fontSizeLabel").textContent = e.target.value;
  });

  document.querySelectorAll(".mode-card").forEach((c) => {
    c.addEventListener("click", () => {
      document.querySelectorAll(".mode-card").forEach((x) => x.classList.remove("selected"));
      c.classList.add("selected");
      const option = c.querySelector("input");
      option.checked = true;
      if (option.value === "frame_only") document.getElementById("trFramePanel").open = true;
    });
  });

  function populateVoicesInto(selEl, lg, pref = null) {
    selEl.innerHTML = "";
    (state.cfg.voices || []).filter((v) => v.lang === lg).forEach((v, idx) => {
      const o = document.createElement("option");
      o.value = v.id;
      o.textContent = v.name;
      if (pref ? v.id === pref : idx === 0) o.selected = true;
      selEl.appendChild(o);
    });
  }

  function renderExtraSubChips() {
    const cur = targetLangSelect.value || "vi";
    const count = [...state.extraSubLangs].filter(id => id !== cur).length;
    document.getElementById("extraLangCount").textContent = count ? " · Đã chọn " + count : "";
    extraSubChips.innerHTML = "";
    (state.cfg.target_languages || []).forEach((lg) => {
      const b = document.createElement("button");
      b.type = "button";
      const prim = lg.id === cur;
      const act = prim || state.extraSubLangs.has(lg.id);
      b.className = `lang-chip ${act ? "active" : ""}`;
      b.textContent = prim ? `${lg.name} (Chính)` : lg.name;
      b.disabled = prim;
      b.addEventListener("click", () => {
        state.extraSubLangs.has(lg.id) ? state.extraSubLangs.delete(lg.id) : state.extraSubLangs.add(lg.id);
        renderExtraSubChips();
      });
      extraSubChips.appendChild(b);
    });
  }

  targetLangSelect.addEventListener("change", () => {
    populateVoicesInto(voiceSelect, targetLangSelect.value);
    renderExtraSubChips();
  });
  document.getElementById("presetGlobalSubsBtn").addEventListener("click", () => {
    ["vi", "en", "th", "es"].forEach((x) => state.extraSubLangs.add(x));
    renderExtraSubChips();
  });
  document.getElementById("presetSeaSubsBtn").addEventListener("click", () => {
    ["vi", "th", "id", "ms", "km", "lo", "fil"].forEach((x) => state.extraSubLangs.add(x));
    renderExtraSubChips();
    showAppToast("✓ Đã chọn trọn bộ 7 ngôn ngữ Đông Nam Á!");
  });
  document.getElementById("presetHighCpmSubsBtn").addEventListener("click", () => {
    ["en", "ja", "ko", "fr", "de", "zh", "es"].forEach((x) => state.extraSubLangs.add(x));
    renderExtraSubChips();
    showAppToast("✓ Đã chọn bộ ngôn ngữ Âu Mỹ & Đông Á CPM cao!");
  });
  document.getElementById("clearExtraSubsBtn").addEventListener("click", () => {
    state.extraSubLangs.clear();
    renderExtraSubChips();
    showAppToast("Đã bỏ chọn các ngôn ngữ phụ.");
  });

  // An inline key belongs to the provider and server where it was entered.
  for (const [baseId, keyId] of [
    ["apiBaseUrlInput", "apiKeyInput"],
    ["hubOpenaiBaseInput", "hubOpenaiKeyInput"],
    ["hubDeepseekBaseInput", "hubDeepseekKeyInput"],
  ]) {
    document.getElementById(baseId).addEventListener("input", () => {
      const key = document.getElementById(keyId);
      if (key.value) {
        key.value = "";
        showAppToast("Đã đổi địa chỉ máy chủ. Hãy nhập lại khóa API cho địa chỉ mới.");
      }
    });
  }
  const translationEngine = document.getElementById("translationEngineSelect");
  const isManualTranslation = engine => ["gemini", "openai", "deepseek"].includes(engine);
  translationEngine.addEventListener("change", (e) => {
    const v = e.target.value;
    document.getElementById("apiKeyInput").value = "";
    const isManualApi = isManualTranslation(v);
    document.getElementById("apiConfigBox").classList.toggle("hidden", !isManualApi);
    document.getElementById("apiBaseUrlGroup").classList.toggle("hidden", v !== "openai" && v !== "deepseek");
    const modelInp = document.getElementById("apiModelInput");
    const baseInp = document.getElementById("apiBaseUrlInput");
    baseInp.value = "";
    modelInp.value = "";
    if (v === "gemini") {
      modelInp.value = state.aiHubCfg?.gemini_model || "gemini-2.5-flash";
    } else if (v === "openai") {
      modelInp.value = state.aiHubCfg?.openai_model || "gpt-4o-mini";
      baseInp.value = state.aiHubCfg?.openai_base_url || "https://api.openai.com/v1";
    } else if (v === "deepseek") {
      modelInp.value = state.aiHubCfg?.deepseek_model || "deepseek-chat";
      baseInp.value = state.aiHubCfg?.deepseek_base_url || "https://api.deepseek.com/v1";
    }
  });

  document.querySelectorAll(".tr-glossary-preset").forEach((btn) => {
    btn.addEventListener("click", () => {
      const inp = document.getElementById("trGlossaryInput");
      const add = (btn.dataset.gloss || "").trim();
      if (!add) return;
      const cur = inp.value.trim();
      inp.value = cur ? (cur.includes(add) ? cur : `${cur}, ${add}`) : add;
      showAppToast("✓ Đã nạp mẫu Từ điển xưng hô / thuật ngữ!");
    });
  });

  const trLogoFileInput = document.getElementById("trLogoFileInput");
  document.getElementById("trPickLogoBtn").addEventListener("click", () => trLogoFileInput.click());
  trLogoFileInput.addEventListener("change", async () => {
    const f = trLogoFileInput.files?.[0];
    if (!f) return;
    try {
      const fd = new FormData();
      fd.append("logo", f);
      const r = await fetch("/api/editor/upload-logo", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      state.trUploadedLogoPath = d.logo_path;
      document.getElementById("trLogoNameLbl").textContent = `✓ Đã chọn: ${f.name}`;
      document.getElementById("trClearLogoBtn").classList.remove("hidden");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      trLogoFileInput.value = "";
    }
  });
  document.getElementById("trClearLogoBtn").addEventListener("click", () => {
    state.trUploadedLogoPath = "";
    document.getElementById("trLogoNameLbl").textContent = "";
    document.getElementById("trClearLogoBtn").classList.add("hidden");
  });
  document.getElementById("trLogoScaleRange").addEventListener("input", (e) => {
    document.getElementById("trLogoScaleLbl").textContent = `${e.target.value}%`;
  });

  // Direct .SRT / .VTT Subtitle File Loader (100% locked subtitling & voiceover!)
  const trSrtFileInput = document.getElementById("trSrtFileInput");
  document.getElementById("trLoadSrtBtn").addEventListener("click", () => trSrtFileInput.click());
  trSrtFileInput.addEventListener("change", async () => {
    const f = trSrtFileInput.files?.[0];
    if (!f) return;
    try {
      const txt = (await f.text()).trim();
      const cueMatches = txt.match(/\d{1,2}:\d{2}:\d{2}[,.]\d{2,3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{2,3}/g) || [];
      if (!cueMatches.length) {
        throw new Error("Tệp vừa chọn không có mốc thời gian chuẩn .SRT / .VTT (00:00:01,000 --> 00:00:03,000).");
      }
      state.trCustomSrtText = txt;
      const badge = document.getElementById("trSrtNameBadge");
      badge.textContent = `✓ Đã nạp: ${f.name} (${cueMatches.length} câu chuẩn)`;
      badge.classList.remove("hidden");
      document.getElementById("trClearSrtBtn").classList.remove("hidden");
      showAppToast(`✓ Đã nạp ${cueMatches.length} câu từ ${f.name} — Hệ thống sẽ dịch/lồng tiếng chuẩn 100% theo bản Sub này!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      trSrtFileInput.value = "";
    }
  });
  document.getElementById("trClearSrtBtn").addEventListener("click", () => {
    state.trCustomSrtText = "";
    const badge = document.getElementById("trSrtNameBadge");
    badge.textContent = "";
    badge.classList.add("hidden");
    document.getElementById("trClearSrtBtn").classList.add("hidden");
    showAppToast("Đã bỏ tệp .SRT tải lên — Hệ thống sẽ dùng AI Nghe trực tiếp từ video.");
  });

  const FRAME_FONT_CSS_MAP = {
    modern_bold: "'Arial', 'Helvetica Neue', sans-serif",
    rounded_edtech: "ui-rounded, 'SF Pro Rounded', 'Avenir Next', Arial, sans-serif",
    heavy_meme: "'Avenir Next', 'Helvetica Neue', Arial, sans-serif",
    impact_news: "'DIN Condensed', 'Helvetica Neue Condensed Black', 'Arial Narrow', sans-serif",
    tech_futura: "'Avenir Next', 'Verdana', sans-serif",
    cinema_serif: "'Georgia', 'New York', 'Times New Roman', serif",
    luxury_roman: "'Times New Roman', 'Didot', Georgia, serif",
    comic_hand: "'Chalkboard SE', 'Marker Felt', cursive, sans-serif",
    italic_drama: "'Arial', 'Helvetica Neue', sans-serif",
    typewriter_retro: "'Courier New', 'American Typewriter', Courier, monospace",
  };

  function formatBarSizeLbl(v) {
    const n = parseInt(v || "0", 10);
    return n < 6 ? "Tự động" : `${n}%`;
  }
  function formatStrokeOrBorderLbl(v) {
    const n = parseInt(v ?? "-1", 10);
    return n < 0 ? "Tự động" : `${n}px`;
  }

  function resetFrameDesignControls(prefix, defaults = {}) {
    const fontEl = document.getElementById(`${prefix}FrameFontSelect`);
    const bgEl = document.getElementById(`${prefix}FrameBgStyleSelect`);
    const barColEl = document.getElementById(`${prefix}FrameBarColorInput`);
    const accColEl = document.getElementById(`${prefix}FrameAccentColorInput`);
    const useTxtCheck = document.getElementById(`${prefix}UseCustomTextColorCheck`);
    const txtColEl = document.getElementById(`${prefix}FrameTextColorInput`);
    const bdrColEl = document.getElementById(`${prefix}FrameBorderColorInput`);
    const barSzEl = document.getElementById(`${prefix}FrameBarSizeRange`);
    const fScaleEl = document.getElementById(`${prefix}FrameFontScaleRange`);
    const strokeEl = document.getElementById(`${prefix}FrameStrokeRange`);
    const bdrPxEl = document.getElementById(`${prefix}FrameBorderPxRange`);

    if (fontEl) fontEl.value = defaults.font || "modern_bold";
    if (bgEl) bgEl.value = defaults.bgStyle || "preset_default";
    if (barColEl && defaults.barColor) barColEl.value = defaults.barColor;
    if (accColEl && defaults.accentColor) accColEl.value = defaults.accentColor;
    if (useTxtCheck) useTxtCheck.checked = Boolean(defaults.useCustomText);
    if (txtColEl) txtColEl.value = defaults.textColor || "#FFFFFF";
    if (bdrColEl) bdrColEl.value = defaults.borderColor || "#F5D033";
    if (barSzEl) {
      barSzEl.value = "0";
      const l = document.getElementById(`${prefix}FrameBarSizeLbl`);
      if (l) l.textContent = "Tự động";
    }
    if (fScaleEl) {
      fScaleEl.value = "100";
      const l = document.getElementById(`${prefix}FrameFontScaleLbl`);
      if (l) l.textContent = "100%";
    }
    if (strokeEl) {
      strokeEl.value = "-1";
      const l = document.getElementById(`${prefix}FrameStrokeLbl`);
      if (l) l.textContent = "Tự động";
    }
    if (bdrPxEl) {
      bdrPxEl.value = "-1";
      const l = document.getElementById(`${prefix}FrameBorderPxLbl`);
      if (l) l.textContent = "Tự động";
    }
  }

  function bindFrameDesignerSliders(prefix, onUpdateCb) {
    const pairs = [
      [`${prefix}FrameBarSizeRange`, `${prefix}FrameBarSizeLbl`, formatBarSizeLbl],
      [`${prefix}FrameFontScaleRange`, `${prefix}FrameFontScaleLbl`, (v) => `${v}%`],
      [`${prefix}FrameStrokeRange`, `${prefix}FrameStrokeLbl`, formatStrokeOrBorderLbl],
      [`${prefix}FrameBorderPxRange`, `${prefix}FrameBorderPxLbl`, formatStrokeOrBorderLbl],
    ];
    pairs.forEach(([rId, lId, fmt]) => {
      const el = document.getElementById(rId);
      if (!el) return;
      el.addEventListener("input", (e) => {
        const lbl = document.getElementById(lId);
        if (lbl) lbl.textContent = fmt(e.target.value);
        if (onUpdateCb) onUpdateCb();
      });
    });
    [
      `${prefix}FrameFontSelect`,
      `${prefix}FrameBgStyleSelect`,
      `${prefix}FrameBarColorInput`,
      `${prefix}FrameAccentColorInput`,
      `${prefix}UseCustomTextColorCheck`,
      `${prefix}FrameTextColorInput`,
      `${prefix}FrameBorderColorInput`,
    ].forEach((cid) => {
      const el = document.getElementById(cid);
      if (!el) return;
      el.addEventListener("input", () => {
        if (cid === `${prefix}FrameTextColorInput`) {
          const chk = document.getElementById(`${prefix}UseCustomTextColorCheck`);
          if (chk) chk.checked = true;
        }
        if (onUpdateCb) onUpdateCb();
      });
      el.addEventListener("change", () => {
        if (onUpdateCb) onUpdateCb();
      });
    });
  }

  function getPresetSmartMeta(preset) {
    const todayStr = new Date().toLocaleDateString("vi-VN");
    if (preset === "dethitiengduc_tiktok") {
      return {
        aspect: "9:16_blur", edAspect: "tiktok_9_16", font: "rounded_edtech",
        barColor: "#0E1E3A", accentColor: "#F5B800", borderColor: "#E2001A", textColor: "#FFFFFF",
        top: "MẸO ĐỖ [GOETHE / TELC B1] NGAY LẦN ĐẦU",
        bot: "Luyện đề tủ A1–B2 sát 99% tại: [dethitiengduc.net]",
        badge: "GOETHE • TELC • A1–B2",
        subAnim: "karaoke_word_pop", subTheme: "tiktok_karaoke_gold", subHi: "#FFD615",
      };
    }
    if (preset === "dethitiengduc_cream") {
      return {
        aspect: "9:16_blur", edAspect: "fb_reels_9_16", font: "rounded_edtech",
        barColor: "#FBF7EF", accentColor: "#E2001A", borderColor: "#F0A12A", textColor: "#142D55",
        top: "CẤU TRÚC ĐỀ THI [TIẾNG ĐỨC B1/B2] MỚI NHẤT",
        bot: "Tải bộ đề mẫu Goethe • telc • ÖSD: [dethitiengduc.net]",
        badge: "CHUẨN ĐỀ MỚI 2026",
        subAnim: "karaoke_word_pop", subTheme: "tiktok_karaoke_gold", subHi: "#FFD615",
      };
    }
    if (preset === "dethitiengduc_festive") {
      return {
        aspect: "9:16_blur", edAspect: "tiktok_9_16", font: "rounded_edtech",
        barColor: "#083E2A", accentColor: "#FACC15", borderColor: "#94181C", textColor: "#FFFFFF",
        top: "BÍ KÍP LUYỆN NGHE NÓI [TIẾNG ĐỨC A1–B2] CỰC NHANH",
        bot: "Thi thử miễn phí có chấm điểm: [dethitiengduc.net]",
        badge: "GOETHE • TELC • ÖSD",
        subAnim: "karaoke_word_pop", subTheme: "tiktok_karaoke_gold", subHi: "#FFD615",
      };
    }
    if (preset === "dethitiengduc_yt") {
      return {
        aspect: "16:9_blur", edAspect: "16:9", font: "rounded_edtech",
        barColor: "#0E1E3A", accentColor: "#F5B800", borderColor: "#E2001A", textColor: "#FFFFFF",
        top: "GIẢI CHI TIẾT ĐỀ THI [GOETHE / TELC B1] — MẸO ĂN TRỌN ĐIỂM",
        bot: "Luyện full 4 kỹ năng Nghe • Nói • Đọc • Viết tại: [dethitiengduc.net]",
        badge: "BÀI GIẢNG A1–B2",
        subAnim: "static_clean", subTheme: "classic_white", subHi: "#FFD615",
      };
    }
    if (preset === "yt_review_2color" || preset === "yt_cinema_gold" || preset === "yt_breaking_red" || preset === "yt_neon_cyber") {
      return {
        aspect: "16:9_blur", edAspect: "16:9", font: preset === "yt_cinema_gold" ? "cinema_serif" : "modern_bold",
        barColor: preset === "yt_breaking_red" ? "#B91C1C" : preset === "yt_neon_cyber" ? "#111536" : "#0A0C12",
        accentColor: preset === "yt_neon_cyber" ? "#22D3EE" : "#F5D033",
        borderColor: preset === "yt_neon_cyber" ? "#22D3EE" : "#F5D033", textColor: "#FFFFFF",
        top: "Tóm Tắt Phim Hay [Kịch Tính] Không Thể Rời Mắt",
        bot: "Review Phim: [Siêu Phẩm Chọn Lọc] (Bản Full)",
        badge: "",
        subAnim: "static_clean", subTheme: "classic_white", subHi: "#F5D033",
      };
    }
    if (preset === "fb_reels_meme" || preset === "fb_white_clean" || preset === "fb_navy_gold" || preset === "fb_feed_4_5") {
      return {
        aspect: preset === "fb_feed_4_5" ? "4:5_blur" : "9:16_blur",
        edAspect: preset === "fb_feed_4_5" ? "fb_feed_4_5" : "fb_reels_9_16",
        font: preset === "fb_reels_meme" ? "heavy_meme" : "modern_bold",
        barColor: preset === "fb_white_clean" ? "#FAFAFC" : preset === "fb_navy_gold" ? "#0C1830" : "#C93333",
        accentColor: preset === "fb_white_clean" ? "#DC2626" : "#F5D033",
        borderColor: "#F5D033",
        textColor: preset === "fb_white_clean" ? "#121620" : "#FFFFFF",
        top: "KHOẢNH KHẮC [CỰC ĐỈNH] KHÔNG THỂ BỎ LỠ",
        bot: "",
        badge: "#XU HƯỚNG REELS",
        subAnim: "karaoke_word_pop", subTheme: "fb_karaoke_pink", subHi: "#FF3DC8", upper: true,
      };
    }
    if (preset === "tiktok_news_60s" || preset === "tiktok_hanoinews" || preset === "tiktok_trending_glow" || preset === "tiktok_luxury_dark") {
      return {
        aspect: "9:16_blur", edAspect: "tiktok_9_16",
        font: preset === "tiktok_hanoinews" ? "impact_news" : preset === "tiktok_luxury_dark" ? "cinema_serif" : "modern_bold",
        barColor: "#080A10",
        accentColor: preset === "tiktok_trending_glow" ? "#FF7A00" : preset === "tiktok_hanoinews" ? "#FFE600" : "#F5D033",
        borderColor: preset === "tiktok_trending_glow" ? "#FF7A00" : "#F5D033",
        textColor: "#FFFFFF",
        top: preset === "tiktok_news_60s" ? "THEO: [TIN NÓNG 24H]" : "CÂU CHUYỆN [GÂY BÃO] MẠNG XÃ HỘI",
        bot: "",
        badge: preset === "tiktok_hanoinews" ? `TIN TỨC | NEWS | NGÀY ĐĂNG: ${todayStr}` : preset === "tiktok_trending_glow" ? "TRENDING VIRAL" : `NGÀY ĐĂNG: ${todayStr}`,
        subAnim: "karaoke_word_pop",
        subTheme: preset === "tiktok_trending_glow" ? "reels_karaoke_cyan" : "tiktok_karaoke_gold",
        subHi: preset === "tiktok_trending_glow" ? "#22E6F2" : "#FFD615",
      };
    }
    return null;
  }

  // Viral Social & dethitiengduc.net Frame Quick Presets in Room 2
  function applyRoom2ViralFramePreset(preset, forceReplaceSampleText = false) {
    document.getElementById("trViralFrameSelect").value = preset;
    document.querySelectorAll(".tr-vframe-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.vfpreset === preset);
    });
    const meta = getPresetSmartMeta(preset);
    if (meta) {
      document.getElementById("targetAspectSelect").value = meta.aspect;
      resetFrameDesignControls("tr", {
        font: meta.font,
        bgStyle: "preset_default",
        barColor: meta.barColor,
        accentColor: meta.accentColor,
        borderColor: meta.borderColor,
        textColor: meta.textColor,
        useCustomText: false,
      });
      document.getElementById("trSubHighlightColorInput").value = meta.subHi;
      document.getElementById("trSubAnimSelect").value = meta.subAnim;
      if (meta.upper) document.getElementById("trSubUppercaseCheck").checked = true;
      document.getElementById("trAntiCopyrightCheck").checked = true;
      subThemeSelect.value = meta.subTheme;

      const topEl = document.getElementById("trFrameTopTextInput");
      const botEl = document.getElementById("trFrameBotTextInput");
      const badgeEl = document.getElementById("trFrameBadgeTextInput");
      const isDtd = preset.startsWith("dethitiengduc_");
      if (forceReplaceSampleText || !topEl.value.trim() || (isDtd && !topEl.value.includes("GOETHE") && !topEl.value.includes("TIẾNG ĐỨC"))) {
        if (meta.top) topEl.value = meta.top;
      }
      if (forceReplaceSampleText || !botEl.value.trim() || (isDtd && !botEl.value.includes("dethitiengduc"))) {
        if (meta.bot) botEl.value = meta.bot;
      }
      if (forceReplaceSampleText || !badgeEl.value.trim() || isDtd) {
        if (meta.badge !== undefined) badgeEl.value = meta.badge;
      }
    }
    // Mirror live to inline result preview if a video is open below!
    if (!document.getElementById("resultWorkspace").classList.contains("hidden")) {
      syncTrFrameFieldsToResInline();
      updateResLiveFramePreview(preset !== "none");
    }
  }

  function syncTrFrameFieldsToResInline() {
    document.getElementById("resFramePresetSelect").value = document.getElementById("trViralFrameSelect").value || "none";
    document.getElementById("resFrameFontSelect").value = document.getElementById("trFrameFontSelect").value || "modern_bold";
    document.getElementById("resFrameBgStyleSelect").value = document.getElementById("trFrameBgStyleSelect").value || "preset_default";
    document.getElementById("resFrameBarColorInput").value = document.getElementById("trFrameBarColorInput").value || "#C93333";
    document.getElementById("resFrameAccentColorInput").value = document.getElementById("trFrameAccentColorInput").value || "#F5D033";
    document.getElementById("resUseCustomTextColorCheck").checked = document.getElementById("trUseCustomTextColorCheck").checked;
    document.getElementById("resFrameTextColorInput").value = document.getElementById("trFrameTextColorInput").value || "#FFFFFF";
    document.getElementById("resFrameBorderColorInput").value = document.getElementById("trFrameBorderColorInput").value || "#F5D033";
    document.getElementById("resFrameBarSizeRange").value = document.getElementById("trFrameBarSizeRange").value || "0";
    document.getElementById("resFrameBarSizeLbl").textContent = formatBarSizeLbl(document.getElementById("resFrameBarSizeRange").value);
    document.getElementById("resFrameFontScaleRange").value = document.getElementById("trFrameFontScaleRange").value || "100";
    document.getElementById("resFrameFontScaleLbl").textContent = `${document.getElementById("resFrameFontScaleRange").value}%`;
    document.getElementById("resFrameStrokeRange").value = document.getElementById("trFrameStrokeRange").value || "-1";
    document.getElementById("resFrameStrokeLbl").textContent = formatStrokeOrBorderLbl(document.getElementById("resFrameStrokeRange").value);
    document.getElementById("resFrameBorderPxRange").value = document.getElementById("trFrameBorderPxRange").value || "-1";
    document.getElementById("resFrameBorderPxLbl").textContent = formatStrokeOrBorderLbl(document.getElementById("resFrameBorderPxRange").value);
    document.getElementById("resFrameTopInput").value = document.getElementById("trFrameTopTextInput").value;
    document.getElementById("resFrameBotInput").value = document.getElementById("trFrameBotTextInput").value;
    document.getElementById("resFrameBadgeInput").value = document.getElementById("trFrameBadgeTextInput").value;
  }

  document.querySelectorAll(".tr-vframe-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyRoom2ViralFramePreset(btn.dataset.vfpreset || "none"));
  });
  document.getElementById("trViralFrameSelect").addEventListener("change", (ev) => {
    applyRoom2ViralFramePreset(ev.target.value || "none");
  });
  bindFrameDesignerSliders("tr", () => {
    if (!document.getElementById("resultWorkspace").classList.contains("hidden")) {
      syncTrFrameFieldsToResInline();
      updateResLiveFramePreview(true);
    }
  });
  ["trFrameTopTextInput", "trFrameBotTextInput", "trFrameBadgeTextInput"].forEach((tid) => {
    document.getElementById(tid).addEventListener("input", () => {
      if (!document.getElementById("resultWorkspace").classList.contains("hidden")) {
        syncTrFrameFieldsToResInline();
        updateResLiveFramePreview(true);
      }
    });
  });
  document.getElementById("trResetFrameDesignBtn").addEventListener("click", () => {
    const cur = document.getElementById("trViralFrameSelect").value || "none";
    const meta = getPresetSmartMeta(cur) || {};
    resetFrameDesignControls("tr", {
      font: meta.font || "modern_bold",
      bgStyle: "preset_default",
      barColor: meta.barColor || "#C93333",
      accentColor: meta.accentColor || "#F5D033",
      borderColor: meta.borderColor || "#F5D033",
      textColor: meta.textColor || "#FFFFFF",
      useCustomText: false,
    });
    if (!document.getElementById("resultWorkspace").classList.contains("hidden")) {
      syncTrFrameFieldsToResInline();
      updateResLiveFramePreview(cur !== "none");
    }
    showAppToast("🔄 Đã đặt lại màu sắc, kiểu chữ & độ dày về mặc định chuẩn của mẫu khung!");
  });

  function renderYtAuditHtml(data, showRules = false) {
    const sc = data.score ?? 100;
    const scCol = sc >= 82 ? "#34d399" : sc >= 55 ? "#fbbf24" : "#f87171";
    let html = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
      <div style="font-size:14px;font-weight:800;color:${scCol};">🛡️ Điểm An Toàn Bản Quyền YouTube: ${sc}/100</div>
      <div style="font-size:12px;color:#e2e8f0;font-weight:600;">${escapeHtml(data.verdict || "")}</div>
    </div>`;
    (data.checks || []).forEach((c) => {
      const ico = c.status === "pass" ? "🟢" : c.status === "warn" ? "🟡" : "🔴";
      const col = c.status === "pass" ? "#a7f3d0" : c.status === "warn" ? "#fde68a" : "#fecaca";
      html += `<div style="margin-bottom:6px;padding:6px 8px;border-radius:7px;background:rgba(30,41,59,0.65);">
        <div style="font-weight:700;color:${col};">${ico} ${escapeHtml(c.title)}</div>
        <div style="color:#cbd5e1;font-size:11.8px;margin-top:2px;">${escapeHtml(c.detail)}</div>
      </div>`;
    });
    if (showRules && data.rules_guide) {
      html += `<div style="margin-top:8px;padding-top:8px;border-top:1px dashed rgba(148,163,184,0.35);">
        <div style="font-weight:700;color:#93c5fd;margin-bottom:5px;">📜 4 Nguyên Tắc Vàng Luật Bản Quyền Phim YouTube (Content-ID & Bật Kiếm Tiền YPP):</div>
        <div style="color:#cbd5e1;font-size:11.8px;margin-bottom:6px;">${escapeHtml(data.rules_guide.summary || "")}</div>`;
      (data.rules_guide.pillars || []).forEach((p) => {
        html += `<div style="margin-bottom:6px;padding:6px 8px;border-radius:7px;background:rgba(15,23,42,0.8);border-left:3px solid #38bdf8;">
          <div style="font-weight:700;color:#fde68a;">${escapeHtml(p.title)}</div>
          <div style="color:#cbd5e1;font-size:11.5px;">• <b>Luật YT:</b> ${escapeHtml(p.rule)}</div>
          <div style="color:#6ee7b7;font-size:11.5px;">• <b>Giải pháp NovaCut:</b> ${escapeHtml(p.novacut_fix)}</div>
        </div>`;
      });
      html += `</div>`;
    }
    return html;
  }

  document.getElementById("trOneClickSafeYtBtn").addEventListener("click", () => {
    applyRoom2ViralFramePreset("yt_review_2color");
    document.getElementById("trYtReupModeSelect").value = "full_fair_use_review";
    document.getElementById("trYtBgmMoodSelect").value = "suspense_thriller";
    document.getElementById("trBlurCornerSelect").value = "both_top";
    document.getElementById("blurOrigSubCheck").checked = true;
    document.getElementById("trAntiCopyrightCheck").checked = true;
    const dubAndSubRadio = document.querySelector("input[name='outputMode'][value='dub_and_sub']");
    if (dubAndSubRadio) dubAndSubRadio.checked = true;
    showAppToast("🛡️ Đã bật trọn bộ Cấu hình Chuẩn YouTube Review Fair-Use: Xoá 100% OST + Nhạc AI Độc Bản + Đổi góc 3.8s + Lời bình ngôi thứ 3 + Khung Review 2 màu!");
  });

  document.getElementById("trAuditYtSafetyBtn").addEventListener("click", async () => {
    const drawer = document.getElementById("trYtAuditDrawer");
    drawer.classList.remove("hidden");
    drawer.innerHTML = "⏳ Đang kiểm tra cấu hình & phân tích rủi ro Content-ID / YPP...";
    try {
      const r = await fetch("/api/yt-reup/audit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: state.activeJob?.job_id || "",
          video_path: trVaultVideoSelect.value || "",
          options_preview: collectTranslateOptions(),
        }),
      });
      const d = await r.json();
      drawer.innerHTML = renderYtAuditHtml(d, false);
    } catch (err) {
      drawer.textContent = `Lỗi kiểm tra: ${err.message}`;
    }
  });

  document.getElementById("trShowYtRulesBtn").addEventListener("click", async () => {
    const drawer = document.getElementById("trYtAuditDrawer");
    drawer.classList.remove("hidden");
    drawer.innerHTML = "⏳ Đang tải Cẩm nang Luật YouTube & Công thức Né Bản Quyền...";
    try {
      const r = await fetch("/api/yt-reup/audit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: state.activeJob?.job_id || "",
          options_preview: collectTranslateOptions(),
        }),
      });
      const d = await r.json();
      drawer.innerHTML = renderYtAuditHtml(d, true);
    } catch (err) {
      drawer.textContent = `Lỗi: ${err.message}`;
    }
  });

  function collectTranslateOptions() {
    const engine = translationEngine.value;
    const checkedMode = document.querySelector("input[name='outputMode']:checked");
    const tgt = targetLangSelect.value || "vi";
    return {
      output_mode: checkedMode ? checkedMode.value : "dub_and_sub",
      source_lang: sourceLangSelect.value || "auto",
      target_lang: tgt,
      extra_sub_langs: Array.from(state.extraSubLangs).filter((x) => x !== tgt),
      multi_dub_all_langs: document.getElementById("multiDubAllCheck").checked,
      whisper_model: document.getElementById("whisperModelSelect").value,
      prefer_bilibili_cc: document.getElementById("preferCcCheck").checked,
      ocr_hardsub_mode: document.getElementById("ocrHardsubSelect").value,
      custom_srt_text: state.trCustomSrtText || "",
      translation_engine: engine,
      ...(isManualTranslation(engine) && {
        api_key: document.getElementById("apiKeyInput").value.trim() || null,
        api_model: document.getElementById("apiModelInput").value.trim() || null,
      }),
      ...((engine === "openai" || engine === "deepseek") && {
        api_base_url: document.getElementById("apiBaseUrlInput").value.trim() || null,
      }),
      custom_glossary: document.getElementById("trGlossaryInput").value.trim(),
      tts_engine: document.getElementById("ttsEngineSelect").value,
      singing_mode: "speech_only",
      emotion_style: document.getElementById("emotionStyleSelect").value,
      voice_id: voiceSelect.value,
      voice_mode: document.getElementById("voiceModeSelect").value,
      vocal_isolation: document.getElementById("vocalIsolationCheck").checked,
      base_speech_rate: parseInt(document.getElementById("speechRateRange").value, 10),
      orig_duck_volume: parseInt(document.getElementById("duckVolRange").value, 10) / 100.0,
      bilingual_sub: document.getElementById("bilingualCheck").checked,
      sub_theme: subThemeSelect.value,
      sub_animation_mode: document.getElementById("trSubAnimSelect").value || "auto_theme",
      sub_highlight_color: document.getElementById("trSubHighlightColorInput").value || "#FF3DC8",
      sub_uppercase: document.getElementById("trSubUppercaseCheck").checked,
      sub_font_size: parseInt(document.getElementById("fontSizeRange").value, 10),
      blur_original_sub: document.getElementById("blurOrigSubCheck").checked,
      target_aspect: document.getElementById("targetAspectSelect").value,
      viral_frame_preset: document.getElementById("trViralFrameSelect").value || "none",
      frame_top_text: document.getElementById("trFrameTopTextInput").value.trim(),
      frame_bottom_text: document.getElementById("trFrameBotTextInput").value.trim(),
      frame_badge_text: document.getElementById("trFrameBadgeTextInput").value.trim(),
      frame_bar_color: document.getElementById("trFrameBarColorInput").value || "#C93333",
      frame_accent_color: document.getElementById("trFrameAccentColorInput").value || "#F5D033",
      frame_text_color: document.getElementById("trUseCustomTextColorCheck").checked
        ? document.getElementById("trFrameTextColorInput").value || "#FFFFFF"
        : "",
      frame_border_color: document.getElementById("trFrameBorderColorInput").value || "#F5D033",
      frame_font_family: document.getElementById("trFrameFontSelect").value || "modern_bold",
      frame_bg_style: document.getElementById("trFrameBgStyleSelect").value || "preset_default",
      frame_bar_size_pct: parseInt(document.getElementById("trFrameBarSizeRange").value || "0", 10),
      frame_font_scale_pct: parseInt(document.getElementById("trFrameFontScaleRange").value || "100", 10),
      frame_stroke_px: parseInt(document.getElementById("trFrameStrokeRange").value || "-1", 10),
      frame_border_px: parseInt(document.getElementById("trFrameBorderPxRange").value || "-1", 10),
      scrolling_ticker_text: document.getElementById("trScrollingTickerInput").value.trim(),
      anti_copyright_shield: document.getElementById("trAntiCopyrightCheck").checked,
      yt_reup_mode: document.getElementById("trYtReupModeSelect").value || "off",
      yt_bgm_mood: document.getElementById("trYtBgmMoodSelect").value || "suspense_thriller",
      blur_corner_logo: document.getElementById("trBlurCornerSelect").value || "none",
      watermark_text: document.getElementById("watermarkInput").value.trim(),
      mirror_flip: document.getElementById("mirrorFlipCheck").checked,
      vertical_flip: document.getElementById("trVertFlipCheck").checked,
      rotate_deg: parseInt(document.getElementById("trRotateSelect").value || "0", 10),
      logo_path: state.trUploadedLogoPath || "",
      logo_position: document.getElementById("trLogoPosSelect").value,
      logo_scale_pct: parseInt(document.getElementById("trLogoScaleRange").value || "15", 10),
      color_boost: document.getElementById("colorBoostCheck").checked,
    };
  }

  document.getElementById("trBackFromProgBtn").addEventListener("click", () => {
    document.getElementById("trConfigCard").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  document.getElementById("trBackToFormBtn").addEventListener("click", () => {
    document.getElementById("trConfigCard").scrollIntoView({ behavior: "smooth", block: "start" });
  });

  async function submitTranslateJob(overrideOptions = null, triggerBtn = null) {
    const options = { ...collectTranslateOptions(), ...(overrideOptions || {}) };
    if (triggerBtn) triggerBtn.disabled = true;
    const startBtnEl = document.getElementById("startBtn");
    const frameNowBtnEl = document.getElementById("trRunFrameOnlyNowBtn");
    if (startBtnEl) startBtnEl.disabled = true;
    if (frameNowBtnEl) frameNowBtnEl.disabled = true;
    document.getElementById("errorBanner").classList.add("hidden");
    try {
      if (state.trInputTab === "batch") {
        const urls = document.getElementById("batchUrlsInput").value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        if (!urls.length) throw new Error("Hãy dán ít nhất 1 link!");
        if (urls.length > 15) throw new Error("Mỗi lần dịch tối đa 15 đường dẫn. Hãy chia danh sách thành các nhóm nhỏ hơn.");
        const r = await fetch("/api/jobs/batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ urls, options }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(parseApiError(d));
        if (!d.jobs?.length) throw new Error("Không có video nào được thêm vào hàng đợi dịch.");
        watchTranslateJob(d.jobs[0].job_id);
        return;
      }
      if (state.trInputTab === "url") {
        const url = document.getElementById("biliUrlInput").value.trim();
        if (!url) throw new Error("Hãy dán đường dẫn video!");
        const r = await fetch("/api/jobs/url", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url, options }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(parseApiError(d));
        watchTranslateJob(d.job_id);
      } else {
        const fd = new FormData();
        if (state.selectedFile) fd.append("file", state.selectedFile);
        fd.append("vault_path", trVaultVideoSelect.value);
        fd.append("options_json", JSON.stringify(options));
        const r = await fetch("/api/jobs/upload", { method: "POST", body: fd });
        const d = await r.json();
        if (!r.ok) throw new Error(parseApiError(d));
        watchTranslateJob(d.job_id);
      }
    } catch (err) {
      showAppToast(err.message, true);
      if (triggerBtn) triggerBtn.disabled = false;
      if (startBtnEl) startBtnEl.disabled = false;
      if (frameNowBtnEl) frameNowBtnEl.disabled = false;
    }
  }

  async function applyVisualFrameToActiveJob(triggerBtn = null) {
    if (!state.activeJob) {
      showAppToast("Chưa có video nào đang mở bên dưới — Hãy chọn video ở trên hoặc bấm mở 1 video trong Lịch sử!", true);
      return;
    }
    if (triggerBtn) triggerBtn.disabled = true;
    const baseOpts = collectTranslateOptions();
    const prevOpts = state.activeJob.options || {};
    const hasSegs = Array.isArray(state.activeJob.segments) && state.activeJob.segments.length > 0;
    const editLg =
      state.activeViewLang && state.activeViewLang !== "orig"
        ? state.activeViewLang
        : prevOpts.target_lang || "vi";
    const segs = hasSegs ? collectEditedSegmentsFromDom(editLg) : [];

    const mergedOpts = {
      ...prevOpts,
      viral_frame_preset: baseOpts.viral_frame_preset,
      frame_top_text: baseOpts.frame_top_text,
      frame_bottom_text: baseOpts.frame_bottom_text,
      frame_badge_text: baseOpts.frame_badge_text,
      frame_bar_color: baseOpts.frame_bar_color,
      frame_accent_color: baseOpts.frame_accent_color,
      frame_text_color: baseOpts.frame_text_color,
      frame_border_color: baseOpts.frame_border_color,
      frame_font_family: baseOpts.frame_font_family,
      frame_bg_style: baseOpts.frame_bg_style,
      frame_bar_size_pct: baseOpts.frame_bar_size_pct,
      frame_font_scale_pct: baseOpts.frame_font_scale_pct,
      frame_stroke_px: baseOpts.frame_stroke_px,
      frame_border_px: baseOpts.frame_border_px,
      scrolling_ticker_text: baseOpts.scrolling_ticker_text,
      target_aspect: baseOpts.target_aspect,
      sub_theme: baseOpts.sub_theme,
      sub_animation_mode: baseOpts.sub_animation_mode,
      sub_highlight_color: baseOpts.sub_highlight_color,
      sub_uppercase: baseOpts.sub_uppercase,
      sub_font_size: baseOpts.sub_font_size,
      blur_original_sub: baseOpts.blur_original_sub,
      anti_copyright_shield: baseOpts.anti_copyright_shield,
      yt_reup_mode: baseOpts.yt_reup_mode,
      yt_bgm_mood: baseOpts.yt_bgm_mood,
      blur_corner_logo: baseOpts.blur_corner_logo,
      watermark_text: baseOpts.watermark_text,
      mirror_flip: baseOpts.mirror_flip,
      vertical_flip: baseOpts.vertical_flip,
      rotate_deg: baseOpts.rotate_deg,
      logo_path: baseOpts.logo_path || prevOpts.logo_path || "",
      logo_position: baseOpts.logo_position,
      logo_scale_pct: baseOpts.logo_scale_pct,
      color_boost: baseOpts.color_boost,
      output_mode: hasSegs ? (prevOpts.output_mode || "dub_and_sub") : "frame_only",
      target_lang: editLg,
      multi_dub_all_langs: false,
      singing_mode: "speech_only",
      custom_srt_text: "",
      reuse_existing_audio_only_visual: true,
    };

    showAppToast("⚡ Đang áp dụng Khung viền, Ghi chữ & Chống bản quyền ngay (Giữ nguyên giọng đã có — Không chạy lại AI)...");
    try {
      const r = await fetch(`/api/jobs/${state.activeJob.job_id}/rerender`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ segments: segs, options: mergedOpts }),
      });
      if (r.ok) {
        watchTranslateJob(state.activeJob.job_id);
      } else {
        const d = await r.json().catch(() => ({}));
        throw new Error(parseApiError(d, "Không thể cập nhật khung viền cho video này."));
      }
    } catch (err) {
      showAppToast(err.message, true);
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  document.getElementById("startBtn").addEventListener("click", (e) => {
    submitTranslateJob(null, e.currentTarget);
  });

  document.getElementById("trRunFrameOnlyNowBtn").addEventListener("click", (e) => {
    const frameRadio = document.querySelector("input[name='outputMode'][value='frame_only']");
    if (frameRadio) {
      document.querySelectorAll(".mode-card").forEach((x) => x.classList.remove("selected"));
      frameRadio.checked = true;
      frameRadio.closest(".mode-card")?.classList.add("selected");
    }
    const hasUrl = state.trInputTab === "url" && Boolean(document.getElementById("biliUrlInput").value.trim());
    const hasBatch = state.trInputTab === "batch" && Boolean(document.getElementById("batchUrlsInput").value.trim());
    const hasFile = state.trInputTab === "file" && Boolean(state.selectedFile || trVaultVideoSelect.value);
    if (!hasUrl && !hasBatch && !hasFile && state.activeJob) {
      applyVisualFrameToActiveJob(e.currentTarget);
      return;
    }
    submitTranslateJob({ output_mode: "frame_only", multi_dub_all_langs: false }, e.currentTarget);
  });

  document.getElementById("trApplyVisualToActiveBtn").addEventListener("click", (e) => {
    applyVisualFrameToActiveJob(e.currentTarget);
  });

  document.getElementById("resQuickChangeFrameBtn").addEventListener("click", () => {
    const box = document.getElementById("resInlineFrameEditor");
    if (box) {
      box.scrollIntoView({ behavior: "smooth", block: "center" });
      document.getElementById("resFrameTopInput")?.focus();
    }
  });

  const resDraggableLogo = document.getElementById("resDraggableLogo");
  const resDraggableLogoImg = document.getElementById("resDraggableLogoImg");
  const resLogoResizeHandle = document.getElementById("resLogoResizeHandle");
  const resLogoPosHint = document.getElementById("resLogoPosHint");
  const resLiveTopBar = document.getElementById("resLiveTopBar");
  const resLiveBotBar = document.getElementById("resLiveBotBar");
  const resLiveBadgePill = document.getElementById("resLiveBadgePill");

  function renderTwoColorPreviewHtml(rawText, baseColor, accentColor) {
    const txt = (rawText || "").trim();
    if (!txt) return "";
    const tokenRe = /\[([^\[\]]+)\]|\*([^\*]+)\*/g;
    if (tokenRe.test(txt)) {
      tokenRe.lastIndex = 0;
      let out = "";
      let last = 0;
      let m;
      while ((m = tokenRe.exec(txt)) !== null) {
        if (m.index > last) {
          out += `<span style="color:${baseColor};">${escapeHtml(txt.slice(last, m.index))}</span>`;
        }
        const hi = m[1] !== undefined ? m[1] : m[2];
        out += `<span style="color:${accentColor};">${escapeHtml(hi)}</span>`;
        last = tokenRe.lastIndex;
      }
      if (last < txt.length) {
        out += `<span style="color:${baseColor};">${escapeHtml(txt.slice(last))}</span>`;
      }
      return out;
    }
    if (txt.includes(":")) {
      const idx = txt.indexOf(":");
      const left = txt.slice(0, idx + 1) + " ";
      const right = txt.slice(idx + 1).trim();
      const pm = right.match(/^(.+?)(\s*[\(\[\{].*[\)\]\}]\s*)$/);
      if (pm) {
        return `<span style="color:${baseColor};">${escapeHtml(left)}</span><span style="color:${accentColor};">${escapeHtml(pm[1])}</span><span style="color:${baseColor};">${escapeHtml(pm[2])}</span>`;
      }
      return `<span style="color:${baseColor};">${escapeHtml(left)}</span><span style="color:${accentColor};">${escapeHtml(right)}</span>`;
    }
    const words = txt.split(/\s+/);
    if (words.length >= 5) {
      const mid = Math.floor(words.length / 2);
      const i0 = Math.max(1, mid - 1);
      const i1 = Math.min(words.length - 1, i0 + 2);
      return `<span style="color:${baseColor};">${escapeHtml(words.slice(0, i0).join(" "))} </span><span style="color:${accentColor};">${escapeHtml(words.slice(i0, i1).join(" "))}</span><span style="color:${baseColor};"> ${escapeHtml(words.slice(i1).join(" "))}</span>`;
    }
    return `<span style="color:${baseColor};">${escapeHtml(txt)}</span>`;
  }

  function hexLuminance(hex) {
    const clean = (hex || "#000000").replace("#", "");
    if (clean.length !== 6) return 0;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return 0.299 * r + 0.587 * g + 0.114 * b;
  }

  function buildStrokeCssShadow(strokePx, lightBg) {
    if (strokePx === 0) return "none";
    if (strokePx < 0) {
      return lightBg ? "none" : "0 2px 6px rgba(0,0,0,0.88)";
    }
    const px = Math.min(6, Math.max(1, Math.round(strokePx * 0.55)));
    return `-${px}px -${px}px 0 #000, ${px}px -${px}px 0 #000, -${px}px ${px}px 0 #000, ${px}px ${px}px 0 #000, 0 3px 7px rgba(0,0,0,0.85)`;
  }

  function updateResLiveFramePreview(activeEdit = true) {
    if (!resLiveTopBar || !resLiveBotBar || !resLiveBadgePill) return;
    const wrapEl = document.getElementById("resultVideoWrap");
    if (!activeEdit) {
      resLiveTopBar.classList.add("hidden");
      resLiveBotBar.classList.add("hidden");
      resLiveBadgePill.classList.add("hidden");
      if (wrapEl) wrapEl.style.outline = "";
      return;
    }
    const preset = document.getElementById("resFramePresetSelect").value || "none";
    const fontKey = document.getElementById("resFrameFontSelect").value || "modern_bold";
    const bgMode = document.getElementById("resFrameBgStyleSelect").value || "preset_default";
    const topTxt = document.getElementById("resFrameTopInput").value.trim();
    const botTxt = document.getElementById("resFrameBotInput").value.trim();
    const badgeTxt = document.getElementById("resFrameBadgeInput").value.trim();
    const barCol = document.getElementById("resFrameBarColorInput").value || "#C93333";
    const accCol = document.getElementById("resFrameAccentColorInput").value || "#F5D033";
    const useCustomTxt = document.getElementById("resUseCustomTextColorCheck").checked;
    const customTxtCol = document.getElementById("resFrameTextColorInput").value || "#FFFFFF";
    const bdrCol = document.getElementById("resFrameBorderColorInput").value || "#F5D033";
    const barSizePct = parseInt(document.getElementById("resFrameBarSizeRange").value || "0", 10);
    const fontScalePct = parseInt(document.getElementById("resFrameFontScaleRange").value || "100", 10);
    const strokePx = parseInt(document.getElementById("resFrameStrokeRange").value || "-1", 10);
    const borderPx = parseInt(document.getElementById("resFrameBorderPxRange").value || "-1", 10);

    const isDtd = preset.startsWith("dethitiengduc_");
    const isCream = preset === "dethitiengduc_cream" || preset === "fb_white_clean";
    const isFestive = preset === "dethitiengduc_festive";
    const isNavy = preset === "fb_navy_gold" || preset === "dethitiengduc_yt";
    const isNeon = preset === "yt_neon_cyber";

    let bgCss = "rgba(6,8,14,0.92)";
    let lightSurface = false;
    if (bgMode === "solid_color") {
      bgCss = barCol;
      lightSurface = hexLuminance(barCol) > 175;
    } else if (bgMode === "gradient_2color") {
      bgCss = `linear-gradient(135deg, ${barCol}, ${bdrCol})`;
      lightSurface = (hexLuminance(barCol) + hexLuminance(bdrCol)) / 2 > 180;
    } else if (bgMode === "doodle_pattern") {
      bgCss = `radial-gradient(rgba(255,255,255,0.16) 1.5px, transparent 1.5px) 0 0 / 16px 16px, ${barCol}`;
      lightSurface = hexLuminance(barCol) > 180;
    } else if (bgMode === "motion_blur") {
      bgCss = "rgba(15, 23, 42, 0.56)";
    } else if (bgMode === "german_tricolor") {
      bgCss = "linear-gradient(180deg, rgba(10,12,18,0.96), rgba(18,20,28,0.94))";
    } else {
      // preset_default — still responsive to custom bar color!
      const isDefaultRed = barCol.toUpperCase() === "#C93333";
      if (preset === "dethitiengduc_cream") {
        bgCss = isDefaultRed ? "#FBF7EF" : barCol;
        lightSurface = hexLuminance(isDefaultRed ? "#FBF7EF" : barCol) > 165;
      } else if (isFestive) {
        const c1 = isDefaultRed ? "#083E2A" : barCol;
        bgCss = `linear-gradient(135deg, ${c1}, #94181C)`;
      } else if (preset === "dethitiengduc_tiktok" || preset.startsWith("tiktok_news") || preset === "tiktok_hanoinews" || preset === "tiktok_trending_glow") {
        bgCss = "rgba(10, 18, 34, 0.68)";
      } else if (preset === "fb_white_clean") {
        const c1 = isDefaultRed ? "#FAFAFC" : barCol;
        bgCss = c1;
        lightSurface = hexLuminance(c1) > 165;
      } else if (isNavy) {
        bgCss = isDefaultRed ? "rgba(14,30,58,0.95)" : barCol;
        lightSurface = !isDefaultRed && hexLuminance(barCol) > 175;
      } else if (isNeon) {
        bgCss = isDefaultRed ? "linear-gradient(90deg,rgba(14,18,44,0.95),rgba(36,16,64,0.95))" : `linear-gradient(90deg, ${barCol}, #241040)`;
      } else if (preset === "fb_reels_meme" || preset === "yt_breaking_red" || preset === "fb_feed_4_5") {
        bgCss = barCol;
        lightSurface = hexLuminance(barCol) > 180;
      } else {
        bgCss = isDefaultRed ? "rgba(6,8,14,0.93)" : barCol;
        lightSurface = !isDefaultRed && hexLuminance(barCol) > 180;
      }
    }

    const baseInk = useCustomTxt
      ? customTxtCol
      : preset === "dethitiengduc_cream" && lightSurface
      ? "#142D55"
      : lightSurface
      ? "#111827"
      : "#FFFFFF";
    const hiInk =
      preset === "dethitiengduc_cream" && accCol.toUpperCase() === "#F5D033" && lightSurface
        ? "#E2001A"
        : preset === "fb_white_clean" && accCol.toUpperCase() === "#F5D033" && lightSurface
        ? "#DC2626"
        : accCol;

    const cssFont = FRAME_FONT_CSS_MAP[fontKey] || FRAME_FONT_CSS_MAP.modern_bold;
    const cssStyle = fontKey === "italic_drama" ? "italic" : "normal";
    const scaleMul = Math.max(0.65, Math.min(1.55, fontScalePct / 100.0));
    const shadowCss = buildStrokeCssShadow(strokePx, lightSurface);
    const hasGermanRibbon = isDtd || bgMode === "german_tricolor";
    const germanRibbonHtml = `<div style="width:100%;height:4px;display:flex;border-radius:2px;overflow:hidden;margin:1px 0;"><span style="flex:1;background:#111111;"></span><span style="flex:1;background:#E2001A;"></span><span style="flex:1;background:#F5B800;"></span></div>`;
    const dtdBrandMiniHtml = isDtd
      ? `<div style="display:inline-flex;align-items:center;gap:6px;font-family:${FRAME_FONT_CSS_MAP.rounded_edtech};font-style:normal;margin-bottom:2px;">
          <span style="display:inline-flex;flex-direction:column;align-items:center;justify-content:center;width:22px;height:22px;border-radius:6px;background:#FFFDF6;border:1.5px solid #F0A12A;color:#082E63;font-weight:900;font-size:12px;line-height:1;">D<span style="display:flex;width:15px;height:3px;margin-top:1px;"><i style="flex:1;background:#111;"></i><i style="flex:1;background:#E2001A;"></i><i style="flex:1;background:#F5B800;"></i></span></span>
          <span style="font-size:11px;font-weight:900;color:${lightSurface ? "#142D55" : "#FDE047"};letter-spacing:0.3px;">ĐỀ THI TIẾNG ĐỨC</span>
          <span style="font-size:10.5px;font-weight:800;padding:1px 7px;border-radius:99px;background:${lightSurface ? "#142D55" : "rgba(255,255,255,0.16)"};color:#FFF;">dethitiengduc.net</span>
        </div>`
      : "";
    const dtdChipsMiniHtml = isDtd
      ? `<div style="display:inline-flex;gap:5px;align-items:center;font-size:10px;font-weight:800;font-style:normal;margin-top:2px;">
          <span style="padding:1px 7px;border-radius:99px;background:#A0C814;color:#0F1E05;">Goethe</span>
          <span style="padding:1px 7px;border-radius:99px;background:#C90300;color:#FFF;">telc</span>
          <span style="padding:1px 7px;border-radius:99px;background:#0756B5;color:#FFF;">ÖSD • DTZ</span>
          <span style="padding:1px 7px;border-radius:99px;background:#F2C75B;color:#1C1608;">A1 – B2</span>
        </div>`
      : "";

    const minBarCss = barSizePct >= 8 ? `${Math.min(28, Math.round(barSizePct * 0.72))}%` : "9.5%";

    if ((topTxt || isDtd) && preset !== "none") {
      resLiveTopBar.style.background = bgCss;
      resLiveTopBar.style.minHeight = minBarCss;
      resLiveTopBar.style.fontFamily = cssFont;
      resLiveTopBar.style.fontStyle = cssStyle;
      resLiveTopBar.style.fontSize = `calc(clamp(13px, 1.8vw, 21px) * ${scaleMul.toFixed(2)})`;
      resLiveTopBar.style.textShadow = shadowCss;
      resLiveTopBar.style.backdropFilter = bgMode === "motion_blur" || preset === "dethitiengduc_tiktok" ? "blur(10px)" : "none";
      const lineHtml = topTxt ? `<div>${renderTwoColorPreviewHtml(topTxt, baseInk, hiInk)}</div>` : "";
      resLiveTopBar.innerHTML = `${dtdBrandMiniHtml}${lineHtml}${hasGermanRibbon ? germanRibbonHtml : ""}`;
      resLiveTopBar.classList.remove("hidden");
    } else {
      resLiveTopBar.classList.add("hidden");
    }

    if ((botTxt || isDtd) && preset !== "none") {
      resLiveBotBar.style.background = preset === "yt_breaking_red" && bgMode === "preset_default" ? "rgba(18,22,32,0.94)" : bgCss;
      resLiveBotBar.style.minHeight = barSizePct >= 8 ? `${Math.min(26, Math.round(barSizePct * 0.66))}%` : "8.5%";
      resLiveBotBar.style.fontFamily = cssFont;
      resLiveBotBar.style.fontStyle = cssStyle;
      resLiveBotBar.style.fontSize = `calc(clamp(12px, 1.55vw, 19px) * ${scaleMul.toFixed(2)})`;
      resLiveBotBar.style.textShadow = shadowCss;
      resLiveBotBar.style.backdropFilter = bgMode === "motion_blur" || preset === "dethitiengduc_tiktok" ? "blur(10px)" : "none";
      const botLineHtml = botTxt ? `<div>${renderTwoColorPreviewHtml(botTxt, baseInk, hiInk)}</div>` : "";
      resLiveBotBar.innerHTML = `${hasGermanRibbon ? germanRibbonHtml : ""}${botLineHtml}${dtdChipsMiniHtml}`;
      resLiveBotBar.classList.remove("hidden");
    } else {
      resLiveBotBar.classList.add("hidden");
    }

    if (badgeTxt && preset !== "none") {
      resLiveBadgePill.textContent = badgeTxt;
      resLiveBadgePill.style.fontFamily = cssFont;
      resLiveBadgePill.style.background = isDtd ? "rgba(226,0,26,0.92)" : "rgba(15,23,42,0.88)";
      resLiveBadgePill.style.color = isDtd ? "#FFFFFF" : accCol;
      resLiveBadgePill.style.borderColor = isDtd ? "#F5B800" : accCol;
      resLiveBadgePill.classList.remove("hidden");
    } else {
      resLiveBadgePill.classList.add("hidden");
    }

    if (wrapEl) {
      if (preset !== "none" && borderPx > 0) {
        wrapEl.style.outline = `${Math.min(8, Math.max(1, Math.round(borderPx * 0.6)))}px solid ${bdrCol}`;
        wrapEl.style.outlineOffset = "-3px";
      } else {
        wrapEl.style.outline = "";
      }
    }
  }

  function applyInlineResPresetSmartDefaults(preset, fillSampleIfEmpty = true) {
    document.getElementById("resFramePresetSelect").value = preset;
    document.querySelectorAll(".res-qpreset-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.rpreset === preset);
    });
    const meta = getPresetSmartMeta(preset);
    if (meta) {
      resetFrameDesignControls("res", {
        font: meta.font,
        bgStyle: "preset_default",
        barColor: meta.barColor,
        accentColor: meta.accentColor,
        borderColor: meta.borderColor,
        textColor: meta.textColor,
        useCustomText: false,
      });
      if (fillSampleIfEmpty) {
        const tEl = document.getElementById("resFrameTopInput");
        const bEl = document.getElementById("resFrameBotInput");
        const bgEl = document.getElementById("resFrameBadgeInput");
        const isDtd = preset.startsWith("dethitiengduc_");
        if (!tEl.value.trim() || isDtd) {
          if (meta.top) tEl.value = meta.top;
        }
        if (!bEl.value.trim() || isDtd) {
          if (meta.bot) bEl.value = meta.bot;
        }
        if (!bgEl.value.trim() || isDtd) {
          if (meta.badge !== undefined) bgEl.value = meta.badge;
        }
      }
    }
    updateResLiveFramePreview(preset !== "none");
  }

  document.querySelectorAll(".res-qpreset-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyInlineResPresetSmartDefaults(btn.dataset.rpreset || "none", true));
  });
  document.getElementById("resFramePresetSelect").addEventListener("change", (e) => {
    applyInlineResPresetSmartDefaults(e.target.value || "none", true);
  });
  bindFrameDesignerSliders("res", () => updateResLiveFramePreview(true));
  ["resFrameTopInput", "resFrameBotInput", "resFrameBadgeInput"].forEach((id) => {
    document.getElementById(id).addEventListener("input", () => updateResLiveFramePreview(true));
  });
  document.getElementById("resResetFrameDesignBtn").addEventListener("click", () => {
    const cur = document.getElementById("resFramePresetSelect").value || "none";
    applyInlineResPresetSmartDefaults(cur, false);
    showAppToast("🔄 Đã đặt lại màu sắc, kiểu chữ & độ dày về mặc định mẫu khung!");
  });

  function syncResDraggableLogoUI() {
    if (!resDraggableLogo) return;
    const hasLogo = Boolean(state.trUploadedLogoPath && resDraggableLogoImg.getAttribute("src"));
    resDraggableLogo.classList.toggle("hidden", !hasLogo);
    if (!hasLogo) return;
    const scalePct = parseInt(document.getElementById("resLogoScaleRange").value || "15", 10);
    const opPct = parseInt(document.getElementById("resLogoOpacityRange").value || "92", 10);
    const pos = document.getElementById("resLogoPosSelect").value || "top_right";
    resDraggableLogo.style.width = `${scalePct}%`;
    resDraggableLogo.style.opacity = String(opPct / 100.0);

    if (pos === "top_left") {
      state.resLogoX = 0.03;
      state.resLogoY = 0.04;
    } else if (pos === "top_right") {
      state.resLogoX = Math.max(0.02, 0.97 - scalePct / 100.0);
      state.resLogoY = 0.04;
    } else if (pos === "bottom_left") {
      state.resLogoX = 0.03;
      state.resLogoY = 0.78;
    } else if (pos === "bottom_right") {
      state.resLogoX = Math.max(0.02, 0.97 - scalePct / 100.0);
      state.resLogoY = 0.78;
    } else if (pos === "center") {
      state.resLogoX = Math.max(0.02, (1 - scalePct / 100.0) / 2);
      state.resLogoY = 0.42;
    }
    resDraggableLogo.style.left = `${(state.resLogoX * 100).toFixed(2)}%`;
    resDraggableLogo.style.top = `${(state.resLogoY * 100).toFixed(2)}%`;
    if (resLogoPosHint) {
      resLogoPosHint.textContent = `X: ${Math.round(state.resLogoX * 100)}% • Y: ${Math.round(state.resLogoY * 100)}%`;
    }
  }

  // Smooth mouse & touch drag directly on #resultVideoPlayer!
  let _resLogoDrag = null;
  resDraggableLogo.addEventListener("pointerdown", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const wrap = document.getElementById("resultVideoWrap");
    const wRect = wrap.getBoundingClientRect();
    const lRect = resDraggableLogo.getBoundingClientRect();
    _resLogoDrag = {
      pointerId: ev.pointerId,
      offsetX: ev.clientX - lRect.left,
      offsetY: ev.clientY - lRect.top,
      wRect,
      lW: lRect.width,
      lH: lRect.height,
    };
    resDraggableLogo.style.cursor = "grabbing";
    resDraggableLogo.setPointerCapture(ev.pointerId);
  });
  resDraggableLogo.addEventListener("pointermove", (ev) => {
    if (!_resLogoDrag || ev.pointerId !== _resLogoDrag.pointerId) return;
    const { wRect, offsetX, offsetY, lW, lH } = _resLogoDrag;
    const maxL = Math.max(1, wRect.width - lW);
    const maxT = Math.max(1, wRect.height - lH);
    const px = Math.max(0, Math.min(maxL, ev.clientX - wRect.left - offsetX));
    const py = Math.max(0, Math.min(maxT, ev.clientY - wRect.top - offsetY));
    state.resLogoX = Math.max(0.0, Math.min(0.98, px / Math.max(1, wRect.width)));
    state.resLogoY = Math.max(0.0, Math.min(0.98, py / Math.max(1, wRect.height)));
    document.getElementById("resLogoPosSelect").value = "custom_xy";
    resDraggableLogo.style.left = `${(state.resLogoX * 100).toFixed(2)}%`;
    resDraggableLogo.style.top = `${(state.resLogoY * 100).toFixed(2)}%`;
    if (resLogoPosHint) {
      resLogoPosHint.textContent = `✋ Tự do (X: ${Math.round(state.resLogoX * 100)}%, Y: ${Math.round(state.resLogoY * 100)}%)`;
    }
  });
  const _endResLogoDrag = (ev) => {
    if (!_resLogoDrag || ev.pointerId !== _resLogoDrag.pointerId) return;
    resDraggableLogo.style.cursor = "grab";
    try {
      resDraggableLogo.releasePointerCapture(ev.pointerId);
    } catch (_) {}
    _resLogoDrag = null;
  };
  resDraggableLogo.addEventListener("pointerup", _endResLogoDrag);
  resDraggableLogo.addEventListener("pointercancel", _endResLogoDrag);

  // Direct corner-drag resize + mouse-wheel zoom right on #resDraggableLogo!
  let _resLogoResize = null;
  if (resLogoResizeHandle) {
    resLogoResizeHandle.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const wrap = document.getElementById("resultVideoWrap");
      _resLogoResize = {
        pointerId: ev.pointerId,
        startX: ev.clientX,
        startScale: parseInt(document.getElementById("resLogoScaleRange").value || "15", 10),
        wrapW: Math.max(100, wrap.getBoundingClientRect().width),
      };
      resLogoResizeHandle.setPointerCapture(ev.pointerId);
    });
    resLogoResizeHandle.addEventListener("pointermove", (ev) => {
      if (!_resLogoResize || ev.pointerId !== _resLogoResize.pointerId) return;
      const dxPct = ((ev.clientX - _resLogoResize.startX) / _resLogoResize.wrapW) * 100;
      const nextScale = Math.max(5, Math.min(45, Math.round(_resLogoResize.startScale + dxPct)));
      document.getElementById("resLogoScaleRange").value = String(nextScale);
      document.getElementById("resLogoScaleLbl").textContent = `${nextScale}%`;
      document.getElementById("resLogoPosSelect").value = "custom_xy";
      syncResDraggableLogoUI();
    });
    const _endLogoResize = (ev) => {
      if (!_resLogoResize || ev.pointerId !== _resLogoResize.pointerId) return;
      try {
        resLogoResizeHandle.releasePointerCapture(ev.pointerId);
      } catch (_) {}
      _resLogoResize = null;
    };
    resLogoResizeHandle.addEventListener("pointerup", _endLogoResize);
    resLogoResizeHandle.addEventListener("pointercancel", _endLogoResize);
  }
  resDraggableLogo.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      const cur = parseInt(document.getElementById("resLogoScaleRange").value || "15", 10);
      const next = Math.max(5, Math.min(45, cur + (ev.deltaY < 0 ? 1 : -1)));
      document.getElementById("resLogoScaleRange").value = String(next);
      document.getElementById("resLogoScaleLbl").textContent = `${next}%`;
      document.getElementById("resLogoPosSelect").value = "custom_xy";
      syncResDraggableLogoUI();
    },
    { passive: false }
  );

  // Instant 5-Second Real GPU FFmpeg Preview Clip (1.5s even on 2-hour movies!)
  document.getElementById("resPreview5sBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    const btn = e.currentTarget;
    const origLabel = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang xuất thử 5s GPU...";
    try {
      const mainPlayer = document.getElementById("resultVideoPlayer");
      const tSec = Math.max(0, mainPlayer.currentTime || 0);
      const prevOpts = state.activeJob.options || {};
      const editLg =
        state.activeViewLang && state.activeViewLang !== "orig"
          ? state.activeViewLang
          : prevOpts.target_lang || "vi";
      const previewOpts = {
        ...prevOpts,
        viral_frame_preset: document.getElementById("resFramePresetSelect").value || "none",
        frame_top_text: document.getElementById("resFrameTopInput").value.trim(),
        frame_bottom_text: document.getElementById("resFrameBotInput").value.trim(),
        frame_badge_text: document.getElementById("resFrameBadgeInput").value.trim(),
        frame_bar_color: document.getElementById("resFrameBarColorInput").value || "#C93333",
        frame_accent_color: document.getElementById("resFrameAccentColorInput").value || "#F5D033",
        frame_text_color: document.getElementById("resUseCustomTextColorCheck").checked
          ? document.getElementById("resFrameTextColorInput").value || "#FFFFFF"
          : "",
        frame_border_color: document.getElementById("resFrameBorderColorInput").value || "#F5D033",
        frame_font_family: document.getElementById("resFrameFontSelect").value || "modern_bold",
        frame_bg_style: document.getElementById("resFrameBgStyleSelect").value || "preset_default",
        frame_bar_size_pct: parseInt(document.getElementById("resFrameBarSizeRange").value || "0", 10),
        frame_font_scale_pct: parseInt(document.getElementById("resFrameFontScaleRange").value || "100", 10),
        frame_stroke_px: parseInt(document.getElementById("resFrameStrokeRange").value || "-1", 10),
        frame_border_px: parseInt(document.getElementById("resFrameBorderPxRange").value || "-1", 10),
        logo_path: state.trUploadedLogoPath || "",
        logo_position: document.getElementById("resLogoPosSelect").value || "top_right",
        logo_x: Number((state.resLogoX ?? 0.80).toFixed(4)),
        logo_y: Number((state.resLogoY ?? 0.04).toFixed(4)),
        logo_scale_pct: parseInt(document.getElementById("resLogoScaleRange").value || "15", 10),
        logo_opacity: parseInt(document.getElementById("resLogoOpacityRange").value || "92", 10) / 100.0,
        target_lang: editLg,
        fast_frame_only_no_sub: document.getElementById("resFastNoSubCheck").checked,
      };
      const r = await fetch(`/api/jobs/${state.activeJob.job_id}/preview-clip`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ timestamp_sec: tSec, duration_sec: 5.0, options: previewOpts }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      const box = document.getElementById("resPreview5sBox");
      const pv = document.getElementById("resPreview5sPlayer");
      document.getElementById("resPreview5sTitle").textContent = `👁️ Bản Xem Thử 5 Giây Thật Từ GPU (Từ giây ${d.start_sec}s • 1080p Chuẩn Từng Pixel)`;
      box.classList.remove("hidden");
      pv.src = d.preview_url;
      pv.play().catch(() => {});
      showAppToast("👁️ Đã xuất xong đoạn xem thử 5 giây từ GPU!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = origLabel;
    }
  });
  document.getElementById("resClosePreview5sBtn").addEventListener("click", () => {
    const pv = document.getElementById("resPreview5sPlayer");
    pv.pause();
    pv.removeAttribute("src");
    document.getElementById("resPreview5sBox").classList.add("hidden");
  });

  const resLogoFileInput = document.getElementById("resLogoFileInput");
  document.getElementById("resPickLogoBtn").addEventListener("click", () => resLogoFileInput.click());
  resLogoFileInput.addEventListener("change", async () => {
    const f = resLogoFileInput.files?.[0];
    if (!f) return;
    try {
      const fd = new FormData();
      fd.append("logo", f);
      const r = await fetch("/api/editor/upload-logo", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      state.trUploadedLogoPath = d.logo_path;
      const objUrl = URL.createObjectURL(f);
      document.getElementById("resLogoNameLbl").textContent = `✓ ${f.name}`;
      const thumb = document.getElementById("resLogoThumb");
      thumb.src = objUrl;
      thumb.classList.remove("hidden");
      resDraggableLogoImg.src = objUrl;
      document.getElementById("resClearLogoBtn").classList.remove("hidden");
      document.getElementById("trLogoNameLbl").textContent = `✓ Đã chọn: ${f.name}`;
      document.getElementById("trClearLogoBtn").classList.remove("hidden");
      syncResDraggableLogoUI();
      showAppToast(`🏷️ Đã nạp Logo "${f.name}" — Hãy KÉO THẢ trực tiếp Logo trên màn hình video vào chỗ bạn muốn!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      resLogoFileInput.value = "";
    }
  });
  document.getElementById("resClearLogoBtn").addEventListener("click", () => {
    state.trUploadedLogoPath = "";
    document.getElementById("resLogoNameLbl").textContent = "";
    document.getElementById("resLogoThumb").classList.add("hidden");
    resDraggableLogoImg.removeAttribute("src");
    resDraggableLogo.classList.add("hidden");
    document.getElementById("resClearLogoBtn").classList.add("hidden");
    document.getElementById("trLogoNameLbl").textContent = "";
    document.getElementById("trClearLogoBtn").classList.add("hidden");
  });
  document.getElementById("resLogoPosSelect").addEventListener("change", syncResDraggableLogoUI);
  document.getElementById("resLogoScaleRange").addEventListener("input", (e) => {
    document.getElementById("resLogoScaleLbl").textContent = `${e.target.value}%`;
    syncResDraggableLogoUI();
  });
  document.getElementById("resLogoOpacityRange").addEventListener("input", (e) => {
    document.getElementById("resLogoOpacityLbl").textContent = `${e.target.value}%`;
    syncResDraggableLogoUI();
  });

  document.getElementById("resApplyInlineFrameBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    const btn = e.currentTarget;
    btn.disabled = true;
    const prevOpts = state.activeJob.options || {};
    const hasSegs = Array.isArray(state.activeJob.segments) && state.activeJob.segments.length > 0;
    const editLg =
      state.activeViewLang && state.activeViewLang !== "orig"
        ? state.activeViewLang
        : prevOpts.target_lang || "vi";
    const segs = hasSegs ? collectEditedSegmentsFromDom(editLg) : [];

    const newPreset = document.getElementById("resFramePresetSelect").value || "none";
    const newTop = document.getElementById("resFrameTopInput").value.trim();
    const newBot = document.getElementById("resFrameBotInput").value.trim();
    const newBadge = document.getElementById("resFrameBadgeInput").value.trim();
    const newBarCol = document.getElementById("resFrameBarColorInput").value || "#C93333";
    const newAccCol = document.getElementById("resFrameAccentColorInput").value || "#F5D033";
    const newUseCustomTxt = document.getElementById("resUseCustomTextColorCheck").checked;
    const newTxtCol = newUseCustomTxt ? document.getElementById("resFrameTextColorInput").value || "#FFFFFF" : "";
    const newBdrCol = document.getElementById("resFrameBorderColorInput").value || "#F5D033";
    const newFontFam = document.getElementById("resFrameFontSelect").value || "modern_bold";
    const newBgStyle = document.getElementById("resFrameBgStyleSelect").value || "preset_default";
    const newBarSz = parseInt(document.getElementById("resFrameBarSizeRange").value || "0", 10);
    const newFontScale = parseInt(document.getElementById("resFrameFontScaleRange").value || "100", 10);
    const newStrokePx = parseInt(document.getElementById("resFrameStrokeRange").value || "-1", 10);
    const newBorderPx = parseInt(document.getElementById("resFrameBorderPxRange").value || "-1", 10);
    const fastNoSub = document.getElementById("resFastNoSubCheck").checked;
    const newLogoPath = state.trUploadedLogoPath || "";
    const newLogoPos = document.getElementById("resLogoPosSelect").value || "top_right";
    const newLogoScale = parseInt(document.getElementById("resLogoScaleRange").value || "15", 10);
    const newLogoOpacity = parseInt(document.getElementById("resLogoOpacityRange").value || "92", 10) / 100.0;

    // Keep top form synced too
    document.getElementById("trViralFrameSelect").value = newPreset;
    document.getElementById("trFrameTopTextInput").value = newTop;
    document.getElementById("trFrameBotTextInput").value = newBot;
    document.getElementById("trFrameBadgeTextInput").value = newBadge;
    document.getElementById("trFrameBarColorInput").value = newBarCol;
    document.getElementById("trFrameAccentColorInput").value = newAccCol;
    document.getElementById("trUseCustomTextColorCheck").checked = newUseCustomTxt;
    if (newTxtCol) document.getElementById("trFrameTextColorInput").value = newTxtCol;
    document.getElementById("trFrameBorderColorInput").value = newBdrCol;
    document.getElementById("trFrameFontSelect").value = newFontFam;
    document.getElementById("trFrameBgStyleSelect").value = newBgStyle;
    document.getElementById("trFrameBarSizeRange").value = String(newBarSz);
    document.getElementById("trFrameBarSizeLbl").textContent = formatBarSizeLbl(newBarSz);
    document.getElementById("trFrameFontScaleRange").value = String(newFontScale);
    document.getElementById("trFrameFontScaleLbl").textContent = `${newFontScale}%`;
    document.getElementById("trFrameStrokeRange").value = String(newStrokePx);
    document.getElementById("trFrameStrokeLbl").textContent = formatStrokeOrBorderLbl(newStrokePx);
    document.getElementById("trFrameBorderPxRange").value = String(newBorderPx);
    document.getElementById("trFrameBorderPxLbl").textContent = formatStrokeOrBorderLbl(newBorderPx);
    document.getElementById("trLogoPosSelect").value = newLogoPos;
    document.getElementById("trLogoScaleRange").value = String(newLogoScale);
    document.getElementById("trLogoScaleLbl").textContent = `${newLogoScale}%`;

    const mergedOpts = {
      ...prevOpts,
      viral_frame_preset: newPreset,
      frame_top_text: newTop,
      frame_bottom_text: newBot,
      frame_badge_text: newBadge,
      frame_bar_color: newBarCol,
      frame_accent_color: newAccCol,
      frame_text_color: newTxtCol,
      frame_border_color: newBdrCol,
      frame_font_family: newFontFam,
      frame_bg_style: newBgStyle,
      frame_bar_size_pct: newBarSz,
      frame_font_scale_pct: newFontScale,
      frame_stroke_px: newStrokePx,
      frame_border_px: newBorderPx,
      logo_path: newLogoPath,
      logo_position: newLogoPos,
      logo_x: Number((state.resLogoX ?? 0.80).toFixed(4)),
      logo_y: Number((state.resLogoY ?? 0.04).toFixed(4)),
      logo_scale_pct: newLogoScale,
      logo_opacity: newLogoOpacity,
      output_mode: hasSegs ? (prevOpts.output_mode || "dub_and_sub") : "frame_only",
      target_lang: editLg,
      multi_dub_all_langs: false,
      singing_mode: "speech_only",
      custom_srt_text: "",
      reuse_existing_audio_only_visual: true,
      fast_frame_only_no_sub: fastNoSub,
    };

    showAppToast(
      fastNoSub
        ? "⚡ Đang thay Khung & Sửa Chữ chế độ SIÊU TỐC GPU (Copy âm thanh 0s, bỏ qua vẽ Sub)..."
        : "⚡ Đang thay Khung & Sửa Chữ giữ nguyên giọng đã lồng (Không chạy lại AI)..."
    );
    try {
      const r = await fetch(`/api/jobs/${state.activeJob.job_id}/rerender`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ segments: segs, options: mergedOpts }),
      });
      if (r.ok) {
        watchTranslateJob(state.activeJob.job_id);
      } else {
        const d = await r.json().catch(() => ({}));
        throw new Error(parseApiError(d, "Không thể thay khung cho video này."));
      }
    } catch (err) {
      showAppToast(err.message, true);
      btn.disabled = false;
    }
  });

  document.getElementById("trJumpToEditorFrameBtn").addEventListener("click", () => {
    document.getElementById("edFramePanel").open = true;
    const vf = document.getElementById("trViralFrameSelect").value || "none";
    document.getElementById("edViralFrameSelect").value = vf;
    document.getElementById("edFrameBarColorInput").value = document.getElementById("trFrameBarColorInput").value || "#C93333";
    document.getElementById("edFrameAccentColorInput").value = document.getElementById("trFrameAccentColorInput").value || "#F5D033";
    document.getElementById("edUseCustomTextColorCheck").checked = document.getElementById("trUseCustomTextColorCheck").checked;
    document.getElementById("edFrameTextColorInput").value = document.getElementById("trFrameTextColorInput").value || "#FFFFFF";
    document.getElementById("edFrameBorderColorInput").value = document.getElementById("trFrameBorderColorInput").value || "#F5D033";
    document.getElementById("edFrameFontSelect").value = document.getElementById("trFrameFontSelect").value || "modern_bold";
    document.getElementById("edFrameBgStyleSelect").value = document.getElementById("trFrameBgStyleSelect").value || "preset_default";
    document.getElementById("edFrameBarSizeRange").value = document.getElementById("trFrameBarSizeRange").value || "0";
    document.getElementById("edFrameBarSizeLbl").textContent = formatBarSizeLbl(document.getElementById("edFrameBarSizeRange").value);
    document.getElementById("edFrameFontScaleRange").value = document.getElementById("trFrameFontScaleRange").value || "100";
    document.getElementById("edFrameFontScaleLbl").textContent = `${document.getElementById("edFrameFontScaleRange").value}%`;
    document.getElementById("edFrameStrokeRange").value = document.getElementById("trFrameStrokeRange").value || "-1";
    document.getElementById("edFrameStrokeLbl").textContent = formatStrokeOrBorderLbl(document.getElementById("edFrameStrokeRange").value);
    document.getElementById("edFrameBorderPxRange").value = document.getElementById("trFrameBorderPxRange").value || "-1";
    document.getElementById("edFrameBorderPxLbl").textContent = formatStrokeOrBorderLbl(document.getElementById("edFrameBorderPxRange").value);
    document.getElementById("edFrameTopTextInput").value = document.getElementById("trFrameTopTextInput").value.trim();
    document.getElementById("edFrameBotTextInput").value = document.getElementById("trFrameBotTextInput").value.trim();
    document.getElementById("edFrameBadgeInput").value = document.getElementById("trFrameBadgeTextInput").value.trim();
    document.getElementById("edScrollingTickerInput").value = document.getElementById("trScrollingTickerInput").value.trim();
    document.getElementById("edSubAnimSelect").value = document.getElementById("trSubAnimSelect").value || "auto_theme";
    document.getElementById("edSubHighlightColorInput").value = document.getElementById("trSubHighlightColorInput").value || "#FF3DC8";
    document.getElementById("edSubUppercaseCheck").checked = document.getElementById("trSubUppercaseCheck").checked;
    document.getElementById("edAntiCopyrightCheck").checked = document.getElementById("trAntiCopyrightCheck").checked;
    const ytMode = document.getElementById("trYtReupModeSelect").value || "off";
    document.getElementById("edYtReupModeSelect").value = ytMode === "off" ? "off" : "shield_keep_sync";
    document.getElementById("edYtBgmMoodSelect").value = document.getElementById("trYtBgmMoodSelect").value || "suspense_thriller";
    document.getElementById("edBlurCornerSelect").value = document.getElementById("trBlurCornerSelect").value || "none";
    if (vf !== "none") {
      const meta = getPresetSmartMeta(vf);
      document.getElementById("edAspectSelect").value = meta?.edAspect || (vf.startsWith("yt_") || vf === "dethitiengduc_yt" ? "16:9" : "tiktok_9_16");
    }
    const vaultPath = trVaultVideoSelect.value || state.activeVariantDiskPath || state.activeJob?.saved_disk_path || "";
    if (vaultPath) {
      const stUrl = `/api/storage/stream-abs?path=${encodeURIComponent(vaultPath)}`;
      sendVideoToEditor(vaultPath, stUrl, vaultPath.split(/[\\/]/).pop());
    } else {
      switchWorkspace("editor", true);
    }
    setTimeout(updateFlipPreviewUI, 160);
    showAppToast("🖼️ Đã chuyển toàn bộ chữ khung, màu sắc & cấu hình chống bản quyền sang Phòng 5 Edit Pro (độc lập mọi lúc)!");
  });

  // Only the currently selected job can update the result, even when a slower
  // response from a previous job arrives after switching history entries.
  function stopJobPoll(key) {
    const active = state[key];
    if (!active) return;
    clearTimeout(active.timer);
    state[key] = null;
    active.unlock();
  }

  function watchJobResult(key, url, interval, unlock, update) {
    stopJobPoll(key);
    const current = { unlock, timer: null };
    state[key] = current;
    const poll = async () => {
      try {
        const job = await checkedRequest(url);
        if (state[key] !== current) return;
        const finished = job.status === "completed" || job.status === "failed";
        update(job, finished);
        if (finished) stopJobPoll(key);
        else current.timer = setTimeout(poll, interval);
      } catch (err) {
        if (state[key] !== current) return;
        stopJobPoll(key);
        showAppToast(err.message, true);
      }
    };
    poll();
  }

  function closeDeletedTranslation(id) {
    if (!state.activeJob || state.translationPoll || (id && state.activeJob.job_id !== id)) return;
    const result = document.getElementById("resultWorkspace");
    releaseMediaInCard(result);
    result.classList.add("hidden");
    document.getElementById("progressCard").classList.add("hidden");
    state.activeJob = null;
    state.activeVariantDiskPath = null;
  }

  function watchTranslateJob(jobId) {
    document.getElementById("resultWorkspace").classList.add("hidden");
    const progCard = document.getElementById("progressCard");
    document.getElementById("errorBanner").classList.add("hidden");
    progCard.classList.remove("hidden");
    progCard.scrollIntoView({ behavior: "smooth", block: "center" });
    const unlock = () => {
      for (const id of ["startBtn", "trRunFrameOnlyNowBtn", "trApplyVisualToActiveBtn", "resQuickChangeFrameBtn",
        "resApplyInlineFrameBtn", "rerenderBtn", "dubFromCurrentSubBtn", "dubAllSubLangsBtn"]) {
        document.getElementById(id).disabled = false;
      }
    };
    watchJobResult("translationPoll", `/api/jobs/${encodeURIComponent(jobId)}`, 1000, unlock, (job, finished) => {
      state.activeJob = job;
      document.getElementById("jobTitleHeading").textContent = job.title;
      document.getElementById("jobStepMessage").textContent = job.message;
      document.getElementById("jobPctText").textContent = `${job.progress}%`;
      document.getElementById("progressBarFill").style.width = `${job.progress}%`;

      const stepOrder = ["download", "transcribe", "translate", "dub", "render", "done"];
      const curStepIdx = stepOrder.indexOf(job.step || "download");
      document.querySelectorAll(".pipeline-steps .p-step").forEach((el, idx) => {
        el.classList.toggle("active", idx === curStepIdx);
        el.classList.toggle("done", curStepIdx > idx || job.status === "completed");
      });

      if (!finished) return;
      loadTranslateHistory();
      if (job.status === "completed") {
        showCompletedTranslate(job);
        refreshVaultData();
      } else {
        const eb = document.getElementById("errorBanner");
        eb.textContent = job.error || job.message;
        eb.classList.remove("hidden");
      }
    });
  }

  // Transcript Unlimited Undo / Redo (includes text, speaker gender, and character emotion!)
  let _lineAuditionPlayer = null;
  function captureSegSnapshot() {
    const segList = document.getElementById("segmentsList");
    return Array.from(segList.querySelectorAll(".seg-item")).map((row, idx) => ({
      idx,
      text: row.querySelector(".seg-vi-input")?.value || "",
      gender: row.querySelector(".gender-pill-btn")?.dataset.gender || "female",
      emotion: row.querySelector(".seg-emo-select")?.value || "auto",
    }));
  }

  function applySegSnapshot(snap) {
    const segList = document.getElementById("segmentsList");
    snap.forEach((it) => {
      const ta = segList.querySelector(`textarea[data-idx='${it.idx}']`);
      if (ta) ta.value = it.text;
      const gb = segList.querySelector(`.gender-pill-btn[data-gidx='${it.idx}']`);
      if (gb) {
        gb.dataset.gender = it.gender;
        gb.className = `gender-pill-btn ${it.gender}`;
        gb.textContent = it.gender === "male" ? "👨 Nam" : "👩 Nữ";
      }
      const emSel = segList.querySelector(`.seg-emo-select[data-eidx='${it.idx}']`);
      if (emSel) emSel.value = it.emotion || "auto";
    });
    updateSegUndoButtons();
  }

  function pushSegUndo() {
    state.segUndoStack.push(captureSegSnapshot());
    state.segRedoStack = [];
    updateSegUndoButtons();
  }

  function updateSegUndoButtons() {
    document.getElementById("segUndoBtn").disabled = state.segUndoStack.length === 0;
    document.getElementById("segRedoBtn").disabled = state.segRedoStack.length === 0;
  }

  document.getElementById("segUndoBtn").addEventListener("click", () => {
    if (!state.segUndoStack.length) return;
    state.segRedoStack.push(captureSegSnapshot());
    applySegSnapshot(state.segUndoStack.pop());
  });

  document.getElementById("segRedoBtn").addEventListener("click", () => {
    if (!state.segRedoStack.length) return;
    state.segUndoStack.push(captureSegSnapshot());
    applySegSnapshot(state.segRedoStack.pop());
  });

  function getLangNameById(langId) {
    if (langId === "orig") return "Ngôn ngữ gốc";
    const found = (state.cfg.target_languages || []).find((x) => x.id === langId);
    return found ? found.name : (langId || "vi").toUpperCase();
  }

  function flushDomEditsToActiveJob() {
    if (!state.activeJob || !Array.isArray(state.activeJob.segments)) return;
    const segList = document.getElementById("segmentsList");
    if (!segList || !segList.children.length) return;
    const viewLg = state.activeViewLang || state.activeJob.options?.target_lang || "vi";
    const primLg = state.activeJob.options?.target_lang || "vi";

    state.activeJob.segments.forEach((seg, idx) => {
      const ta = segList.querySelector(`textarea[data-idx='${idx}']`);
      const gb = segList.querySelector(`.gender-pill-btn[data-gidx='${idx}']`);
      const emSel = segList.querySelector(`.seg-emo-select[data-eidx='${idx}']`);
      if (gb && gb.dataset.gender) {
        seg.speaker_gender = gb.dataset.gender;
      }
      if (emSel) {
        seg.emotion_override = emSel.value || "auto";
      }
      if (ta && ta.value.trim()) {
        const val = ta.value.trim();
        if (viewLg === "orig") {
          seg.orig_text = val;
        } else {
          if (!seg.extra_translations) seg.extra_translations = {};
          seg.extra_translations[viewLg] = val;
          if (viewLg === primLg) {
            seg.vi_text = val;
          }
        }
      }
    });
  }

  function renderSegmentsForLang(job, viewLang) {
    const player = document.getElementById("resultVideoPlayer");
    const segList = document.getElementById("segmentsList");
    const primLg = job.options?.target_lang || "vi";
    document.getElementById("segmentCountSpan").textContent = (job.segments || []).length;
    document.getElementById("activeSubLangLabel").textContent =
      job.options?.output_mode === "frame_only" && !(job.segments || []).length
        ? "Đóng Khung Độc Lập"
        : getLangNameById(viewLang);
    segList.innerHTML = "";

    if (job.options?.output_mode === "frame_only" && !(job.segments || []).length) {
      segList.innerHTML = `<div class="subpanel" style="border-color:rgba(250,204,21,0.45);background:rgba(245,158,11,0.09);font-size:13px;line-height:1.6;color:#fef3c7;">
        🖼️ <strong>Bản xuất Khung Viền • Ghi Chữ &amp; Né Bản Quyền Độc Lập (Không Dịch / Không Lồng Tiếng)</strong><br/>
        <span style="color:#cbd5e1;">Video đã được xuất siêu tốc trên GPU mà không cần qua bước AI Dịch/Lồng tiếng. Bạn có thể đổi chữ khung 2 màu, đổi mẫu khung YT/FB/TikTok hoặc bật/tắt Khiên chống bản quyền ở bảng trên rồi bấm <strong>"🖼️ Đổi Khung / Ghi Chữ / Né Bản Quyền"</strong> bất cứ lúc nào!</span>
      </div>`;
      return;
    }

    (job.segments || []).forEach((seg, idx) => {
      const g = seg.speaker_gender || "female";
      const emo = seg.emotion_override || "auto";
      const d = document.createElement("div");
      d.className = "seg-item";
      d.innerHTML = `
        <div class="seg-meta" style="flex-wrap:wrap;gap:6px;">
          <button type="button" class="seg-time-btn">#${idx + 1} • ${(seg.dub_start ?? seg.start).toFixed(1)}s</button>
          <button type="button" class="gender-pill-btn ${g}" data-gender="${g}" data-gidx="${idx}">${g === "male" ? "👨 Nam" : "👩 Nữ"}</button>
          <select class="seg-emo-select" data-eidx="${idx}" title="Chọn cảm xúc diễn xuất nhân vật cho câu thoại này" style="width:auto;padding:2px 7px;font-size:11.5px;border-radius:999px;background:rgba(15,23,42,0.85);border:1px solid rgba(148,163,184,0.32);color:#fde68a;">
            <option value="auto" ${emo === "auto" ? "selected" : ""}>🎭 Tự động</option>
            <option value="angry" ${emo === "angry" ? "selected" : ""}>🔥 Tức giận / Quát</option>
            <option value="sad" ${emo === "sad" ? "selected" : ""}>😢 Buồn / Nghẹn</option>
            <option value="excited" ${emo === "excited" ? "selected" : ""}>🤩 Hào hứng / Sốc</option>
            <option value="whisper" ${emo === "whisper" ? "selected" : ""}>🤫 Thì thầm / Nhẹ</option>
            <option value="dramatic" ${emo === "dramatic" ? "selected" : ""}>🎬 Trầm hùng</option>
          </select>
          <button type="button" class="btn-ghost-sm seg-audition-btn" style="padding:2px 8px;font-size:11.2px;margin-left:auto;color:#7dd3fc;border-color:rgba(56,189,248,0.38);" title="Nghe thử ngay giọng đọc & cảm xúc của riêng câu này (< 1 giây)">🔊 Nghe thử</button>
        </div>
        <div class="seg-orig"></div>
        <textarea class="seg-vi-input" rows="2" data-idx="${idx}"></textarea>
      `;
      d.querySelector(".seg-orig").textContent = seg.orig_text;
      const ta = d.querySelector(".seg-vi-input");
      const curTxt =
        viewLang === "orig"
          ? seg.orig_text || ""
          : seg.extra_translations?.[viewLang] || (viewLang === primLg ? seg.vi_text : "") || "";
      ta.value = curTxt;
      ta.addEventListener("focus", pushSegUndo);
      d.querySelector(".seg-time-btn").addEventListener("click", () => {
        player.currentTime = seg.dub_start ?? seg.start;
        player.play();
      });
      const gb = d.querySelector(".gender-pill-btn");
      gb.addEventListener("click", () => {
        pushSegUndo();
        const ng = gb.dataset.gender === "male" ? "female" : "male";
        gb.dataset.gender = ng;
        gb.className = `gender-pill-btn ${ng}`;
        gb.textContent = ng === "male" ? "👨 Nam" : "👩 Nữ";
      });
      const emSel = d.querySelector(".seg-emo-select");
      emSel.addEventListener("change", () => pushSegUndo());
      const audBtn = d.querySelector(".seg-audition-btn");
      audBtn.addEventListener("click", async () => {
        const lineText = ta.value.trim();
        if (!lineText) return showAppToast("Câu thoại đang trống!", true);
        const origLbl = audBtn.textContent;
        audBtn.disabled = true;
        audBtn.textContent = "⏳...";
        try {
          const lgForTts = viewLang === "orig" ? (job.detected_language || primLg) : viewLang;
          const r = await fetch("/api/tts/preview-line", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              text: lineText,
              target_lang: lgForTts,
              voice_id: document.getElementById("resDubVoiceSelect").value || job.options?.voice_id || "",
              gender: gb.dataset.gender || "female",
              emotion_override: emSel.value || "auto",
              base_speech_rate: parseInt(document.getElementById("speechRateRange").value || "0", 10),
            }),
          });
          if (!r.ok) throw new Error("Không thể tạo bản nghe thử.");
          const blob = await r.blob();
          if (_lineAuditionPlayer) {
            _lineAuditionPlayer.pause();
          }
          _lineAuditionPlayer = new Audio(URL.createObjectURL(blob));
          _lineAuditionPlayer.play();
        } catch (err) {
          showAppToast(err.message, true);
        } finally {
          audBtn.disabled = false;
          audBtn.textContent = origLbl;
        }
      });
      segList.appendChild(d);
    });
  }

  // Smart Subtitle Search, Batch Find/Replace & 1-Click Corrupt Text Auto-Cleaner
  document.getElementById("segSearchInput").addEventListener("input", (e) => {
    const q = (e.target.value || "").trim().toLowerCase();
    document.querySelectorAll("#segmentsList .seg-item").forEach((row) => {
      if (!q) {
        row.classList.remove("hidden");
        return;
      }
      const orig = (row.querySelector(".seg-orig")?.textContent || "").toLowerCase();
      const val = (row.querySelector(".seg-vi-input")?.value || "").toLowerCase();
      row.classList.toggle("hidden", !orig.includes(q) && !val.includes(q));
    });
  });

  document.getElementById("segReplaceAllBtn").addEventListener("click", () => {
    const findStr = document.getElementById("segFindInput").value;
    const repStr = document.getElementById("segReplaceInput").value;
    if (!findStr) return showAppToast("Hãy nhập cụm từ cần tìm để thay thế!", true);
    const inputs = Array.from(document.querySelectorAll("#segmentsList .seg-vi-input"));
    let count = 0;
    let pushed = false;
    inputs.forEach((ta) => {
      if (ta.value.includes(findStr)) {
        if (!pushed) {
          pushSegUndo();
          pushed = true;
        }
        ta.value = ta.value.split(findStr).join(repStr);
        count += 1;
      }
    });
    if (count > 0) {
      flushDomEditsToActiveJob();
      showAppToast(`🔄 Đã thay thế "${findStr}" → "${repStr}" trong ${count} câu thoại (có thể bấm Undo nếu muốn)!`);
    } else {
      showAppToast(`Không tìm thấy câu nào chứa "${findStr}".`, true);
    }
  });

  document.getElementById("segAutoCleanBtn").addEventListener("click", () => {
    const inputs = Array.from(document.querySelectorAll("#segmentsList .seg-vi-input"));
    if (!inputs.length) return;
    pushSegUndo();
    let fixedCount = 0;
    inputs.forEach((ta) => {
      const before = ta.value;
      let cleaned = before
        .normalize("NFC")
        .replace(/[\u200B-\u200F\uFEFF\uFFFD\r]/g, "")
        .replace(/\(\s*[a-zA-Z0-9]{1,2}\s+[^)]*$/g, "")
        .replace(/\s+/g, " ")
        .replace(/\s+([,.?!:;])/g, "$1")
        .replace(/,+$/g, "")
        .trim();
      if (cleaned !== before) {
        ta.value = cleaned;
        fixedCount += 1;
      }
    });
    flushDomEditsToActiveJob();
    showAppToast(
      fixedCount > 0
        ? `🧹 Đã tự dọn sạch ký tự lỗi & chuẩn hoá dấu Unicode NFC cho ${fixedCount} câu Sub!`
        : "✅ Toàn bộ các câu Sub hiện tại đã sạch chuẩn 100%, không phát hiện ký tự lỗi!"
    );
  });

  function switchResultLanguageVersion(job, langCode, trackIdx = -1, preserveTime = true) {
    if (preserveTime && state.activeJob?.job_id === job.job_id) {
      flushDomEditsToActiveJob();
    }
    state.activeViewLang = langCode;
    state.segUndoStack = [];
    state.segRedoStack = [];
    updateSegUndoButtons();

    const player = document.getElementById("resultVideoPlayer");
    const prevTime = preserveTime ? player.currentTime || 0 : 0;
    const wasPlaying = preserveTime && !player.paused;

    const primLg = job.options?.target_lang || "vi";
    const variants = job.dubbed_variants || {};
    let activeVariant = variants[langCode] || null;
    if (!activeVariant && langCode === primLg && job.options?.output_mode !== "sub_only" && job.output_video_url) {
      activeVariant = {
        lang: primLg,
        label: getLangNameById(primLg),
        voice_id: job.options?.voice_id || "",
        video_url: job.output_video_url,
        saved_disk_path: job.saved_disk_path || "",
      };
    }

    const base = `/api/jobs/${job.job_id}/media`;
    const dubHint = document.getElementById("resDubStatusHint");

    if (langCode === "orig") {
      if (player.src !== new URL(job.orig_video_url, window.location.origin).href) {
        player.src = job.orig_video_url;
      }
      Array.from(player.textTracks).forEach((t, ti) => (t.mode = ti === trackIdx ? "showing" : "disabled"));
      document.getElementById("viewOriginalBtn").classList.add("active");
      document.getElementById("viewTranslatedBtn").classList.remove("active");
      state.activeVariantDiskPath = job.saved_disk_path || null;
    } else if (activeVariant && activeVariant.video_url) {
      // Native dubbed video exists for this language -> play THAT language's voiceover MP4!
      const targetHref = new URL(activeVariant.video_url, window.location.origin).href;
      if (player.src !== targetHref) {
        player.src = activeVariant.video_url;
      }
      const hasHardSub = job.options?.output_mode !== "dub_only";
      Array.from(player.textTracks).forEach((t, ti) => {
        t.mode = !hasHardSub && ti === trackIdx ? "showing" : "disabled";
      });
      document.getElementById("downloadVideoLink").href = `${activeVariant.video_url}${activeVariant.video_url.includes("?") ? "&" : "?"}download=true`;
      document.getElementById("downloadVideoLink").textContent =
        job.options?.output_mode === "frame_only"
          ? "⬇️ Tải Video Đã Đóng Khung (.MP4)"
          : `⬇️ Tải Video (${langCode.toUpperCase()} .MP4)`;
      state.activeVariantDiskPath = activeVariant.saved_disk_path || job.saved_disk_path || null;
      document.getElementById("viewTranslatedBtn").classList.add("active");
      document.getElementById("viewOriginalBtn").classList.remove("active");
      if (dubHint) {
        dubHint.textContent = `✅ Đang phát Bản Lồng Tiếng ${getLangNameById(langCode)} chuẩn! Bạn có thể sửa chữ Sub dưới rồi xuất lại.`;
      }
    } else {
      // Sub-only version for this language -> play clean original audio + live VTT subtitle (NEVER wrong Vietnamese voice!)
      const subOnlyUrl = langCode === primLg && job.options?.output_mode === "sub_only" ? job.output_video_url : job.orig_video_url;
      const targetHref = new URL(subOnlyUrl, window.location.origin).href;
      if (player.src !== targetHref) {
        player.src = subOnlyUrl;
      }
      const burnedPrimary = langCode === primLg && job.options?.output_mode === "sub_only";
      Array.from(player.textTracks).forEach((t, ti) => {
        t.mode = !burnedPrimary && ti === trackIdx ? "showing" : "disabled";
      });
      document.getElementById("downloadVideoLink").href = `${base}/output.mp4?download=true`;
      document.getElementById("downloadVideoLink").textContent = `⬇️ Tải Video (.MP4)`;
      state.activeVariantDiskPath = job.saved_disk_path || null;
      if (dubHint) {
        dubHint.textContent = `💬 Bản ${getLangNameNameSafe(langCode)} hiện mới có Phụ đề — Bấm "🎙️ Lồng Tiếng Bản Này Theo Sub" để tạo giọng ${langCode.toUpperCase()} ngay!`;
      }
    }

    if (preserveTime && prevTime > 0) {
      player.currentTime = prevTime;
      if (wasPlaying) player.play().catch(() => {});
    }

    if (langCode !== "orig") {
      const resDubLang = document.getElementById("resDubLangSelect");
      const resDubVoice = document.getElementById("resDubVoiceSelect");
      if (resDubLang) {
        resDubLang.value = langCode;
        populateVoicesInto(resDubVoice, langCode, activeVariant?.voice_id || (langCode === primLg ? job.options?.voice_id : null));
      }
    }

    const subBar = document.getElementById("liveSubTrackBar");
    subBar.querySelectorAll(".lang-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.lang === langCode);
    });

    renderSegmentsForLang(job, langCode);
  }

  function getLangNameNameSafe(lg) {
    return getLangNameById(lg);
  }

  function showCompletedTranslate(job) {
    document.getElementById("progressCard").classList.add("hidden");
    document.getElementById("errorBanner").classList.add("hidden");
    state.segUndoStack = [];
    state.segRedoStack = [];
    updateSegUndoButtons();

    document.getElementById("resultWorkspace").classList.remove("hidden");
    document.getElementById("resultVideoTitle").textContent = job.title;
    const primLg = job.options?.target_lang || "vi";
    const isFrameOnlyNoSeg = job.options?.output_mode === "frame_only" && !(job.segments || []).length;
    const variants = job.dubbed_variants || {};
    const dubbedCount = isFrameOnlyNoSeg
      ? 0
      : Object.keys(variants).length || (job.options?.output_mode !== "sub_only" ? 1 : 0);

    const detBadge = document.getElementById("detectedLangBadge");
    if (detBadge) {
      if (isFrameOnlyNoSeg) {
        detBadge.textContent = "✓ 🖼️ Đóng Khung • Ghi Chữ & Né Bản Quyền Độc Lập (Không Dịch / Không Lồng Tiếng)";
      } else {
        const srcLg = (job.detected_language || "auto").toUpperCase();
        const modeTag = dubbedCount > 0 ? `🎙️ Đã lồng tiếng ${dubbedCount} ngôn ngữ` : "💬 Bản Phụ đề";
        detBadge.textContent = `✓ ${modeTag} • Gốc: ${srcLg} → Chính: ${primLg.toUpperCase()} (${(job.segments || []).length} câu)`;
      }
    }

    document.getElementById("dubFromSubBox").classList.toggle("hidden", isFrameOnlyNoSeg);
    document.getElementById("downloadBiSrtLink").classList.toggle("hidden", isFrameOnlyNoSeg);

    // Populate inline Quick Frame & Text Editor right below the video player!
    const jo = job.options || {};
    document.getElementById("resFramePresetSelect").value = jo.viral_frame_preset || "none";
    document.querySelectorAll(".res-qpreset-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.rpreset === (jo.viral_frame_preset || "none"));
    });
    document.getElementById("resFrameTopInput").value = jo.frame_top_text || "";
    document.getElementById("resFrameBotInput").value = jo.frame_bottom_text || "";
    document.getElementById("resFrameBadgeInput").value = jo.frame_badge_text || "";
    document.getElementById("resFrameBarColorInput").value = jo.frame_bar_color || "#C93333";
    document.getElementById("resFrameAccentColorInput").value = jo.frame_accent_color || "#F5D033";
    const hasSavedCustomTxt = Boolean((jo.frame_text_color || "").trim());
    document.getElementById("resUseCustomTextColorCheck").checked = hasSavedCustomTxt;
    document.getElementById("resFrameTextColorInput").value = hasSavedCustomTxt ? jo.frame_text_color : "#FFFFFF";
    document.getElementById("resFrameBorderColorInput").value = jo.frame_border_color || "#F5D033";
    document.getElementById("resFrameFontSelect").value = jo.frame_font_family || "modern_bold";
    document.getElementById("resFrameBgStyleSelect").value = jo.frame_bg_style || "preset_default";
    document.getElementById("resFrameBarSizeRange").value = String(jo.frame_bar_size_pct ?? 0);
    document.getElementById("resFrameBarSizeLbl").textContent = formatBarSizeLbl(jo.frame_bar_size_pct ?? 0);
    document.getElementById("resFrameFontScaleRange").value = String(jo.frame_font_scale_pct ?? 100);
    document.getElementById("resFrameFontScaleLbl").textContent = `${jo.frame_font_scale_pct ?? 100}%`;
    document.getElementById("resFrameStrokeRange").value = String(jo.frame_stroke_px ?? -1);
    document.getElementById("resFrameStrokeLbl").textContent = formatStrokeOrBorderLbl(jo.frame_stroke_px ?? -1);
    document.getElementById("resFrameBorderPxRange").value = String(jo.frame_border_px ?? -1);
    document.getElementById("resFrameBorderPxLbl").textContent = formatStrokeOrBorderLbl(jo.frame_border_px ?? -1);
    document.getElementById("resLogoPosSelect").value = jo.logo_position || "top_right";
    state.resLogoX = jo.logo_x ?? 0.80;
    state.resLogoY = jo.logo_y ?? 0.04;
    document.getElementById("resLogoScaleRange").value = String(jo.logo_scale_pct || 15);
    document.getElementById("resLogoScaleLbl").textContent = `${jo.logo_scale_pct || 15}%`;
    const opPct = Math.round((jo.logo_opacity ?? 0.92) * 100);
    document.getElementById("resLogoOpacityRange").value = String(opPct);
    document.getElementById("resLogoOpacityLbl").textContent = `${opPct}%`;
    if (jo.logo_path && !state.trUploadedLogoPath) {
      state.trUploadedLogoPath = jo.logo_path;
      const logoStream = `/api/storage/stream-abs?path=${encodeURIComponent(jo.logo_path)}`;
      document.getElementById("resLogoNameLbl").textContent = `✓ ${jo.logo_path.split(/[\\/]/).pop()}`;
      document.getElementById("resLogoThumb").src = logoStream;
      document.getElementById("resLogoThumb").classList.remove("hidden");
      resDraggableLogoImg.src = logoStream;
      document.getElementById("resClearLogoBtn").classList.remove("hidden");
    }
    syncResDraggableLogoUI();
    updateResLiveFramePreview(false);
    document.getElementById("segToolsBar")?.classList.toggle("hidden", isFrameOnlyNoSeg);
    document.getElementById("resApplyInlineFrameBtn").disabled = false;

    document.getElementById("resDubVoiceModeSelect").value = job.options?.voice_mode || "auto_gender";
    document.getElementById("resDubKeepSubCheck").checked = job.options?.output_mode !== "dub_only";
    document.getElementById("resDubVocalIsoCheck").checked = Boolean(job.options?.vocal_isolation);
    document.getElementById("dubFromCurrentSubBtn").disabled = false;
    document.getElementById("dubAllSubLangsBtn").disabled = false;
    document.getElementById("rerenderBtn").disabled = false;

    const player = document.getElementById("resultVideoPlayer");
    player.innerHTML = "";
    (job.subtitle_tracks || []).forEach((tr) => {
      const tk = document.createElement("track");
      tk.kind = "subtitles";
      tk.label = tr.label;
      tk.srclang = tr.lang === "orig" ? "und" : tr.lang;
      tk.src = tr.vtt_url;
      player.appendChild(tk);
    });

    const subBar = document.getElementById("liveSubTrackBar");
    subBar.innerHTML = `<span class="small-note" style="align-self:center;margin-right:4px;">🌍 Chọn Bản Ngôn Ngữ (Video + Giọng + Sub):</span>`;

    (job.subtitle_tracks || []).forEach((tr, idx) => {
      const b = document.createElement("button");
      b.type = "button";
      b.dataset.lang = tr.lang;
      const isDubbed = Boolean(
        variants[tr.lang] || (tr.lang === primLg && job.options?.output_mode !== "sub_only")
      );
      b.className = `lang-chip ${tr.lang === primLg ? "active" : ""}`;
      b.textContent = tr.lang === "orig" ? tr.label : `${isDubbed ? "🎙️" : "💬"} ${tr.label}`;
      b.addEventListener("click", () => {
        switchResultLanguageVersion(job, tr.lang, idx, true);
      });
      subBar.appendChild(b);
    });

    const base = `/api/jobs/${job.job_id}/media`;
    document.getElementById("downloadBiSrtLink").href = `${base}/subtitles_bilingual.srt?download=true`;

    const srtGrid = document.getElementById("multiSrtLinks");
    srtGrid.innerHTML = "";
    (job.subtitle_tracks || []).forEach((tr) => {
      const a = document.createElement("a");
      a.className = "srt-pill-link";
      a.href = `${tr.srt_url}${tr.srt_url.includes("?") ? "&" : "?"}download=true`;
      a.textContent = `⬇️ Sub ${tr.label} (.SRT)`;
      srtGrid.appendChild(a);
    });
    Object.values(variants).forEach((v) => {
      if (v && v.video_url) {
        const av = document.createElement("a");
        av.className = "srt-pill-link";
        av.style.borderColor = "rgba(16,185,129,0.55)";
        av.style.color = "#6ee7b7";
        av.href = `${v.video_url}${v.video_url.includes("?") ? "&" : "?"}download=true`;
        av.textContent = `🎬 Video Lồng Tiếng ${v.label} (.MP4)`;
        srtGrid.appendChild(av);
      }
    });

    if (job.social_pack) {
      document.getElementById("socialKitBox").classList.remove("hidden");
      document.getElementById("socialTitlesList").innerHTML = (job.social_pack.titles || []).map((t) => `<div>${t}</div>`).join("");
      document.getElementById("socialSummaryText").textContent = job.social_pack.summary || "";
      document.getElementById("socialHashtagsText").textContent = job.social_pack.hashtags || "";
    }

    const primTrackIdx = (job.subtitle_tracks || []).findIndex((t) => t.lang === primLg);
    switchResultLanguageVersion(job, primLg, primTrackIdx >= 0 ? primTrackIdx : 0, false);
  }

  document.getElementById("revealTranslatedBtn").addEventListener("click", () =>
    revealPathInFinder(state.activeVariantDiskPath || state.activeJob?.saved_disk_path || null)
  );
  document.getElementById("saveTranslatedMacBtn").addEventListener("click", (ev) =>
    saveToMacDownloads(state.activeVariantDiskPath || state.activeJob?.saved_disk_path || null, ev.target)
  );
  document.getElementById("exportResultToCapcutBtn").addEventListener("click", (ev) => {
    if (!state.activeJob?.job_id) return showAppToast("Chưa có tiến trình dịch nào được chọn.", true);
    const chosenLg =
      state.activeViewLang && state.activeViewLang !== "orig"
        ? state.activeViewLang
        : state.activeJob.options?.target_lang || "vi";
    quickExportToCapcut(
      {
        job_id: state.activeJob.job_id,
        subtitle_lang: chosenLg,
        use_clean_source_video: true,
        open_capcut_after: true,
      },
      ev.currentTarget
    );
  });
  async function openCapcut() {
    try {
      const d = await checkedRequest("/api/capcut/open-app", { method: "POST" });
      showAppToast(d.mode === "web_editor" ? "Đang mở CapCut trên trình duyệt…" : "Đang mở CapCut Desktop…");
    } catch (err) {
      showAppToast(err.message, true);
    }
  }
  document.getElementById("openCapcutDirectBtn").addEventListener("click", openCapcut);
  document.getElementById("viewTranslatedBtn").addEventListener("click", () => {
    if (!state.activeJob) return;
    const lg =
      state.activeViewLang && state.activeViewLang !== "orig"
        ? state.activeViewLang
        : state.activeJob.options?.target_lang || "vi";
    const idx = (state.activeJob.subtitle_tracks || []).findIndex((t) => t.lang === lg);
    switchResultLanguageVersion(state.activeJob, lg, idx, true);
  });
  document.getElementById("viewOriginalBtn").addEventListener("click", () => {
    if (!state.activeJob?.orig_video_url) return;
    const idx = (state.activeJob.subtitle_tracks || []).findIndex((t) => t.lang === "orig");
    switchResultLanguageVersion(state.activeJob, "orig", idx, true);
  });
  document.getElementById("copySocialBtn").addEventListener("click", async (ev) => {
    const sp = state.activeJob?.social_pack;
    if (!sp) return;
    const txt = [...(sp.titles || []), "", sp.summary || "", "", sp.hashtags || ""].join("\n");
    await navigator.clipboard.writeText(txt);
    ev.target.textContent = "✓ Đã Copy!";
    setTimeout(() => (ev.target.textContent = "📋 Copy"), 1400);
  });

  function collectEditedSegmentsFromDom(targetLangForSave = null) {
    flushDomEditsToActiveJob();
    const tgt = targetLangForSave || state.activeViewLang || state.activeJob?.options?.target_lang || "vi";
    return (state.activeJob?.segments || []).map((seg) => {
      const copyExtra = { ...(seg.extra_translations || {}) };
      const bestTxt = copyExtra[tgt] || (tgt === state.activeJob?.options?.target_lang ? seg.vi_text : "") || "";
      return {
        ...seg,
        vi_text: bestTxt || seg.vi_text,
        extra_translations: copyExtra,
      };
    });
  }

  document.getElementById("resDubLangSelect").addEventListener("change", (ev) => {
    const newLg = ev.target.value;
    populateVoicesInto(document.getElementById("resDubVoiceSelect"), newLg);
    if (state.activeJob) {
      const trIdx = (state.activeJob.subtitle_tracks || []).findIndex((t) => t.lang === newLg);
      if (trIdx >= 0) {
        switchResultLanguageVersion(state.activeJob, newLg, trIdx, true);
      }
    }
  });

  document.getElementById("rewriteSubFairUseBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    const btn = e.currentTarget;
    btn.disabled = true;
    const oldTxt = btn.textContent;
    btn.textContent = "⏳ Đang viết lại lời Bình Fair-Use...";
    try {
      const r = await fetch(`/api/yt-reup/rewrite-job/${state.activeJob.job_id}`, { method: "POST" });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không thể chuyển thể lời bình."));
      document.getElementById("trYtReupModeSelect").value = "full_fair_use_review";
      document.getElementById("trAntiCopyrightCheck").checked = true;
      state.activeJob = d;
      showCompletedTranslate(d);
      showAppToast("🎬 Đã chuyển thể lời thoại sang văn phong Bình luận Review Phim ngôi thứ 3! Bấm '🎙️ Lồng Tiếng Bản Này Theo Sub' để thu giọng mới + xoá 100% OST gốc.");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = oldTxt;
    }
  });

  document.getElementById("auditActiveJobYtBtn").addEventListener("click", async () => {
    if (!state.activeJob) return;
    const drawer = document.getElementById("trYtAuditDrawer");
    drawer.classList.remove("hidden");
    const r = await fetch("/api/yt-reup/audit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: state.activeJob.job_id }),
    });
    const d = await r.json();
    drawer.innerHTML = renderYtAuditHtml(d, true);
    drawer.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  document.getElementById("rerenderBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    e.target.disabled = true;
    const editLg =
      state.activeViewLang && state.activeViewLang !== "orig"
        ? state.activeViewLang
        : state.activeJob.options?.target_lang || "vi";
    const updatedSegments = collectEditedSegmentsFromDom(editLg);
    const baseOpts = collectTranslateOptions();
    const hasVariantDub = Boolean(
      state.activeJob.dubbed_variants?.[editLg] ||
        (editLg === state.activeJob.options?.target_lang && state.activeJob.options?.output_mode !== "sub_only")
    );
    const mergedOpts = {
      ...baseOpts,
      output_mode: hasVariantDub ? (state.activeJob.options?.output_mode === "dub_only" ? "dub_only" : "dub_and_sub") : "sub_only",
      target_lang: editLg,
      voice_id: document.getElementById("resDubVoiceSelect").value || state.activeJob.options?.voice_id || baseOpts.voice_id,
      multi_dub_all_langs: false,
      singing_mode: "speech_only",
      custom_srt_text: "",
    };
    const r = await fetch(`/api/jobs/${state.activeJob.job_id}/rerender`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ segments: updatedSegments, options: mergedOpts }),
    });
    if (r.ok) watchTranslateJob(state.activeJob.job_id);
    else {
      e.target.disabled = false;
      showAppToast("Không thể xuất lại tiến trình này.", true);
    }
  });

  document.getElementById("dubFromCurrentSubBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    const btn = e.currentTarget;
    btn.disabled = true;
    const keepSub = document.getElementById("resDubKeepSubCheck").checked;
    const dubLang = document.getElementById("resDubLangSelect").value || "vi";
    const dubVoice = document.getElementById("resDubVoiceSelect").value;
    const dubVoiceMode = document.getElementById("resDubVoiceModeSelect").value || "auto_gender";
    const vocalIso = document.getElementById("resDubVocalIsoCheck").checked;
    const updatedSegments = collectEditedSegmentsFromDom(dubLang);

    const baseOpts = collectTranslateOptions();
    const allKnownExtras = Array.from(
      new Set([
        ...(state.activeJob.options?.extra_sub_langs || []),
        state.activeJob.options?.target_lang || "vi",
        ...baseOpts.extra_sub_langs,
      ])
    ).filter((x) => x && x !== dubLang);

    const dubOpts = {
      ...baseOpts,
      output_mode: keepSub ? "dub_and_sub" : "dub_only",
      target_lang: dubLang,
      extra_sub_langs: allKnownExtras,
      multi_dub_all_langs: false,
      voice_id: dubVoice,
      voice_mode: dubVoiceMode,
      vocal_isolation: vocalIso,
      singing_mode: "speech_only",
      custom_srt_text: "",
    };

    showAppToast(`🎙️ Đang lồng tiếng ${getLangNameById(dubLang)} bám chuẩn 100% theo bản Sub...`);
    const r = await fetch(`/api/jobs/${state.activeJob.job_id}/rerender`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ segments: updatedSegments, options: dubOpts }),
    });
    if (r.ok) {
      watchTranslateJob(state.activeJob.job_id);
    } else {
      btn.disabled = false;
      const errData = await r.json().catch(() => ({}));
      showAppToast(parseApiError(errData, "Không thể khởi chạy lồng tiếng theo Sub."), true);
    }
  });

  document.getElementById("dubAllSubLangsBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    const btn = e.currentTarget;
    btn.disabled = true;
    const keepSub = document.getElementById("resDubKeepSubCheck").checked;
    const dubLang = document.getElementById("resDubLangSelect").value || state.activeJob.options?.target_lang || "vi";
    const dubVoice = document.getElementById("resDubVoiceSelect").value;
    const dubVoiceMode = document.getElementById("resDubVoiceModeSelect").value || "auto_gender";
    const vocalIso = document.getElementById("resDubVocalIsoCheck").checked;
    const updatedSegments = collectEditedSegmentsFromDom(dubLang);

    const baseOpts = collectTranslateOptions();
    const trackLangs = (state.activeJob.subtitle_tracks || []).map((t) => t.lang).filter((x) => x && x !== "orig");
    const allExtras = Array.from(
      new Set([...trackLangs, ...(state.activeJob.options?.extra_sub_langs || []), ...baseOpts.extra_sub_langs])
    ).filter((x) => x && x !== dubLang);

    const dubAllOpts = {
      ...baseOpts,
      output_mode: keepSub ? "dub_and_sub" : "dub_only",
      target_lang: dubLang,
      extra_sub_langs: allExtras,
      multi_dub_all_langs: true,
      voice_id: dubVoice,
      voice_mode: dubVoiceMode,
      vocal_isolation: vocalIso,
      singing_mode: "speech_only",
      custom_srt_text: "",
    };

    showAppToast(`🌍 Đang tự động Lồng tiếng giọng bản xứ cho toàn bộ ${1 + allExtras.length} ngôn ngữ...`);
    const r = await fetch(`/api/jobs/${state.activeJob.job_id}/rerender`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ segments: updatedSegments, options: dubAllOpts }),
    });
    if (r.ok) {
      watchTranslateJob(state.activeJob.job_id);
    } else {
      btn.disabled = false;
      const errData = await r.json().catch(() => ({}));
      showAppToast(parseApiError(errData, "Không thể lồng tiếng đồng loạt."), true);
    }
  });

  async function loadTranslateHistory() {
    const r = await fetch("/api/jobs");
    if (!r.ok) return;
    const jobs = await r.json();
    const hl = document.getElementById("historyList");
    hl.innerHTML = jobs.length ? "" : `<p class="empty-text">Chưa có video nào được dịch.</p>`;
    jobs.forEach((job) => {
      const d = document.createElement("div");
      d.className = "history-item";
      d.style.display = "flex";
      d.style.justifyContent = "space-between";
      d.style.alignItems = "center";
      d.style.gap = "10px";
      d.innerHTML = `
        <div style="flex:1;cursor:pointer;" class="hist-main">
          <div class="history-title"></div>
          <div class="history-sub">${job.status === "completed" ? "✅ Đã lưu tệp" : job.status} • ${job.options?.output_mode === "frame_only" ? "🖼️ Khung & Né BQ Độc lập" : (job.options?.target_lang || "vi").toUpperCase()}</div>
        </div>
        <div style="display:flex;gap:6px;align-items:center;">
          ${job.status === "completed" ? `<button type="button" class="btn-ghost-sm hist-capcut" style="color:#6ee7b7;border-color:rgba(16,185,129,0.45);">✂️ CapCut</button>` : ""}
          <button type="button" class="btn-del-vid hist-del">🗑️ Xoá</button>
        </div>
      `;
      d.querySelector(".history-title").textContent = job.title;
      d.querySelector(".hist-main").addEventListener("click", async () => {
        try {
          const fullJob = await checkedRequest(`/api/jobs/${encodeURIComponent(job.job_id)}`);
          stopJobPoll("translationPoll");
          state.activeJob = fullJob;
          if (fullJob.status === "completed") showCompletedTranslate(fullJob);
          else watchTranslateJob(fullJob.job_id);
        } catch (err) {
          showAppToast(err.message, true);
        }
      });
      const ccBtn = d.querySelector(".hist-capcut");
      if (ccBtn) {
        ccBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          quickExportToCapcut({ job_id: job.job_id, use_clean_source_video: true, open_capcut_after: true }, ev.currentTarget);
        });
      }
      d.querySelector(".hist-del").addEventListener("click", async (ev) => {
        ev.stopPropagation();
        await removeHistoryItem(`/api/jobs/${encodeURIComponent(job.job_id)}`, ev.currentTarget, loadTranslateHistory,
          () => closeDeletedTranslation(job.job_id));
      });
      hl.appendChild(d);
    });
  }
  document.getElementById("refreshHistoryBtn").addEventListener("click", loadTranslateHistory);
  document.getElementById("clearHistoryBtn").addEventListener("click", async () => {
    const ok = await openCustomConfirmModal("Xóa lịch sử dịch?", "Xóa dự án đã kết thúc và dữ liệu sửa phụ đề. Giữ lại video đã xuất và các mục đang xử lý.", "Xóa lịch sử");
    if (ok) await clearHistory("/api/jobs/clear", loadTranslateHistory, closeDeletedTranslation);
  });

  // ===========================================================================
  // ROOM 3: VIDEO NARRATOR (SEND CONTENT -> READS IN VIDEO + ALIGNED SUB) & TTS
  // ===========================================================================
  const ttsTabVideoBtn = document.getElementById("ttsTabVideoBtn");
  const ttsTabAudioBtn = document.getElementById("ttsTabAudioBtn");
  const ttsPanelVideo = document.getElementById("ttsPanelVideo");
  const ttsPanelAudio = document.getElementById("ttsPanelAudio");

  function switchTtsSubTab(sub, recordNav = true) {
    if (recordNav && sub !== state.currentTtsSubTab) pushNavHistory();
    state.currentTtsSubTab = sub;
    const isVid = sub === "video";
    ttsTabVideoBtn.classList.toggle("active", isVid);
    ttsTabAudioBtn.classList.toggle("active", !isVid);
    ttsPanelVideo.classList.toggle("hidden", !isVid);
    ttsPanelAudio.classList.toggle("hidden", isVid);
  }
  ttsTabVideoBtn.addEventListener("click", () => switchTtsSubTab("video", true));
  ttsTabAudioBtn.addEventListener("click", () => switchTtsSubTab("audio", true));

  const narLangSelect = document.getElementById("narLangSelect");
  const narVoiceSelect = document.getElementById("narVoiceSelect");
  const narSubThemeSelect = document.getElementById("narSubThemeSelect");
  const narScriptInput = document.getElementById("narScriptInput");
  const narVideoFileInput = document.getElementById("narVideoFileInput");
  const narVideoUrlInput = document.getElementById("narVideoUrlInput");

  narLangSelect.addEventListener("change", () => populateVoicesInto(narVoiceSelect, narLangSelect.value));
  document.getElementById("narRateRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("narRateLbl").textContent = `${v >= 0 ? "+" : ""}${v}%`;
  });
  document.getElementById("narSubMarginRange").addEventListener("input", (e) => {
    document.getElementById("narSubMarginLbl").textContent = `${e.target.value}%`;
  });
  document.getElementById("narSubPosSelect").addEventListener("change", (e) => {
    const p = e.target.value;
    const defMargin = p === "bottom" ? 7 : p === "center" ? 44 : 14;
    document.getElementById("narSubMarginRange").value = defMargin;
    document.getElementById("narSubMarginLbl").textContent = `${defMargin}%`;
  });
  document.getElementById("narSubSizeRange").addEventListener("input", (e) => {
    document.getElementById("narSubSizeLbl").textContent = e.target.value;
  });

  narVideoFileInput.addEventListener("change", () => {
    if (narVideoFileInput.files?.[0]) {
      narVaultVideoSelect.value = "";
      narVideoUrlInput.value = "";
    }
  });
  narVaultVideoSelect.addEventListener("change", () => {
    if (narVaultVideoSelect.value) {
      narVideoFileInput.value = "";
      narVideoUrlInput.value = "";
    }
  });

  document.getElementById("narPickBigFileBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true;
    try {
      const d = await pickLocalVideo();
      if (d.picked) {
        narVideoFileInput.value = "";
        narVideoUrlInput.value = "";
        ensureOptionInSelect(narVaultVideoSelect, d.abs_path, `[Trên máy] ${d.name} (${d.size_mb} MB)`, d.stream_url);
      }
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("narSampleReviewBtn").addEventListener("click", () => {
    narScriptInput.value =
      "[Nữ]: Bạn có bao giờ tự hỏi khoảnh khắc ấn tượng nhất trong đoạn video này ẩn chứa điều gì đặc biệt không?\n[Nam]: Hãy nhìn thật kỹ từng khung hình phía trước, vì chỉ trong vài giây tới mọi chi tiết đều sẽ khiến bạn bất ngờ!\n[Nữ]: Nhớ bấm theo dõi kênh để không bỏ lỡ những câu chuyện thú vị tiếp theo nhé!";
  });

  const narTxtFileInput = document.getElementById("narTxtFileInput");
  document.getElementById("narLoadTxtBtn").addEventListener("click", () => narTxtFileInput.click());
  narTxtFileInput.addEventListener("change", async () => {
    const f = narTxtFileInput.files?.[0];
    if (!f) return;
    const raw = await f.text();
    const cleaned = f.name.toLowerCase().endsWith(".srt")
      ? raw
          .split(/\r?\n/)
          .filter((ln) => ln.trim() && !/^\d+$/.test(ln.trim()) && !ln.includes("-->"))
          .join("\n")
      : raw;
    narScriptInput.value = cleaned.trim();
    if (!document.getElementById("narTitleInput").value.trim()) {
      document.getElementById("narTitleInput").value = f.name.replace(/\.[^.]+$/, "");
    }
    narTxtFileInput.value = "";
  });

  document.getElementById("startNarratorBtn").addEventListener("click", async (e) => {
    const txt = narScriptInput.value.trim();
    if (!txt) return showAppToast("Hãy nhập nội dung kịch bản bạn muốn AI đọc lồng vào Video!", true);
    const upFile = narVideoFileInput.files?.[0];
    const vPath = narVaultVideoSelect.value;
    const vUrl = narVideoUrlInput.value.trim();
    if (!upFile && !vPath && !vUrl) {
      return showAppToast("Hãy chọn 1 Video từ Kho Tệp, từ máy hoặc dán Link YouTube/TikTok!", true);
    }

    const btn = e.target;
    btn.disabled = true;
    const hasDialogueTags = /\[?(nữ|nu|nam|female|male)\]?\s*[:\-]/i.test(txt);

    const payload = {
      title: document.getElementById("narTitleInput").value.trim() || "Video_AI_Thuyet_Minh_Sub",
      video_url: vUrl,
      script_text: txt,
      lang: narLangSelect.value || "vi",
      voice_id: narVoiceSelect.value || "vi-VN-HoaiMyNeural",
      dialogue_mode: hasDialogueTags,
      rate_pct: parseInt(document.getElementById("narRateRange").value, 10),
      pitch_hz: 0,
      fit_mode: document.getElementById("narFitModeSelect").value,
      start_offset_sec: 0.25,
      burn_subtitles: document.getElementById("narBurnSubCheck").checked,
      sub_theme: narSubThemeSelect.value || "tiktok_yellow",
      sub_position: document.getElementById("narSubPosSelect").value,
      sub_font_size: parseInt(document.getElementById("narSubSizeRange").value, 10),
      sub_margin_v_pct: parseInt(document.getElementById("narSubMarginRange").value, 10),
      orig_audio_mode: document.getElementById("narAudioModeSelect").value,
      orig_duck_vol: 0.16,
      voice_vol: 1.15,
      aspect_mode: document.getElementById("narAspectSelect").value,
      color_preset: document.getElementById("narColorSelect").value,
    };

    const fd = new FormData();
    fd.append("request_json", JSON.stringify(payload));
    if (upFile) fd.append("video_file", upFile);
    fd.append("vault_video_path", vPath);

    try {
      const r = await fetch("/api/narrator/run", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Lỗi khởi tạo đọc lồng tiếng vào video."));

      const resCard = document.getElementById("narResultCard");
      resCard.classList.remove("hidden");
      document.getElementById("narCompletedArea").classList.add("hidden");
      document.getElementById("narJobTitle").textContent = d.title;
      document.getElementById("narJobMsg").textContent = d.message;
      document.getElementById("narJobPct").textContent = `${d.progress}%`;
      document.getElementById("narJobFill").style.width = `${d.progress}%`;
      resCard.scrollIntoView({ behavior: "smooth", block: "center" });

      if (state.narPollTimer) clearInterval(state.narPollTimer);
      state.narPollTimer = setInterval(async () => {
        const pr = await fetch(`/api/narrator/${d.nar_id}`);
        if (!pr.ok) return;
        const st = await pr.json();
        document.getElementById("narJobTitle").textContent = st.title;
        document.getElementById("narJobMsg").textContent = st.message;
        document.getElementById("narJobPct").textContent = `${st.progress}%`;
        document.getElementById("narJobFill").style.width = `${st.progress}%`;

        if (st.status === "completed") {
          clearInterval(state.narPollTimer);
          btn.disabled = false;
          document.getElementById("narCompletedArea").classList.remove("hidden");
          document.getElementById("narResVideo").src = st.output_url;
          document.getElementById("narDlMp4").href = st.download_url;
          document.getElementById("narDlSrt").href = st.srt_url;
          document.getElementById("narSaveMacBtn").onclick = (ev) => saveToMacDownloads(st.saved_disk_path, ev.target);
          document.getElementById("narRevealBtn").onclick = () => revealPathInFinder(st.saved_disk_path);
          document.getElementById("narSendEditBtn").onclick = async () => {
            await refreshVaultData();
            sendVideoToEditor(st.saved_disk_path, st.output_url, st.title);
          };
          refreshVaultData();
        } else if (st.status === "failed") {
          clearInterval(state.narPollTimer);
          btn.disabled = false;
          document.getElementById("narJobMsg").textContent = `❌ ${st.error || st.message}`;
        }
      }, 750);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
      btn.disabled = false;
    }
  });


  // TAB 3B: PURE TTS VOICE STUDIO
  const ttsLangSelect = document.getElementById("ttsLangSelect");
  const ttsVoiceSelect = document.getElementById("ttsVoiceSelect");
  const ttsTextInput = document.getElementById("ttsTextInput");
  const ttsCharCountLbl = document.getElementById("ttsCharCountLbl");

  function updateTtsCharCount() {
    ttsCharCountLbl.textContent = `${ttsTextInput.value.length} ký tự`;
  }
  function pushTtsUndo() {
    const v = ttsTextInput.value;
    if (state.ttsUndoStack[state.ttsUndoStack.length - 1] !== v) {
      state.ttsUndoStack.push(v);
      state.ttsRedoStack = [];
    }
    document.getElementById("ttsUndoBtn").disabled = state.ttsUndoStack.length === 0;
    document.getElementById("ttsRedoBtn").disabled = state.ttsRedoStack.length === 0;
  }
  ttsTextInput.addEventListener("focus", pushTtsUndo);
  ttsTextInput.addEventListener("input", updateTtsCharCount);

  document.getElementById("ttsUndoBtn").addEventListener("click", () => {
    if (!state.ttsUndoStack.length) return;
    state.ttsRedoStack.push(ttsTextInput.value);
    ttsTextInput.value = state.ttsUndoStack.pop();
    updateTtsCharCount();
    document.getElementById("ttsUndoBtn").disabled = state.ttsUndoStack.length === 0;
    document.getElementById("ttsRedoBtn").disabled = false;
  });
  document.getElementById("ttsRedoBtn").addEventListener("click", () => {
    if (!state.ttsRedoStack.length) return;
    state.ttsUndoStack.push(ttsTextInput.value);
    ttsTextInput.value = state.ttsRedoStack.pop();
    updateTtsCharCount();
    document.getElementById("ttsRedoBtn").disabled = state.ttsRedoStack.length === 0;
    document.getElementById("ttsUndoBtn").disabled = false;
  });

  document.getElementById("ttsSampleStoryBtn").addEventListener("click", () => {
    pushTtsUndo();
    ttsTextInput.value =
      "Chào mừng các bạn đến với NovaCut AI Studio! Giờ đây bạn có thể chuyển bất kỳ kịch bản review phim, truyện dài hay bài thuyết trình hàng chục trang thành giọng đọc trí tuệ nhân tạo ấm áp, tự nhiên chỉ trong vài giây, kèm phụ đề SRT chuẩn từng câu.";
    updateTtsCharCount();
  });

  document.getElementById("ttsSampleDialogBtn").addEventListener("click", () => {
    pushTtsUndo();
    ttsTextInput.value =
      "[Nữ]: Xin chào Minh! Cậu đã thử tính năng thu âm giọng đọc đối thoại tự động mới trong NovaCut chưa?\n[Nam]: Mình vừa thử xong! Chỉ cần gắn nhãn Nam và Nữ đầu dòng là hai giọng đọc phối hợp cực kỳ ăn ý và tự nhiên.";
    updateTtsCharCount();
  });

  document.getElementById("ttsTxtFileInput").addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    pushTtsUndo();
    const raw = await f.text();
    // If .srt, strip sequence numbers and timestamps cleanly
    const cleaned = f.name.toLowerCase().endsWith(".srt")
      ? raw
          .split(/\r?\n/)
          .filter((ln) => ln.trim() && !/^\d+$/.test(ln.trim()) && !ln.includes("-->"))
          .join("\n")
      : raw;
    ttsTextInput.value = cleaned.trim();
    if (!document.getElementById("ttsTitleInput").value.trim()) {
      document.getElementById("ttsTitleInput").value = f.name.replace(/\.[^.]+$/, "");
    }
    updateTtsCharCount();
  });

  ttsLangSelect.addEventListener("change", () => populateVoicesInto(ttsVoiceSelect, ttsLangSelect.value));
  document.getElementById("ttsRateRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("ttsRateLbl").textContent = `${v >= 0 ? "+" : ""}${v}%`;
  });
  document.getElementById("ttsPitchRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("ttsPitchLbl").textContent = `${v >= 0 ? "+" : ""}${v}Hz`;
  });
  document.getElementById("ttsPauseRange").addEventListener("input", (e) => {
    document.getElementById("ttsPauseLbl").textContent = `${e.target.value}ms`;
  });

  function closeDeletedTts(id) {
    const result = document.getElementById("ttsResultCard");
    if (state.ttsPoll || (id && result.dataset.ttsId !== id)) return;
    releaseMediaInCard(result);
    result.classList.add("hidden");
  }

  function showTtsCompleted(j) {
    document.getElementById("ttsResultCard").dataset.ttsId = j.tts_id;
    document.getElementById("ttsResultCard").classList.remove("hidden");
    document.getElementById("ttsCompletedArea").classList.toggle("hidden", j.status !== "completed");
    document.getElementById("ttsJobTitle").textContent = j.title;
    document.getElementById("ttsJobMsg").textContent = j.error || j.message;
    document.getElementById("ttsJobPct").textContent = `${j.progress}%`;
    document.getElementById("ttsJobFill").style.width = `${j.progress}%`;

    if (j.status === "completed") {
      document.getElementById("ttsAudioPlayer").src = j.mp3_url;
      document.getElementById("ttsDlMp3").href = `/api/tts/${j.tts_id}/file/tts_output.mp3?download=true`;
      document.getElementById("ttsDlWav").href = `/api/tts/${j.tts_id}/file/tts_output.wav?download=true`;
      document.getElementById("ttsDlSrt").href = `/api/tts/${j.tts_id}/file/tts_subtitles.srt?download=true`;
      document.getElementById("ttsSaveMacBtn").onclick = (ev) => saveToMacDownloads(j.saved_mp3_path, ev.target);
      document.getElementById("ttsRevealBtn").onclick = () => revealPathInFinder(j.saved_mp3_path);
      document.getElementById("ttsSendToEditorBtn").onclick = async () => {
        await refreshVaultData();
        switchWorkspace("editor", true);
        setTimeout(() => {
          document.getElementById("edAudioPanel").open = true;
          document.getElementById("edAudioModeSelect").value = "replace_music";
          updateEditorAudioModeUI();
          if (j.saved_mp3_path) ensureOptionInSelect(edVaultAudioSelect, j.saved_mp3_path, `[TTS] ${j.title}`);
        }, 120);
      };
    }
  }

  document.getElementById("startTtsBtn").addEventListener("click", async (e) => {
    const txt = ttsTextInput.value.trim();
    if (!txt) return showAppToast("Hãy nhập văn bản cần đọc!", true);
    const btn = e.target;
    btn.disabled = true;

    const fd = new FormData();
    fd.append(
      "request_json",
      JSON.stringify({
        title: document.getElementById("ttsTitleInput").value.trim() || txt.slice(0, 38),
        text: txt,
        lang: ttsLangSelect.value,
        voice_id: ttsVoiceSelect.value,
        dialogue_mode: document.getElementById("ttsDialogueCheck").checked,
        rate_pct: parseInt(document.getElementById("ttsRateRange").value, 10),
        pitch_hz: parseInt(document.getElementById("ttsPitchRange").value, 10),
        pause_ms: parseInt(document.getElementById("ttsPauseRange").value, 10),
        bgm_style: document.getElementById("ttsBgmStyleSelect").value,
      })
    );
    const bf = document.getElementById("ttsBgmFileInput").files?.[0];
    if (bf) fd.append("bgm_file", bf);

    try {
      const r = await fetch("/api/tts/generate", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));

      document.getElementById("ttsResultCard").classList.remove("hidden");
      document.getElementById("ttsCompletedArea").classList.add("hidden");
      watchTtsJob(d.tts_id);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
      btn.disabled = false;
    }
  });


  function watchTtsJob(id) {
    const button = document.getElementById("startTtsBtn");
    watchJobResult("ttsPoll", `/api/tts/${encodeURIComponent(id)}`, 800, () => { button.disabled = false; }, (job, finished) => {
      showTtsCompleted(job);
      if (finished) {
        loadTtsHistory();
        refreshVaultData();
      }
    });
    button.disabled = true;
  }

  async function loadTtsHistory() {
    const r = await fetch("/api/tts/list");
    if (!r.ok) return;
    const list = await r.json();
    const box = document.getElementById("ttsHistoryList");
    box.innerHTML = list.length ? "" : `<p class="empty-text">Chưa có bản thu TTS nào.</p>`;
    list.forEach((j) => {
      const d = document.createElement("div");
      d.className = "history-item";
      d.style.display = "flex";
      d.style.justifyContent = "space-between";
      d.style.alignItems = "center";
      d.style.gap = "10px";
      d.innerHTML = `
        <div style="flex:1;cursor:pointer;" class="tts-h-main">
          <div class="history-title"></div>
          <div class="history-sub">${j.status === "completed" ? `✅ ${j.duration}s • ${j.sentence_count} câu` : j.status} • ${j.lang.toUpperCase()}</div>
        </div>
        <button type="button" class="btn-del-vid tts-h-del">🗑️ Xoá</button>
      `;
      d.querySelector(".history-title").textContent = j.title;
      d.querySelector(".tts-h-main").addEventListener("click", () => {
        if (j.status === "running" || j.status === "queued") watchTtsJob(j.tts_id);
        else {
          stopJobPoll("ttsPoll");
          showTtsCompleted(j);
        }
      });
      d.querySelector(".tts-h-del").addEventListener("click", async (ev) => {
        ev.stopPropagation();
        await removeHistoryItem(`/api/tts/${encodeURIComponent(j.tts_id)}`, ev.currentTarget, loadTtsHistory,
          () => closeDeletedTts(j.tts_id));
      });
      box.appendChild(d);
    });
  }
  document.getElementById("refreshTtsBtn").addEventListener("click", loadTtsHistory);
  document.getElementById("clearTtsBtn").addEventListener("click", async () => {
    const ok = await openCustomConfirmModal("Xóa lịch sử TTS?", "Xóa các mục thu âm đã kết thúc. Giữ lại tệp đã xuất và các mục đang xử lý.", "Xóa lịch sử");
    if (ok) await clearHistory("/api/tts/clear", loadTtsHistory, closeDeletedTts);
  });

  // ===========================================================================
  // ROOM 4: INTERACTIVE VIDEO EDITOR (MULTI-LOGO DRAG/RESIZE/DELETE, BLUR, FLIP, MUSIC & UNLIMITED UNDO!)
  // ===========================================================================
  const edPreviewVideo = document.getElementById("edPreviewVideo");
  const edOverlayCanvas = document.getElementById("edOverlayCanvas");
  const edVideoFileInput = document.getElementById("edVideoFileInput");
  const edLayersList = document.getElementById("edLayersList");
  const edUndoBtn = document.getElementById("edUndoBtn");
  const edRedoBtn = document.getElementById("edRedoBtn");
  const edPrevRenderBtn = document.getElementById("edPrevRenderBtn");

  function snapshotEditorState() {
    return JSON.parse(
      JSON.stringify({
        eraseRegions: state.eraseRegions,
        logoLayers: state.logoLayers.map(({ imgObj, ...rest }) => rest),
        selectedItem: state.selectedItem,
        edMirror: state.edMirror,
        edVertFlip: state.edVertFlip,
        edRotate: state.edRotate,
        edFreeAngle: state.edFreeAngle || 0,
        speed: document.getElementById("edSpeedRange").value,
        trimStart: document.getElementById("edTrimStart").value,
        trimEnd: document.getElementById("edTrimEnd").value,
        cropTop: document.getElementById("edCropTop").value,
        cropBot: document.getElementById("edCropBot").value,
        aspect: document.getElementById("edAspectSelect").value,
        fitMode: document.getElementById("edFitModeSelect").value,
        outRes: document.getElementById("edOutResSelect").value,
        customW: document.getElementById("edCustomWidthInput").value,
        customH: document.getElementById("edCustomHeightInput").value,
        vidScale: document.getElementById("edVidScaleRange").value,
        vidPos: document.getElementById("edVidPosSelect").value,
        frameStyle: document.getElementById("edFrameStyleSelect").value,
        borderStyle: document.getElementById("edBorderStyleSelect").value,
        cornerRad: document.getElementById("edCornerRange").value,
        shadowStr: document.getElementById("edShadowRange").value,
        viralFrame: document.getElementById("edViralFrameSelect").value,
        frameTopTxt: document.getElementById("edFrameTopTextInput").value,
        frameBotTxt: document.getElementById("edFrameBotTextInput").value,
        frameBadgeTxt: document.getElementById("edFrameBadgeInput").value,
        frameBarCol: document.getElementById("edFrameBarColorInput").value,
        frameAccCol: document.getElementById("edFrameAccentColorInput").value,
        frameUseTxtCol: document.getElementById("edUseCustomTextColorCheck").checked,
        frameTxtCol: document.getElementById("edFrameTextColorInput").value,
        frameBdrCol: document.getElementById("edFrameBorderColorInput").value,
        frameFont: document.getElementById("edFrameFontSelect").value,
        frameBgStyle: document.getElementById("edFrameBgStyleSelect").value,
        frameBarSize: document.getElementById("edFrameBarSizeRange").value,
        frameFontScale: document.getElementById("edFrameFontScaleRange").value,
        frameStroke: document.getElementById("edFrameStrokeRange").value,
        frameBorderPx: document.getElementById("edFrameBorderPxRange").value,
        scrollTicker: document.getElementById("edScrollingTickerInput").value,
        color: document.getElementById("edColorSelect").value,
        bright: document.getElementById("edBrightRange").value,
        contrast: document.getElementById("edContrastRange").value,
        sat: document.getElementById("edSatRange").value,
        warmth: document.getElementById("edWarmthRange").value,
        sharp: document.getElementById("edSharpRange").value,
        vignette: document.getElementById("edVignetteCheck").checked,
        fade: document.getElementById("edFadeCheck").checked,
        loudnorm: document.getElementById("edLoudnormCheck").checked,
        stripVoc: document.getElementById("edStripVocalsCheck").checked,
        antiCopy: document.getElementById("edAntiCopyrightCheck").checked,
        preserveSub: document.getElementById("edPreserveSubCheck").checked,
        viralBar: document.getElementById("edViralBarCheck").checked,
        customSrt: document.getElementById("edCustomSrtInput").value,
        subTheme: document.getElementById("edSubThemeSelect").value,
        subAnim: document.getElementById("edSubAnimSelect").value,
        subHiCol: document.getElementById("edSubHighlightColorInput").value,
        subUpper: document.getElementById("edSubUppercaseCheck").checked,
        subPos: document.getElementById("edSubPosRange").value,
        subSize: document.getElementById("edSubSizeRange").value,
        audioMode: document.getElementById("edAudioModeSelect").value,
        brandText: document.getElementById("edBrandTextInput").value,
        topHook: document.getElementById("edTopHookInput").value,
        botBanner: document.getElementById("edBotBannerInput").value,
      })
    );
  }

  const _logoImgCache = new Map();
  function ensureLogoImageLoaded(previewUrl, onLoadCb) {
    if (_logoImgCache.has(previewUrl)) return _logoImgCache.get(previewUrl);
    const im = new Image();
    im.onload = () => onLoadCb && onLoadCb();
    im.src = previewUrl;
    _logoImgCache.set(previewUrl, im);
    return im;
  }

  function restoreEditorSnapshot(snap) {
    state.eraseRegions = snap.eraseRegions || [];
    state.logoLayers = (snap.logoLayers || []).map((l) => ({
      ...l,
      imgObj: ensureLogoImageLoaded(l.preview_url, drawEditorCanvas),
    }));
    state.selectedItem = snap.selectedItem || null;
    state.edMirror = !!snap.edMirror;
    state.edVertFlip = !!snap.edVertFlip;
    state.edRotate = snap.edRotate || 0;
    state.edFreeAngle = snap.edFreeAngle || 0;
    document.getElementById("edFreeAngleRange").value = state.edFreeAngle;
    document.getElementById("edFreeAngleLbl").textContent = `${Number(state.edFreeAngle).toFixed(1)}°`;

    document.getElementById("edSpeedRange").value = snap.speed || "100";
    document.getElementById("edSpeedLabel").textContent = `${(parseInt(snap.speed || "100", 10) / 100).toFixed(2)}x`;
    document.getElementById("edTrimStart").value = snap.trimStart || "";
    document.getElementById("edTrimEnd").value = snap.trimEnd || "";
    document.getElementById("edCropTop").value = snap.cropTop || "0";
    document.getElementById("edCropBot").value = snap.cropBot || "0";
    document.getElementById("edAspectSelect").value = snap.aspect || "original";
    document.getElementById("edFitModeSelect").value = snap.fitMode || "contain_frame";
    document.getElementById("edOutResSelect").value = snap.outRes || "auto";
    document.getElementById("edCustomWidthInput").value = snap.customW || "1920";
    document.getElementById("edCustomHeightInput").value = snap.customH || "1080";
    document.getElementById("edVidScaleRange").value = snap.vidScale || "100";
    document.getElementById("edVidScaleLbl").textContent = `${snap.vidScale || "100"}%`;
    document.getElementById("edVidPosSelect").value = snap.vidPos || "center";
    document.getElementById("edFrameStyleSelect").value = snap.frameStyle || "ambient_blur";
    document.getElementById("edBorderStyleSelect").value = snap.borderStyle || "gold";
    document.getElementById("edCornerRange").value = snap.cornerRad || "0";
    document.getElementById("edCornerLbl").textContent = `${snap.cornerRad || "0"}px`;
    document.getElementById("edShadowRange").value = snap.shadowStr ?? "75";
    document.getElementById("edShadowLbl").textContent = `${snap.shadowStr ?? "75"}%`;
    document.getElementById("edViralFrameSelect").value = snap.viralFrame || "none";
    document.getElementById("edFrameTopTextInput").value = snap.frameTopTxt || "";
    document.getElementById("edFrameBotTextInput").value = snap.frameBotTxt || "";
    document.getElementById("edFrameBadgeInput").value = snap.frameBadgeTxt || "";
    document.getElementById("edFrameBarColorInput").value = snap.frameBarCol || "#C93333";
    document.getElementById("edFrameAccentColorInput").value = snap.frameAccCol || "#F5D033";
    document.getElementById("edUseCustomTextColorCheck").checked = Boolean(snap.frameUseTxtCol);
    document.getElementById("edFrameTextColorInput").value = snap.frameTxtCol || "#FFFFFF";
    document.getElementById("edFrameBorderColorInput").value = snap.frameBdrCol || "#F5D033";
    document.getElementById("edFrameFontSelect").value = snap.frameFont || "modern_bold";
    document.getElementById("edFrameBgStyleSelect").value = snap.frameBgStyle || "preset_default";
    document.getElementById("edFrameBarSizeRange").value = snap.frameBarSize || "0";
    document.getElementById("edFrameBarSizeLbl").textContent = formatBarSizeLbl(snap.frameBarSize || "0");
    document.getElementById("edFrameFontScaleRange").value = snap.frameFontScale || "100";
    document.getElementById("edFrameFontScaleLbl").textContent = `${snap.frameFontScale || "100"}%`;
    document.getElementById("edFrameStrokeRange").value = snap.frameStroke ?? "-1";
    document.getElementById("edFrameStrokeLbl").textContent = formatStrokeOrBorderLbl(snap.frameStroke ?? "-1");
    document.getElementById("edFrameBorderPxRange").value = snap.frameBorderPx ?? "-1";
    document.getElementById("edFrameBorderPxLbl").textContent = formatStrokeOrBorderLbl(snap.frameBorderPx ?? "-1");
    document.getElementById("edScrollingTickerInput").value = snap.scrollTicker || "";
    document.getElementById("edColorSelect").value = snap.color || "none";
    document.getElementById("edBrightRange").value = snap.bright ?? "0";
    document.getElementById("edBrightLbl").textContent = `${parseInt(snap.bright ?? "0", 10) >= 0 ? "+" : ""}${snap.bright ?? "0"}%`;
    document.getElementById("edContrastRange").value = snap.contrast ?? "100";
    document.getElementById("edContrastLbl").textContent = `${snap.contrast ?? "100"}%`;
    document.getElementById("edSatRange").value = snap.sat ?? "100";
    document.getElementById("edSatLbl").textContent = `${snap.sat ?? "100"}%`;
    document.getElementById("edWarmthRange").value = snap.warmth ?? "0";
    document.getElementById("edWarmthLbl").textContent = `${snap.warmth ?? "0"}`;
    document.getElementById("edSharpRange").value = snap.sharp ?? "0";
    document.getElementById("edSharpLbl").textContent = `${snap.sharp ?? "0"}%`;
    document.getElementById("edVignetteCheck").checked = !!snap.vignette;
    document.getElementById("edFadeCheck").checked = !!snap.fade;
    document.getElementById("edLoudnormCheck").checked = !!snap.loudnorm;
    document.getElementById("edStripVocalsCheck").checked = !!snap.stripVoc;
    document.getElementById("edAntiCopyrightCheck").checked = !!snap.antiCopy;
    document.getElementById("edPreserveSubCheck").checked = snap.preserveSub !== false;
    document.getElementById("edViralBarCheck").checked = !!snap.viralBar;
    document.getElementById("edCustomSrtInput").value = snap.customSrt || "";
    if (snap.subTheme) document.getElementById("edSubThemeSelect").value = snap.subTheme;
    document.getElementById("edSubAnimSelect").value = snap.subAnim || "auto_theme";
    document.getElementById("edSubHighlightColorInput").value = snap.subHiCol || "#FF3DC8";
    document.getElementById("edSubUppercaseCheck").checked = !!snap.subUpper;
    document.getElementById("edSubPosRange").value = snap.subPos || "14";
    document.getElementById("edSubPosLbl").textContent = `${snap.subPos || "14"}%`;
    document.getElementById("edSubSizeRange").value = snap.subSize || "24";
    document.getElementById("edSubSizeLbl").textContent = `${snap.subSize || "24"}`;
    document.getElementById("edAudioModeSelect").value = snap.audioMode || "keep_orig";
    document.getElementById("edBrandTextInput").value = snap.brandText || "";
    document.getElementById("edTopHookInput").value = snap.topHook || "";
    document.getElementById("edBotBannerInput").value = snap.botBanner || "";

    updateFlipPreviewUI();
    updateLiveVideoFilterPreview();
    updateEditorAudioModeUI();
    syncSelectedInspectorUI();
    renderLayersList();
    drawEditorCanvas();
    updateEditorUndoButtons();
  }

  function pushEditorUndo() {
    state.edUndoStack.push(snapshotEditorState());
    if (state.edUndoStack.length > 150) state.edUndoStack.shift();
    state.edRedoStack = [];
    updateEditorUndoButtons();
  }

  function updateEditorUndoButtons() {
    edUndoBtn.disabled = state.edUndoStack.length === 0;
    edUndoBtn.textContent = `↶ Hoàn tác (${state.edUndoStack.length})`;
    edRedoBtn.disabled = state.edRedoStack.length === 0;
    edRedoBtn.textContent = `↷ Làm lại (${state.edRedoStack.length})`;
    edPrevRenderBtn.disabled = state.edRenderHistory.length <= 1;
    edPrevRenderBtn.textContent = `Bản trước (${Math.max(0, state.edRenderHistory.length - 1)})`;
  }

  function triggerEditorUndo() {
    if (!state.edUndoStack.length) return;
    state.edRedoStack.push(snapshotEditorState());
    restoreEditorSnapshot(state.edUndoStack.pop());
  }

  function triggerEditorRedo() {
    if (!state.edRedoStack.length) return;
    state.edUndoStack.push(snapshotEditorState());
    restoreEditorSnapshot(state.edRedoStack.pop());
  }

  edUndoBtn.addEventListener("click", triggerEditorUndo);
  edRedoBtn.addEventListener("click", triggerEditorRedo);

  // Global Cmd+Z / Ctrl+Z shortcut when inside Editor!
  window.addEventListener("keydown", (e) => {
    if (state.currentWs !== "editor") return;
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea") return;

    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) triggerEditorRedo();
      else triggerEditorUndo();
    } else if ((e.key === "Delete" || e.key === "Backspace") && state.selectedItem) {
      e.preventDefault();
      deleteSelectedEditorItem();
    }
  });

  function rollbackToPreviousRender() {
    if (state.edRenderHistory.length <= 1) return;
    state.edRenderHistory.pop(); // Pop latest version
    const prevVer = state.edRenderHistory[state.edRenderHistory.length - 1];
    if (prevVer.videoPath) {
      ensureOptionInSelect(edVaultVideoSelect, prevVer.videoPath, prevVer.label, prevVer.streamUrl);
    }
    edPreviewVideo.src = prevVer.streamUrl;
    document.getElementById("edLoadedFileInfo").textContent = `⏪ Đã quay về: ${prevVer.label}`;
    if (prevVer.downloadUrl) {
      const rv = document.getElementById("edResultVideo");
      rv.src = prevVer.streamUrl;
      document.getElementById("edDownloadBtn").href = prevVer.downloadUrl;
    } else {
      document.getElementById("edResultBox").classList.add("hidden");
    }
    updateEditorUndoButtons();
  }

  edPrevRenderBtn.addEventListener("click", rollbackToPreviousRender);
  document.getElementById("edRollbackBtn").addEventListener("click", rollbackToPreviousRender);

  document.getElementById("edResetAllBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.eraseRegions = [];
    state.logoLayers = [];
    state.selectedItem = null;
    state.edMirror = false;
    state.edVertFlip = false;
    state.edRotate = 0;
    state.edFreeAngle = 0;
    document.getElementById("edFreeAngleRange").value = "0";
    document.getElementById("edFreeAngleLbl").textContent = "0.0°";
    document.getElementById("edSpeedRange").value = "100";
    document.getElementById("edSpeedLabel").textContent = "1.00x";
    document.getElementById("edTrimStart").value = "";
    document.getElementById("edTrimEnd").value = "";
    document.getElementById("edCropTop").value = "0";
    document.getElementById("edCropBot").value = "0";
    document.getElementById("edAspectSelect").value = "original";
    document.getElementById("edFitModeSelect").value = "contain_frame";
    document.getElementById("edOutResSelect").value = "auto";
    document.getElementById("edVidScaleRange").value = "100";
    document.getElementById("edVidScaleLbl").textContent = "100%";
    document.getElementById("edVidPosSelect").value = "center";
    document.getElementById("edFrameStyleSelect").value = "ambient_blur";
    document.getElementById("edBorderStyleSelect").value = "gold";
    document.getElementById("edCornerRange").value = "0";
    document.getElementById("edCornerLbl").textContent = "0px";
    document.getElementById("edShadowRange").value = "75";
    document.getElementById("edShadowLbl").textContent = "75%";
    document.getElementById("edViralFrameSelect").value = "none";
    document.getElementById("edFrameTopTextInput").value = "";
    document.getElementById("edFrameBotTextInput").value = "";
    document.getElementById("edFrameBadgeInput").value = "";
    document.getElementById("edFrameBarColorInput").value = "#C93333";
    document.getElementById("edFrameAccentColorInput").value = "#F5D033";
    document.getElementById("edScrollingTickerInput").value = "";
    document.getElementById("edColorSelect").value = "none";
    document.getElementById("edBrightRange").value = "0";
    document.getElementById("edBrightLbl").textContent = "0%";
    document.getElementById("edContrastRange").value = "100";
    document.getElementById("edContrastLbl").textContent = "100%";
    document.getElementById("edSatRange").value = "100";
    document.getElementById("edSatLbl").textContent = "100%";
    document.getElementById("edWarmthRange").value = "0";
    document.getElementById("edWarmthLbl").textContent = "0";
    document.getElementById("edSharpRange").value = "0";
    document.getElementById("edSharpLbl").textContent = "0%";
    document.getElementById("edVignetteCheck").checked = false;
    document.getElementById("edFadeCheck").checked = false;
    document.getElementById("edLoudnormCheck").checked = false;
    document.getElementById("edStripVocalsCheck").checked = false;
    document.getElementById("edAntiCopyrightCheck").checked = false;
    document.getElementById("edPreserveSubCheck").checked = true;
    document.getElementById("edViralBarCheck").checked = false;
    document.getElementById("edCustomSrtInput").value = "";
    document.getElementById("edSubAnimSelect").value = "auto_theme";
    document.getElementById("edSubHighlightColorInput").value = "#FF3DC8";
    document.getElementById("edSubUppercaseCheck").checked = false;
    document.getElementById("edAudioModeSelect").value = "keep_orig";
    updateFlipPreviewUI();
    updateLiveVideoFilterPreview();
    updateEditorAudioModeUI();
    syncSelectedInspectorUI();
    renderLayersList();
    drawEditorCanvas();
  });

  async function probeCompanionProtectedSubtitles(absPath) {
    const badge = document.getElementById("edProtectedSrtBadge");
    if (!absPath) {
      badge.classList.add("hidden");
      badge.textContent = "";
      return;
    }
    try {
      const r = await fetch(`/api/editor/companion-srt?video_path=${encodeURIComponent(absPath)}`);
      if (!r.ok) return;
      const d = await r.json();
      if (d.found && d.srt_text) {
        document.getElementById("edCustomSrtInput").value = d.srt_text;
        document.getElementById("edSubtitlePanel").open = true;
        badge.classList.remove("hidden");
        badge.textContent = d.has_clean_source
          ? "🔒 Đã tự động nạp & khoá Phụ đề gốc (.SRT) + Luồng Video sạch: Bạn Xoay 90°/180° hoặc Lật Ngang/Dọc thoải mái — hình xoay/lật nhưng chữ Phụ đề luôn đứng thẳng 100%, không bao giờ bị ngược!"
          : "🔒 Đã nạp tệp Phụ đề (.SRT) đi kèm: Chữ Phụ đề sẽ được xuất đứng thẳng sau khi Xoay / Lật video!";
      } else {
        badge.classList.add("hidden");
        badge.textContent = "";
      }
    } catch (_) {}
  }

  // Load & Save standalone .SRT file directly inside Room 5 Editor
  const edSrtFileInput = document.getElementById("edSrtFileInput");
  document.getElementById("edLoadSrtFileBtn").addEventListener("click", () => edSrtFileInput.click());
  edSrtFileInput.addEventListener("change", async () => {
    const f = edSrtFileInput.files?.[0];
    if (!f) return;
    pushEditorUndo();
    document.getElementById("edCustomSrtInput").value = (await f.text()).trim();
    showAppToast(`✓ Đã nạp phụ đề ${f.name} — Xoay / Lật video chữ phụ đề vẫn luôn đứng thẳng!`);
    edSrtFileInput.value = "";
  });
  document.getElementById("edSaveSrtFileBtn").addEventListener("click", () => {
    const txt = document.getElementById("edCustomSrtInput").value.trim();
    if (!txt) {
      showAppToast("Chưa có nội dung phụ đề trong ô để lưu file .SRT!", true);
      return;
    }
    const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    const stem = (edVaultVideoSelect.selectedOptions[0]?.textContent || "PhuDe_NovaCut").replace(/[^\w\u00C0-\u1EF9\- ]+/g, "_").trim().slice(0, 48) || "PhuDe_NovaCut";
    a.download = `${stem}.srt`;
    a.click();
    showAppToast(`💾 Đã tải lưu tệp phụ đề rời ${stem}.srt!`);
  });

  function loadEditorPreviewFromStream(url, absPath = "", label = "") {
    edPreviewVideo.src = url;
    if (absPath) {
      state.edRenderHistory = [{ label: label || "Bản gốc ban đầu", videoPath: absPath, streamUrl: url, downloadUrl: "" }];
      document.getElementById("edLoadedFileInfo").textContent = `🎬 Đang mở: ${label || absPath.split(/[\\/]/).pop()}`;
      probeCompanionProtectedSubtitles(absPath);
    } else {
      state.edRenderHistory = [];
      document.getElementById("edLoadedFileInfo").textContent = label ? `🎬 Đang mở: ${label}` : "";
      probeCompanionProtectedSubtitles("");
    }
    updateEditorUndoButtons();
    setTimeout(syncCanvasSize, 120);
  }

  const editorBgmFile = document.getElementById("edBgmFileInput");
  const editorBgmUrl = document.getElementById("edBgmUrlInput");
  edVaultAudioSelect.addEventListener("change", () => {
    if (!edVaultAudioSelect.value) return;
    editorBgmFile.value = "";
    editorBgmUrl.value = "";
  });
  editorBgmFile.addEventListener("change", () => {
    if (!editorBgmFile.files.length) return;
    edVaultAudioSelect.value = "";
    editorBgmUrl.value = "";
  });
  editorBgmUrl.addEventListener("input", () => {
    if (!editorBgmUrl.value.trim()) return;
    editorBgmFile.value = "";
    edVaultAudioSelect.value = "";
  });

  edVideoFileInput.addEventListener("change", () => {
    if (edVideoFileInput.files[0]) {
      edVaultVideoSelect.value = "";
      const f = edVideoFileInput.files[0];
      loadEditorPreviewFromStream(URL.createObjectURL(f), "", f.name);
    }
  });

  edVaultVideoSelect.addEventListener("change", () => {
    const opt = edVaultVideoSelect.selectedOptions[0];
    if (opt && opt.value) {
      edVideoFileInput.value = "";
      const stUrl = opt.dataset.stream || `/api/storage/stream-abs?path=${encodeURIComponent(opt.value)}`;
      loadEditorPreviewFromStream(stUrl, opt.value, opt.textContent);
    }
  });

  // Native file picker in Editor!
  document.getElementById("edPickBigFileBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true;
    try {
      const d = await pickLocalVideo();
      if (d.picked) {
        edVideoFileInput.value = "";
        ensureOptionInSelect(edVaultVideoSelect, d.abs_path, `[Trên máy] ${d.name} (${d.size_mb} MB)`, d.stream_url);
        loadEditorPreviewFromStream(d.stream_url, d.abs_path, `${d.name} (${d.size_mb} MB)`);
      }
    } finally {
      btn.disabled = false;
    }
  });

  // Flip, Rotate & Shrunk YouTube Frame Live Stage Preview!
  let _customBgBlobUrl = "";
  function updateFlipPreviewUI() {
    document.getElementById("edMirrorBtn").classList.toggle("active", state.edMirror);
    document.getElementById("edVertFlipBtn").classList.toggle("active", state.edVertFlip);
    document.getElementById("edRotateBtn").textContent = `🔄 Xoay Góc Vuông (${state.edRotate}°)`;
    document.getElementById("edRotateBtn").classList.toggle("active", state.edRotate !== 0);
    document.getElementById("edQuickMirrorBtn").classList.toggle("active", state.edMirror);
    document.getElementById("edQuickVFlipBtn").classList.toggle("active", state.edVertFlip);
    document.getElementById("edQuickRotLeftBtn").classList.toggle("active", state.edRotate === 270);
    document.getElementById("edQuickRotRightBtn").classList.toggle("active", state.edRotate === 90);
    document.getElementById("edQuickRot180Btn").classList.toggle("active", state.edRotate === 180);

    const aspect = document.getElementById("edAspectSelect").value;
    const fStyle = document.getElementById("edFrameStyleSelect").value;
    document.getElementById("edCustomWhBox").classList.toggle("hidden", aspect !== "custom");
    document.getElementById("edCustomBgUploadBox").classList.toggle("hidden", fStyle !== "custom_bg");

    const vScale = parseInt(document.getElementById("edVidScaleRange").value || "100", 10) / 100.0;
    const posMode = document.getElementById("edVidPosSelect").value;
    const bStyle = document.getElementById("edBorderStyleSelect").value;
    const cornerPx = parseInt(document.getElementById("edCornerRange").value || "0", 10);
    const shPct = parseInt(document.getElementById("edShadowRange").value || "75", 10);
    const topTxt = document.getElementById("edFrameTopTextInput").value.trim();
    const botTxt = document.getElementById("edFrameBotTextInput").value.trim();

    const sx = (state.edMirror ? -1 : 1) * vScale;
    const sy = (state.edVertFlip ? -1 : 1) * vScale;
    let tx = 0;
    let ty = 0;
    const slack = (1 - vScale) * 42;
    if (posMode === "top_bias") ty = -slack;
    else if (posMode === "bottom_bias") ty = slack;
    else if (posMode === "left_focus") tx = -slack;
    else if (posMode === "right_focus") tx = slack;

    const totalRot = (state.edRotate || 0) + (state.edFreeAngle || 0);
    edPreviewVideo.style.transform = `translate(${tx.toFixed(1)}%, ${ty.toFixed(1)}%) scale(${sx.toFixed(3)}, ${sy.toFixed(3)}) rotate(${totalRot.toFixed(1)}deg)`;
    edPreviewVideo.style.borderRadius = cornerPx > 0 ? `${Math.round(cornerPx * 0.55)}px` : "0px";

    const hasMargin = vScale < 0.99 || aspect !== "original" || topTxt || botTxt;
    const bColors = {
      gold: "2.5px solid rgba(250, 204, 92, 0.95)",
      white_glass: "2px solid rgba(255, 255, 255, 0.85)",
      neon_cyan: "2.5px solid rgba(34, 211, 238, 0.95)",
      rose_pink: "2.5px solid rgba(251, 113, 133, 0.95)",
      silver: "2px solid rgba(203, 213, 225, 0.9)",
      none: "none",
    };
    edPreviewVideo.style.border = hasMargin ? bColors[bStyle] || "none" : "none";
    edPreviewVideo.style.boxShadow =
      hasMargin && shPct > 0 ? `0 12px ${Math.round(shPct * 0.42)}px rgba(0,0,0,${(shPct / 115).toFixed(2)})` : "none";

    const wrap = document.getElementById("edStageWrap");
    const stageBgs = {
      ambient_blur: "radial-gradient(circle at center, #334155 0%, #0f172a 85%)",
      yt_cinema_gold: "radial-gradient(circle at center, #523e1c 0%, #221c16 55%, #0e111a 100%)",
      yt_modern_glass: "linear-gradient(135deg, #475569 0%, #1e293b 100%)",
      yt_news_studio: "radial-gradient(circle at center, #1c4e8a 0%, #102444 60%, #0a1224 100%)",
      yt_cyber_neon: "linear-gradient(135deg, #0e4a66 0%, #1c0e34 50%, #4a1248 100%)",
      yt_warm_lounge: "radial-gradient(circle at center, #603e28 0%, #301f18 65%, #18100e 100%)",
      split_3panel: "linear-gradient(90deg, #1e293b 0%, #334155 50%, #1e293b 100%)",
      solid_dark: "#0e1014",
    };
    if (fStyle === "custom_bg" && _customBgBlobUrl) {
      wrap.style.background = `url("${_customBgBlobUrl}") center/cover no-repeat`;
    } else {
      wrap.style.background = hasMargin ? stageBgs[fStyle] || "#000" : "#000";
    }

    const arCss = {
      "16:9": "16 / 9",
      fb_watch_16_9: "16 / 9",
      "9:16": "9 / 16",
      tiktok_9_16: "9 / 16",
      fb_reels_9_16: "9 / 16",
      "1:1": "1 / 1",
      fb_square_1_1: "1 / 1",
      "4:5": "4 / 5",
      fb_feed_4_5: "4 / 5",
      "2:3": "2 / 3",
      fb_ad_2_3: "2 / 3",
      "4:3": "4 / 3",
      "3:4": "3 / 4",
      "21:9": "21 / 9",
    };
    wrap.style.aspectRatio = arCss[aspect] || "";
    const fitMode = document.getElementById("edFitModeSelect").value;
    edPreviewVideo.style.objectFit = fitMode === "stretch_exact" ? "fill" : fitMode === "crop_fill" ? "cover" : "contain";

    const topLbl = document.getElementById("edFrameTopPreviewLbl");
    const botLbl = document.getElementById("edFrameBotPreviewLbl");
    const edFontKey = document.getElementById("edFrameFontSelect")?.value || "modern_bold";
    const edCssFont = FRAME_FONT_CSS_MAP[edFontKey] || FRAME_FONT_CSS_MAP.modern_bold;
    const edAccCol = document.getElementById("edFrameAccentColorInput")?.value || "#F5D033";
    const edUseTxt = document.getElementById("edUseCustomTextColorCheck")?.checked;
    const edBaseCol = edUseTxt ? document.getElementById("edFrameTextColorInput")?.value || "#FFFFFF" : "#FFFFFF";
    const edBarCol = document.getElementById("edFrameBarColorInput")?.value || "#0C1220";
    topLbl.style.fontFamily = edCssFont;
    topLbl.style.fontStyle = edFontKey === "italic_drama" ? "italic" : "normal";
    topLbl.style.background = edBarCol;
    topLbl.style.borderColor = edAccCol;
    topLbl.innerHTML = topTxt ? renderTwoColorPreviewHtml(topTxt, edBaseCol, edAccCol) : "";
    topLbl.classList.toggle("hidden", !topTxt);
    botLbl.style.fontFamily = edCssFont;
    botLbl.style.fontStyle = edFontKey === "italic_drama" ? "italic" : "normal";
    botLbl.style.background = edBarCol;
    botLbl.style.borderColor = edAccCol;
    botLbl.innerHTML = botTxt ? renderTwoColorPreviewHtml(botTxt, edBaseCol, edAccCol) : "";
    botLbl.classList.toggle("hidden", !botTxt);

    setTimeout(syncCanvasSize, 40);
  }

  function applyEditorViralPresetMeta(vfPreset) {
    const meta = getPresetSmartMeta(vfPreset);
    if (!meta) return;
    document.getElementById("edViralFrameSelect").value = vfPreset;
    document.getElementById("edAspectSelect").value = meta.edAspect;
    document.getElementById("edOutResSelect").value = "1080p";
    resetFrameDesignControls("ed", {
      font: meta.font,
      bgStyle: "preset_default",
      barColor: meta.barColor,
      accentColor: meta.accentColor,
      borderColor: meta.borderColor,
      textColor: meta.textColor,
      useCustomText: false,
    });
    document.getElementById("edSubThemeSelect").value = meta.subTheme;
    document.getElementById("edSubAnimSelect").value = meta.subAnim;
    document.getElementById("edSubHighlightColorInput").value = meta.subHi;
    if (meta.upper) document.getElementById("edSubUppercaseCheck").checked = true;
    document.getElementById("edAntiCopyrightCheck").checked = true;
    const isDtd = vfPreset.startsWith("dethitiengduc_");
    const tEl = document.getElementById("edFrameTopTextInput");
    const bEl = document.getElementById("edFrameBotTextInput");
    const bgEl = document.getElementById("edFrameBadgeInput");
    if (!tEl.value.trim() || isDtd) {
      if (meta.top) tEl.value = meta.top;
    }
    if (!bEl.value.trim() || isDtd) {
      if (meta.bot) bEl.value = meta.bot;
    }
    if (!bgEl.value.trim() || isDtd) {
      if (meta.badge !== undefined) bgEl.value = meta.badge;
    }
  }

  // 1-Click YouTube Shrunk-Frame, dethitiengduc.net & Multi-Aspect Presets!
  document.querySelectorAll(".ed-fpreset").forEach((btn) => {
    btn.addEventListener("click", () => {
      pushEditorUndo();
      const p = btn.dataset.fpreset;
      const todayStr = new Date().toLocaleDateString("vi-VN");
      if (p === "viral_dtd_tiktok") {
        applyEditorViralPresetMeta("dethitiengduc_tiktok");
      } else if (p === "viral_dtd_cream") {
        applyEditorViralPresetMeta("dethitiengduc_cream");
      } else if (p === "viral_dtd_festive") {
        applyEditorViralPresetMeta("dethitiengduc_festive");
      } else if (p === "viral_dtd_yt") {
        applyEditorViralPresetMeta("dethitiengduc_yt");
      } else if (p === "viral_yt_2color") {
        document.getElementById("edViralFrameSelect").value = "yt_review_2color";
        document.getElementById("edAspectSelect").value = "16:9";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edFrameAccentColorInput").value = "#F5D033";
        document.getElementById("edAntiCopyrightCheck").checked = true;
        if (!document.getElementById("edFrameTopTextInput").value.trim()) {
          document.getElementById("edFrameTopTextInput").value = "Tóm Tắt Phim Hay [Kịch Tính] Không Thể Rời Mắt";
        }
        if (!document.getElementById("edFrameBotTextInput").value.trim()) {
          document.getElementById("edFrameBotTextInput").value = "Review Phim: [Siêu Phẩm Chọn Lọc] (Bản Full)";
        }
      } else if (p === "viral_fb_meme") {
        document.getElementById("edViralFrameSelect").value = "fb_reels_meme";
        document.getElementById("edAspectSelect").value = "fb_reels_9_16";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edFrameBarColorInput").value = "#C93333";
        document.getElementById("edSubThemeSelect").value = "fb_karaoke_pink";
        document.getElementById("edSubAnimSelect").value = "karaoke_word_pop";
        document.getElementById("edSubHighlightColorInput").value = "#FF3DC8";
        document.getElementById("edSubUppercaseCheck").checked = true;
        document.getElementById("edAntiCopyrightCheck").checked = true;
        if (!document.getElementById("edFrameTopTextInput").value.trim()) {
          document.getElementById("edFrameTopTextInput").value = "KHOẢNH KHẮC HÀI HƯỚC KHÔNG NHỊN ĐƯỢC CƯỜI";
        }
        if (!document.getElementById("edFrameBadgeInput").value.trim()) {
          document.getElementById("edFrameBadgeInput").value = "#XU HƯỚNG REELS";
        }
      } else if (p === "viral_tt_60s") {
        document.getElementById("edViralFrameSelect").value = "tiktok_news_60s";
        document.getElementById("edAspectSelect").value = "tiktok_9_16";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edFrameAccentColorInput").value = "#F5D033";
        document.getElementById("edSubThemeSelect").value = "tiktok_karaoke_gold";
        document.getElementById("edSubAnimSelect").value = "karaoke_word_pop";
        document.getElementById("edAntiCopyrightCheck").checked = true;
        if (!document.getElementById("edFrameTopTextInput").value.trim()) {
          document.getElementById("edFrameTopTextInput").value = "THEO: [TIN NÓNG 24H]";
        }
        if (!document.getElementById("edFrameBadgeInput").value.trim()) {
          document.getElementById("edFrameBadgeInput").value = `NGÀY ĐĂNG: ${todayStr}`;
        }
      } else if (p === "viral_tt_hanoi") {
        document.getElementById("edViralFrameSelect").value = "tiktok_hanoinews";
        document.getElementById("edAspectSelect").value = "tiktok_9_16";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edFrameAccentColorInput").value = "#FFE600";
        document.getElementById("edSubThemeSelect").value = "tiktok_karaoke_gold";
        document.getElementById("edSubAnimSelect").value = "karaoke_word_pop";
        document.getElementById("edAntiCopyrightCheck").checked = true;
        if (!document.getElementById("edFrameBadgeInput").value.trim()) {
          document.getElementById("edFrameBadgeInput").value = `TIN TỨC | NEWS | NGÀY ĐĂNG: ${todayStr}`;
        }
      } else if (p === "viral_tt_glow") {
        document.getElementById("edViralFrameSelect").value = "tiktok_trending_glow";
        document.getElementById("edAspectSelect").value = "tiktok_9_16";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edFrameAccentColorInput").value = "#FF7A00";
        document.getElementById("edSubThemeSelect").value = "reels_karaoke_cyan";
        document.getElementById("edSubAnimSelect").value = "karaoke_word_pop";
        document.getElementById("edAntiCopyrightCheck").checked = true;
        if (!document.getElementById("edFrameBadgeInput").value.trim()) {
          document.getElementById("edFrameBadgeInput").value = "TRENDING VIRAL";
        }
      } else if (p === "tt_crop_viral") {
        document.getElementById("edViralFrameSelect").value = "none";
        document.getElementById("edAspectSelect").value = "tiktok_9_16";
        document.getElementById("edFitModeSelect").value = "crop_fill";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "100";
        document.getElementById("edCornerRange").value = "0";
        document.getElementById("edViralBarCheck").checked = true;
        document.getElementById("edAntiCopyrightCheck").checked = true;
      } else if (p === "tt_stretch") {
        document.getElementById("edAspectSelect").value = "tiktok_9_16";
        document.getElementById("edFitModeSelect").value = "stretch_exact";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "100";
        document.getElementById("edCornerRange").value = "0";
      } else if (p === "fb_4_5") {
        document.getElementById("edAspectSelect").value = "fb_feed_4_5";
        document.getElementById("edFitModeSelect").value = "contain_frame";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "90";
        document.getElementById("edVidPosSelect").value = "center";
        document.getElementById("edFrameStyleSelect").value = "ambient_blur";
        document.getElementById("edBorderStyleSelect").value = "white_glass";
        document.getElementById("edCornerRange").value = "20";
        document.getElementById("edViralBarCheck").checked = true;
      } else if (p === "fb_9_16") {
        document.getElementById("edAspectSelect").value = "fb_reels_9_16";
        document.getElementById("edFitModeSelect").value = "contain_frame";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "92";
        document.getElementById("edVidPosSelect").value = "top_bias";
        document.getElementById("edFrameStyleSelect").value = "ambient_blur";
        document.getElementById("edCornerRange").value = "22";
        document.getElementById("edViralBarCheck").checked = true;
      } else if (p === "yt_ambient_80") {
        document.getElementById("edAspectSelect").value = "16:9";
        document.getElementById("edFitModeSelect").value = "contain_frame";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "80";
        document.getElementById("edVidPosSelect").value = "center";
        document.getElementById("edFrameStyleSelect").value = "ambient_blur";
        document.getElementById("edBorderStyleSelect").value = "white_glass";
        document.getElementById("edCornerRange").value = "22";
        document.getElementById("edShadowRange").value = "82";
      } else if (p === "yt_gold_76") {
        document.getElementById("edAspectSelect").value = "16:9";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "76";
        document.getElementById("edVidPosSelect").value = "center";
        document.getElementById("edFrameStyleSelect").value = "yt_cinema_gold";
        document.getElementById("edBorderStyleSelect").value = "gold";
        document.getElementById("edCornerRange").value = "20";
        document.getElementById("edShadowRange").value = "88";
      } else if (p === "yt_news_78") {
        document.getElementById("edAspectSelect").value = "16:9";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "78";
        document.getElementById("edVidPosSelect").value = "center";
        document.getElementById("edFrameStyleSelect").value = "yt_news_studio";
        document.getElementById("edBorderStyleSelect").value = "white_glass";
        document.getElementById("edCornerRange").value = "14";
        document.getElementById("edShadowRange").value = "80";
        if (!document.getElementById("edFrameTopTextInput").value.trim()) {
          document.getElementById("edFrameTopTextInput").value = "TIÊU ĐỀ NỔI BẬT • CHUYÊN MỤC TỔNG HỢP";
        }
        if (!document.getElementById("edFrameBotTextInput").value.trim()) {
          document.getElementById("edFrameBotTextInput").value = "Nhấn Đăng Ký Kênh & Bật Chuông Để Đón Xem Video Mới!";
        }
      } else if (p === "yt_neon_80") {
        document.getElementById("edAspectSelect").value = "16:9";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "80";
        document.getElementById("edVidPosSelect").value = "center";
        document.getElementById("edFrameStyleSelect").value = "yt_cyber_neon";
        document.getElementById("edBorderStyleSelect").value = "neon_cyan";
        document.getElementById("edCornerRange").value = "24";
        document.getElementById("edShadowRange").value = "85";
      } else if (p === "tt_card_88") {
        document.getElementById("edAspectSelect").value = "9:16";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "88";
        document.getElementById("edVidPosSelect").value = "top_bias";
        document.getElementById("edFrameStyleSelect").value = "ambient_blur";
        document.getElementById("edBorderStyleSelect").value = "gold";
        document.getElementById("edCornerRange").value = "26";
        document.getElementById("edShadowRange").value = "80";
      } else if (p === "sq_1_1") {
        document.getElementById("edAspectSelect").value = "1:1";
        document.getElementById("edOutResSelect").value = "1080p";
        document.getElementById("edVidScaleRange").value = "86";
        document.getElementById("edFrameStyleSelect").value = "ambient_blur";
        document.getElementById("edCornerRange").value = "20";
      } else {
        document.getElementById("edViralFrameSelect").value = "none";
        document.getElementById("edAspectSelect").value = "original";
        document.getElementById("edOutResSelect").value = "auto";
        document.getElementById("edVidScaleRange").value = "100";
        document.getElementById("edVidPosSelect").value = "center";
        document.getElementById("edCornerRange").value = "0";
        document.getElementById("edFrameTopTextInput").value = "";
        document.getElementById("edFrameBotTextInput").value = "";
        document.getElementById("edFrameBadgeInput").value = "";
      }
      document.getElementById("edVidScaleLbl").textContent = `${document.getElementById("edVidScaleRange").value}%`;
      document.getElementById("edCornerLbl").textContent = `${document.getElementById("edCornerRange").value}px`;
      document.getElementById("edShadowLbl").textContent = `${document.getElementById("edShadowRange").value}%`;
      updateFlipPreviewUI();
    });
  });

  ["edViralFrameSelect", "edAspectSelect", "edFitModeSelect", "edOutResSelect", "edVidPosSelect", "edFrameStyleSelect", "edBorderStyleSelect"].forEach((sid) => {
    document.getElementById(sid).addEventListener("change", () => {
      pushEditorUndo();
      const vf = document.getElementById("edViralFrameSelect").value;
      if (sid === "edViralFrameSelect" && vf !== "none") {
        applyEditorViralPresetMeta(vf);
      }
      updateFlipPreviewUI();
    });
  });
  bindFrameDesignerSliders("ed", updateFlipPreviewUI);
  document.getElementById("edResetFrameDesignBtn").addEventListener("click", () => {
    pushEditorUndo();
    const vf = document.getElementById("edViralFrameSelect").value || "none";
    const meta = getPresetSmartMeta(vf) || {};
    resetFrameDesignControls("ed", {
      font: meta.font || "modern_bold",
      bgStyle: "preset_default",
      barColor: meta.barColor || "#C93333",
      accentColor: meta.accentColor || "#F5D033",
      borderColor: meta.borderColor || "#F5D033",
      textColor: meta.textColor || "#FFFFFF",
      useCustomText: false,
    });
    updateFlipPreviewUI();
    showAppToast("🔄 Đã đặt lại thiết kế khung về mặc định mẫu!");
  });
  ["edCustomWidthInput", "edCustomHeightInput"].forEach((iid) => {
    document.getElementById(iid).addEventListener("focus", pushEditorUndo);
  });

  document.getElementById("edVidScaleRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edVidScaleRange").addEventListener("input", (e) => {
    document.getElementById("edVidScaleLbl").textContent = `${e.target.value}%`;
    updateFlipPreviewUI();
  });
  document.getElementById("edCornerRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edCornerRange").addEventListener("input", (e) => {
    document.getElementById("edCornerLbl").textContent = `${e.target.value}px`;
    updateFlipPreviewUI();
  });
  document.getElementById("edShadowRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edShadowRange").addEventListener("input", (e) => {
    document.getElementById("edShadowLbl").textContent = `${e.target.value}%`;
    updateFlipPreviewUI();
  });
  ["edFrameTopTextInput", "edFrameBotTextInput"].forEach((tid) => {
    const el = document.getElementById(tid);
    el.addEventListener("focus", pushEditorUndo);
    el.addEventListener("input", updateFlipPreviewUI);
  });
  document.getElementById("edCustomBgInput").addEventListener("change", (e) => {
    const f = e.target.files?.[0];
    if (f) {
      _customBgBlobUrl = URL.createObjectURL(f);
      document.getElementById("edFrameStyleSelect").value = "custom_bg";
      updateFlipPreviewUI();
    }
  });

  document.getElementById("edMirrorBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.edMirror = !state.edMirror;
    updateFlipPreviewUI();
  });
  document.getElementById("edVertFlipBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.edVertFlip = !state.edVertFlip;
    updateFlipPreviewUI();
  });
  document.getElementById("edRotateBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.edRotate = (state.edRotate + 90) % 360;
    updateFlipPreviewUI();
  });
  document.getElementById("edResetAngleBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.edRotate = 0;
    state.edFreeAngle = 0;
    document.getElementById("edFreeAngleRange").value = "0";
    document.getElementById("edFreeAngleLbl").textContent = "0.0°";
    updateFlipPreviewUI();
  });
  document.getElementById("edFreeAngleRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edFreeAngleRange").addEventListener("input", (e) => {
    state.edFreeAngle = parseFloat(e.target.value) || 0;
    document.getElementById("edFreeAngleLbl").textContent = `${state.edFreeAngle.toFixed(1)}°`;
    updateFlipPreviewUI();
  });

  // Prominent Quick Bar directly under Video Player
  document.getElementById("edQuickMirrorBtn").addEventListener("click", () => document.getElementById("edMirrorBtn").click());
  document.getElementById("edQuickVFlipBtn").addEventListener("click", () => document.getElementById("edVertFlipBtn").click());
  document.getElementById("edQuickRotLeftBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.edRotate = (state.edRotate + 270) % 360;
    updateFlipPreviewUI();
  });
  document.getElementById("edQuickRotRightBtn").addEventListener("click", () => {
    pushEditorUndo();
    state.edRotate = (state.edRotate + 90) % 360;
    updateFlipPreviewUI();
  });
  document.getElementById("edQuickRot180Btn").addEventListener("click", () => {
    pushEditorUndo();
    state.edRotate = (state.edRotate + 180) % 360;
    updateFlipPreviewUI();
  });
  document.getElementById("edQuickAddLogoBtn").addEventListener("click", () => {
    document.getElementById("edLogoPanel").open = true;
    document.getElementById("edAddLogoBtn").click();
  });
  document.getElementById("edQuickExportNowBtn").addEventListener("click", () => document.getElementById("runEditBtn").click());

  // Live Color Grading & Black-and-White Preview directly on HTML5 Video!
  function updateLiveVideoFilterPreview() {
    const preset = document.getElementById("edColorSelect").value;
    const br = 1 + parseInt(document.getElementById("edBrightRange").value || "0", 10) / 100.0;
    const ct = parseInt(document.getElementById("edContrastRange").value || "100", 10) / 100.0;
    const st = parseInt(document.getElementById("edSatRange").value || "100", 10) / 100.0;
    const wm = parseInt(document.getElementById("edWarmthRange").value || "0", 10);

    const parts = [];
    if (preset === "bw_classic") parts.push("grayscale(100%) contrast(1.08)");
    else if (preset === "bw_noir") parts.push("grayscale(100%) contrast(1.36) brightness(0.96)");
    else if (preset === "sepia_vintage") parts.push("sepia(78%) contrast(1.06)");
    else if (preset === "vivid") parts.push("saturate(1.32) contrast(1.08)");
    else if (preset === "warm_film") parts.push("sepia(22%) saturate(1.15) contrast(1.05)");
    else if (preset === "cool_cinema") parts.push("hue-rotate(-10deg) saturate(1.08) contrast(1.08)");
    else if (preset === "pastel_kr") parts.push("brightness(1.06) contrast(0.96) saturate(1.06)");
    else if (preset === "cyberpunk") parts.push("saturate(1.42) contrast(1.16) hue-rotate(-8deg)");
    else if (preset === "retro_90s") parts.push("sepia(28%) contrast(0.95) brightness(1.03)");
    else if (preset === "moody_dark") parts.push("brightness(0.90) contrast(1.16) saturate(0.84)");

    if (Math.abs(br - 1) > 0.005) parts.push(`brightness(${br.toFixed(2)})`);
    if (Math.abs(ct - 1) > 0.005) parts.push(`contrast(${ct.toFixed(2)})`);
    if (Math.abs(st - 1) > 0.005) parts.push(`saturate(${st.toFixed(2)})`);
    if (wm > 2) parts.push(`sepia(${Math.min(45, Math.round(wm * 0.65))}%)`);
    else if (wm < -2) parts.push(`hue-rotate(${Math.max(-22, Math.round(wm * 0.4))}deg)`);

    edPreviewVideo.style.filter = parts.length ? parts.join(" ") : "none";
    document.getElementById("edStageWrap").style.boxShadow = document.getElementById("edVignetteCheck").checked
      ? "inset 0 0 65px rgba(0,0,0,0.85)"
      : "";
  }

  document.getElementById("edColorSelect").addEventListener("change", () => {
    pushEditorUndo();
    updateLiveVideoFilterPreview();
  });
  document.getElementById("edResetColorBtn").addEventListener("click", () => {
    pushEditorUndo();
    document.getElementById("edColorSelect").value = "none";
    document.getElementById("edBrightRange").value = "0";
    document.getElementById("edBrightLbl").textContent = "0%";
    document.getElementById("edContrastRange").value = "100";
    document.getElementById("edContrastLbl").textContent = "100%";
    document.getElementById("edSatRange").value = "100";
    document.getElementById("edSatLbl").textContent = "100%";
    document.getElementById("edWarmthRange").value = "0";
    document.getElementById("edWarmthLbl").textContent = "0";
    document.getElementById("edSharpRange").value = "0";
    document.getElementById("edSharpLbl").textContent = "0%";
    document.getElementById("edVignetteCheck").checked = false;
    updateLiveVideoFilterPreview();
  });

  [
    ["edBrightRange", "edBrightLbl", (v) => `${parseInt(v, 10) >= 0 ? "+" : ""}${v}%`],
    ["edContrastRange", "edContrastLbl", (v) => `${v}%`],
    ["edSatRange", "edSatLbl", (v) => `${v}%`],
    ["edWarmthRange", "edWarmthLbl", (v) => `${parseInt(v, 10) > 0 ? "+" : ""}${v}`],
    ["edSharpRange", "edSharpLbl", (v) => `${v}%`],
  ].forEach(([rngId, lblId, fmtFn]) => {
    const el = document.getElementById(rngId);
    el.addEventListener("change", pushEditorUndo);
    el.addEventListener("input", (e) => {
      document.getElementById(lblId).textContent = fmtFn(e.target.value);
      updateLiveVideoFilterPreview();
    });
  });

  ["edVignetteCheck", "edFadeCheck", "edLoudnormCheck", "edStripVocalsCheck", "edAntiCopyrightCheck", "edViralBarCheck"].forEach((cid) => {
    document.getElementById(cid).addEventListener("change", () => {
      pushEditorUndo();
      updateLiveVideoFilterPreview();
    });
  });

  document.getElementById("edCustomSrtInput").addEventListener("focus", pushEditorUndo);
  document.getElementById("edSubPosRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edSubPosRange").addEventListener("input", (e) => {
    document.getElementById("edSubPosLbl").textContent = `${e.target.value}%`;
  });
  document.getElementById("edSubSizeRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edSubSizeRange").addEventListener("input", (e) => {
    document.getElementById("edSubSizeLbl").textContent = e.target.value;
  });

  // Quick Tools inside Editor: Snapshot Frame (.PNG), Extract MP3 320kbps & Send to Video Narrator
  async function ensureEditorServerVideoPath() {
    if (edVaultVideoSelect.value) return edVaultVideoSelect.value;
    const f = edVideoFileInput.files?.[0];
    if (!f) return "";
    const fd = new FormData();
    fd.append("files", f);
    const r = await fetch("/api/storage/upload", { method: "POST", body: fd });
    const d = await r.json();
    if (r.ok && d.saved?.[0]?.abs_path) {
      const sv = d.saved[0];
      await refreshVaultData();
      ensureOptionInSelect(edVaultVideoSelect, sv.abs_path, sv.name, sv.stream_url);
      return sv.abs_path;
    }
    return "";
  }

  document.getElementById("edSeparateVocalsBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi tách xoá giọng nói gốc!");
      btn.textContent = "⏳ Đang tách xoá Giọng gốc & giữ Nhạc nền...";
      const r = await fetch("/api/editor/separate-vocals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await refreshVaultData();

      const banner = document.getElementById("edStemResultBanner");
      banner.classList.remove("hidden");
      banner.innerHTML = `
        <div style="font-weight:700;margin-bottom:6px;">✅ Đã tách giọng gốc thành công! Sẵn sàng ghép Giọng mới / Sub mới không lo bản quyền:</div>
        <div style="display:flex;gap:7px;flex-wrap:wrap;">
          <button type="button" class="btn-send-tr st-go-nar">🎬 Đưa Video Đã Xoá Giọng Gốc Sang Đọc Lời Mới & Hiện Sub Mới</button>
          <button type="button" class="btn-ghost-sm st-use-clean">✂️ Nạp Video Không Giọng Gốc Vào Khung Edit Này</button>
          <button type="button" class="btn-ghost-sm st-open-bgm">📂 Mở Tệp Nhạc Nền Sạch (${d.bgm_name})</button>
          <button type="button" class="btn-ghost-sm st-open-voc">📂 Mở Tệp Giọng Gốc Riêng (${d.vocals_name})</button>
        </div>
      `;
      banner.querySelector(".st-go-nar").addEventListener("click", () => {
        if (d.clean_video_path) sendVideoToNarrator(d.clean_video_path, d.clean_video_name);
      });
      banner.querySelector(".st-use-clean").addEventListener("click", () => {
        if (d.clean_video_path) {
          const stUrl = `/api/storage/stream-abs?path=${encodeURIComponent(d.clean_video_path)}`;
          ensureOptionInSelect(edVaultVideoSelect, d.clean_video_path, d.clean_video_name, stUrl);
          loadEditorPreviewFromStream(stUrl, d.clean_video_path, d.clean_video_name);
        }
      });
      banner.querySelector(".st-open-bgm").addEventListener("click", () => revealPathInFinder(d.bgm_mp3_path));
      banner.querySelector(".st-open-voc").addEventListener("click", () => revealPathInFinder(d.vocals_mp3_path));
      btn.textContent = "✓ Đã tách sạch Giọng gốc!";
      setTimeout(() => (btn.textContent = orig), 2500);
    } catch (err) {
      btn.textContent = orig;
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  // Open-Source GitHub PowerTools (Auto-Editor, PySceneDetect, OpenCV Face 9:16, Spotify Pedalboard)
  function showPowerToolResultBanner(titleHtml, savedPath, savedName) {
    const banner = document.getElementById("edStemResultBanner");
    banner.classList.remove("hidden");
    banner.innerHTML = `
      <div style="font-weight:700;margin-bottom:6px;">${titleHtml}</div>
      <div style="display:flex;gap:7px;flex-wrap:wrap;">
        <button type="button" class="btn-send-tr pt-load-ed">▶️ Mở Ngay Bản Này Trên Khung Xem Trước</button>
        <button type="button" class="btn-ghost-sm pt-open-fd">📂 Mở thư mục (${savedName})</button>
        <button type="button" class="btn-ghost-sm pt-save-dl">💾 Lưu Về Downloads</button>
      </div>
    `;
    banner.querySelector(".pt-load-ed").addEventListener("click", () => {
      const stUrl = `/api/storage/stream-abs?path=${encodeURIComponent(savedPath)}`;
      ensureOptionInSelect(edVaultVideoSelect, savedPath, savedName, stUrl);
      loadEditorPreviewFromStream(stUrl, savedPath, savedName);
    });
    banner.querySelector(".pt-open-fd").addEventListener("click", () => revealPathInFinder(savedPath));
    banner.querySelector(".pt-save-dl").addEventListener("click", (ev) => saveToMacDownloads(savedPath, ev.target));
  }

  document.getElementById("ptJumpcutBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi cắt khoảng lặng!");
      btn.textContent = "⏳ Auto-Editor đang cắt khoảng lặng...";
      const r = await fetch("/api/powertools/jumpcut-silence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await refreshVaultData();
      showPowerToolResultBanner(
        `⚡ Auto-Editor hoàn tất: Đã cắt gọn ${d.removed_seconds}s khoảng lặng (${d.orig_duration}s → ${d.new_duration}s)!`,
        d.saved_path,
        d.name
      );
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("ptSplitScenesBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi tự cắt tách cảnh!");
      btn.textContent = "⏳ PySceneDetect đang dò cảnh & cắt clip...";
      const r = await fetch("/api/powertools/split-scenes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await refreshVaultData();
      const clips = d.exported_clips || [];
      if (clips.length) {
        const banner = document.getElementById("edStemResultBanner");
        banner.classList.remove("hidden");
        banner.innerHTML = `
          <div style="font-weight:700;margin-bottom:6px;">🎬 PySceneDetect đã tự dò & tách xuất ${clips.length} cảnh Highlight độc lập vào Kho Tệp:</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;"></div>
        `;
        const row = banner.lastElementChild;
        clips.forEach((cl) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "btn-ghost-sm";
          b.textContent = `▶️ Cảnh #${cl.index} (${cl.duration}s)`;
          b.addEventListener("click", () => {
            const stUrl = `/api/storage/stream-abs?path=${encodeURIComponent(cl.saved_path)}`;
            ensureOptionInSelect(edVaultVideoSelect, cl.saved_path, cl.name, stUrl);
            loadEditorPreviewFromStream(stUrl, cl.saved_path, cl.name);
          });
          row.appendChild(b);
        });
      }
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("ptSmartFace916Btn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi cắt dọc 9:16 bám khuôn mặt!");
      btn.textContent = "⏳ OpenCV đang dò mặt & cắt dọc 9:16...";
      const r = await fetch("/api/powertools/smart-face-916", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await refreshVaultData();
      showPowerToolResultBanner(
        `🎯 OpenCV hoàn tất: Đã cắt dọc TikTok 9:16 (1080×1920) bám tâm chủ thể tại vị trí ${d.focus_x_pct}%!`,
        d.saved_path,
        d.name
      );
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("ptStudioAudioBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi lọc ồn & nâng cấp âm thanh!");
      btn.textContent = "⏳ Spotify Pedalboard đang lọc ồn & làm dày giọng...";
      const r = await fetch("/api/powertools/studio-audio", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await refreshVaultData();
      showPowerToolResultBanner(
        `🎙️ Spotify Pedalboard + NoiseReduce hoàn tất: Đã khử ồn tạp âm & nén âm chuẩn phòng thu!`,
        d.saved_path,
        d.name
      );
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("edSnapFrameBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi chụp ảnh khung hình!");
      btn.textContent = "⏳ Đang chụp PNG...";
      const r = await fetch("/api/editor/snapshot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: edPreviewVideo.currentTime || 0.5 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      btn.textContent = `✓ Đã lưu ${d.name}`;
      refreshVaultData();
      setTimeout(() => (btn.textContent = orig), 2200);
    } catch (err) {
      btn.textContent = orig;
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("edExtractMp3Btn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video trước khi tách nhạc MP3!");
      btn.textContent = "⏳ Đang tách MP3 320kbps...";
      const r = await fetch("/api/editor/extract-mp3", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vp, timestamp_sec: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      btn.textContent = `✓ Đã tách ${d.name}`;
      refreshVaultData();
      setTimeout(() => (btn.textContent = orig), 2200);
    } catch (err) {
      btn.textContent = orig;
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("edGoNarrateBtn").addEventListener("click", async () => {
    const vp = await ensureEditorServerVideoPath();
    if (!vp) return showAppToast("Hãy chọn 1 Video trước để đưa sang phòng Đọc & Hiện Sub!", true);
    sendVideoToNarrator(vp, vp.split(/[\\/]/).pop());
  });

  // Viral Trend, Hook & Anti-Copyright Advisor
  document.getElementById("runViralAdvisorBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang phân tích thuật toán đề xuất & sinh Hook giữ chân 3 giây đầu...";
    try {
      const r = await fetch("/api/viral/blueprint", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: document.getElementById("viralTopicInput").value.trim(),
          niche: document.getElementById("viralNicheSelect").value,
          platform: document.getElementById("viralPlatSelect").value,
          video_path: edVaultVideoSelect.value || "",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));

      document.getElementById("viralResultArea").classList.remove("hidden");
      document.getElementById("viralScoresRow").innerHTML = `
        <span class="pill pill-free" style="font-size:13px;padding:6px 12px;">🔥 Điểm Dễ Ăn Đề Xuất: ${d.viral_score}/100</span>
        <span class="pill pill-tech" style="font-size:13px;padding:6px 12px;">🛡️ Độ An Toàn Bản Quyền: ${d.copyright_safety_score}/100</span>
        <div class="small-note" style="width:100%;color:#fde68a;">💡 ${d.summary_advice}</div>
      `;

      const hList = document.getElementById("viralHooksList");
      hList.innerHTML = "";
      (d.hooks_3s || []).forEach((hk) => {
        const row = document.createElement("div");
        row.className = "layer-row";
        row.style.flexDirection = "column";
        row.style.alignItems = "flex-start";
        row.innerHTML = `
          <div class="hk-txt" style="font-size:12.8px;color:#f8fafc;margin-bottom:5px;"></div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn-send-tr hk-to-nar" style="padding:3px 9px;font-size:11.5px;">🎙️ Đưa sang Đọc Lồng Tiếng + Sub Mới</button>
            <button type="button" class="btn-ghost-sm hk-to-top" style="padding:3px 9px;font-size:11.5px;">📌 Gắn làm Tiêu đề nổi trên Video</button>
          </div>
        `;
        row.querySelector(".hk-txt").textContent = `"${hk}"`;
        row.querySelector(".hk-to-nar").addEventListener("click", () => {
          const curScript = document.getElementById("narScriptInput").value.trim();
          document.getElementById("narScriptInput").value = curScript ? `${hk}\n${curScript}` : hk;
          sendVideoToNarrator(edVaultVideoSelect.value || "", "");
        });
        row.querySelector(".hk-to-top").addEventListener("click", () => {
          pushEditorUndo();
          document.getElementById("edLogoPanel").open = true;
          document.getElementById("edTopHookInput").value = hk.slice(0, 58);
          document.getElementById("edTopHookInput").scrollIntoView({ behavior: "smooth", block: "center" });
        });
        hList.appendChild(row);
      });

      const mBox = document.getElementById("viralMetaBox");
      mBox.innerHTML = `
        <div><strong>🎵 Tiêu đề TikTok:</strong> ${d.titles_by_platform.tiktok}<br/><span style="color:#38bdf8;">${d.hashtags_by_platform.tiktok}</span></div>
        <div><strong>📘 Caption Facebook Reels/Page:</strong> ${d.titles_by_platform.facebook}<br/><span style="color:#38bdf8;">${d.hashtags_by_platform.facebook}</span></div>
        <div><strong>▶️ Tiêu đề YouTube:</strong> ${d.titles_by_platform.youtube}<br/><span style="color:#38bdf8;">${d.hashtags_by_platform.youtube}</span></div>
        <div style="padding-top:6px;border-top:1px solid rgba(255,255,255,0.08);">
          <strong>⏰ Khung giờ vàng dễ cắn đề xuất nhất:</strong><br/>
          ${(d.best_posting_times || []).map((t) => `• ${t}`).join("<br/>")}
        </div>
      `;

      const cBox = document.getElementById("viralChecklistBox");
      cBox.innerHTML =
        (d.checklist || [])
          .map((it) => `<div>${it.ok ? "✅" : "⚠️"} <strong>${it.label}:</strong> <span style="color:#cbd5e1;">${it.fix_tip}</span></div>`)
          .join("") +
        `<div style="margin-top:6px;padding-top:6px;border-top:1px solid rgba(255,255,255,0.08);color:#a7f3d0;">` +
        (d.algorithm_secrets || []).join("<br/>") +
        `</div>`;
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  // Tool mode switching
  function setEditorTool(tool) {
    state.edTool = tool;
    document.querySelectorAll("#edCanvasToolBar .tool-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.etool === tool);
    });
    edOverlayCanvas.style.cursor = tool === "move" ? "grab" : "crosshair";
  }
  document.querySelectorAll("#edCanvasToolBar .tool-pill").forEach((btn) => {
    btn.addEventListener("click", () => setEditorTool(btn.dataset.etool));
  });

  // Add / Replace / Snap / Resize Multi-Logos
  const edLogoFileInput = document.getElementById("edLogoFileInput");
  const edReplaceLogoInput = document.getElementById("edReplaceLogoInput");
  document.getElementById("edAddLogoBtn").addEventListener("click", () => edLogoFileInput.click());
  document.getElementById("edReplaceLogoBtn").addEventListener("click", () => edReplaceLogoInput.click());

  async function uploadLogoAsset(file) {
    const fd = new FormData();
    fd.append("logo", file);
    const r = await fetch("/api/editor/upload-logo", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(parseApiError(d));
    return d;
  }

  edLogoFileInput.addEventListener("change", async () => {
    const f = edLogoFileInput.files?.[0];
    if (!f) return;
    try {
      const asset = await uploadLogoAsset(f);
      pushEditorUndo();
      const id = uid("logo");
      const offset = (state.logoLayers.length * 0.05) % 0.35;
      const layer = {
        id,
        name: asset.name,
        logo_path: asset.logo_path,
        preview_url: asset.preview_url,
        imgObj: ensureLogoImageLoaded(asset.preview_url, drawEditorCanvas),
        x: Math.min(0.82, 0.78 - offset),
        y: Math.min(0.82, 0.04 + offset),
        scale_pct: parseInt(document.getElementById("edLogoScaleRange").value, 10) || 16,
        opacity: (parseInt(document.getElementById("edLogoOpacityRange").value, 10) || 95) / 100.0,
        rotate_deg: 0,
        start_sec: 0,
        end_sec: 0,
      };
      state.logoLayers.push(layer);
      state.selectedItem = { kind: "logo", id };
      setEditorTool("move");
      syncSelectedInspectorUI();
      renderLayersList();
      drawEditorCanvas();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      edLogoFileInput.value = "";
    }
  });

  edReplaceLogoInput.addEventListener("change", async () => {
    const f = edReplaceLogoInput.files?.[0];
    if (!f || state.selectedItem?.kind !== "logo") return;
    try {
      const asset = await uploadLogoAsset(f);
      pushEditorUndo();
      const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
      if (lyr) {
        lyr.name = asset.name;
        lyr.logo_path = asset.logo_path;
        lyr.preview_url = asset.preview_url;
        lyr.imgObj = ensureLogoImageLoaded(asset.preview_url, drawEditorCanvas);
      }
      renderLayersList();
      drawEditorCanvas();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      edReplaceLogoInput.value = "";
    }
  });

  document.querySelectorAll(".lg-snap").forEach((btn) => {
    btn.addEventListener("click", () => {
      let lyr = state.selectedItem?.kind === "logo" ? state.logoLayers.find((x) => x.id === state.selectedItem.id) : state.logoLayers[state.logoLayers.length - 1];
      if (!lyr) return showAppToast("Hãy bấm '➕ Tải Ảnh Logo Mới Lên Video' trước!", true);
      pushEditorUndo();
      const wNorm = lyr.scale_pct / 100.0;
      const p = btn.dataset.pos;
      if (p === "top_left") { lyr.x = 0.03; lyr.y = 0.04; }
      else if (p === "top_right") { lyr.x = Math.max(0.02, 0.97 - wNorm); lyr.y = 0.04; }
      else if (p === "center") { lyr.x = Math.max(0.02, 0.5 - wNorm / 2); lyr.y = 0.42; }
      else if (p === "bottom_left") { lyr.x = 0.03; lyr.y = 0.80; }
      else if (p === "bottom_right") { lyr.x = Math.max(0.02, 0.97 - wNorm); lyr.y = 0.80; }
      else if (p === "cover_region" && state.eraseRegions[0]) {
        lyr.x = state.eraseRegions[0].x;
        lyr.y = state.eraseRegions[0].y;
      }
      state.selectedItem = { kind: "logo", id: lyr.id };
      drawEditorCanvas();
    });
  });

  document.getElementById("edLogoScaleRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edLogoScaleRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("edLogoScaleLabel").textContent = `${v}%`;
    if (state.selectedItem?.kind === "logo") {
      const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
      if (lyr) { lyr.scale_pct = v; drawEditorCanvas(); renderLayersList(); }
    }
  });

  document.getElementById("edLogoOpacityRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edLogoOpacityRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("edLogoOpacityLbl").textContent = `${v}%`;
    if (state.selectedItem?.kind === "logo") {
      const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
      if (lyr) { lyr.opacity = v / 100.0; drawEditorCanvas(); }
    }
  });

  document.getElementById("edLogoRotRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edLogoRotRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10) || 0;
    document.getElementById("edLogoRotLbl").textContent = `${v}°`;
    if (state.selectedItem?.kind === "logo") {
      const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
      if (lyr) { lyr.rotate_deg = v; drawEditorCanvas(); }
    }
  });

  const _syncLogoTimeRange = () => {
    if (state.selectedItem?.kind !== "logo") return;
    const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
    if (!lyr) return;
    pushEditorUndo();
    lyr.start_sec = Math.max(0, parseFloat(document.getElementById("edLogoStartSecInput").value) || 0);
    lyr.end_sec = Math.max(0, parseFloat(document.getElementById("edLogoEndSecInput").value) || 0);
  };
  document.getElementById("edLogoStartSecInput").addEventListener("change", _syncLogoTimeRange);
  document.getElementById("edLogoEndSecInput").addEventListener("change", _syncLogoTimeRange);

  document.getElementById("edBlurStrengthRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edBlurStrengthRange").addEventListener("input", (e) => {
    const v = parseInt(e.target.value, 10);
    document.getElementById("edBlurStrengthLbl").textContent = `${v}`;
    if (state.selectedItem?.kind === "region") {
      const reg = state.eraseRegions.find((x) => x.id === state.selectedItem.id);
      if (reg) reg.blur_strength = v;
    }
  });

  document.getElementById("edRemoveLogoBgBtn").addEventListener("click", async (e) => {
    if (state.selectedItem?.kind !== "logo") return;
    const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
    if (!lyr) return;
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Rembg đang xoá nền...";
    try {
      const r = await fetch("/api/editor/logo-remove-bg", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ logo_path: lyr.logo_path }),
      });
      const asset = await r.json();
      if (!r.ok) throw new Error(parseApiError(asset));
      pushEditorUndo();
      lyr.name = asset.name;
      lyr.logo_path = asset.logo_path;
      lyr.preview_url = asset.preview_url;
      lyr.imgObj = ensureLogoImageLoaded(asset.preview_url, drawEditorCanvas);
      renderLayersList();
      drawEditorCanvas();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  function syncSelectedInspectorUI() {
    const repBtn = document.getElementById("edReplaceLogoBtn");
    const remBgBtn = document.getElementById("edRemoveLogoBgBtn");
    if (state.selectedItem?.kind === "logo") {
      const lyr = state.logoLayers.find((x) => x.id === state.selectedItem.id);
      repBtn.disabled = !lyr;
      remBgBtn.disabled = !lyr;
      if (lyr) {
        document.getElementById("edLogoScaleRange").value = lyr.scale_pct;
        document.getElementById("edLogoScaleLabel").textContent = `${lyr.scale_pct}%`;
        const op = Math.round(lyr.opacity * 100);
        document.getElementById("edLogoOpacityRange").value = op;
        document.getElementById("edLogoOpacityLbl").textContent = `${op}%`;
        document.getElementById("edLogoRotRange").value = lyr.rotate_deg || 0;
        document.getElementById("edLogoRotLbl").textContent = `${lyr.rotate_deg || 0}°`;
        document.getElementById("edLogoStartSecInput").value = lyr.start_sec || 0;
        document.getElementById("edLogoEndSecInput").value = lyr.end_sec || 0;
      }
    } else {
      repBtn.disabled = true;
      remBgBtn.disabled = true;
      if (state.selectedItem?.kind === "region") {
        const reg = state.eraseRegions.find((x) => x.id === state.selectedItem.id);
        if (reg) {
          document.getElementById("edBlurStrengthRange").value = reg.blur_strength || 22;
          document.getElementById("edBlurStrengthLbl").textContent = `${reg.blur_strength || 22}`;
        }
      }
    }
  }

  function deleteSelectedEditorItem() {
    if (!state.selectedItem) return;
    pushEditorUndo();
    if (state.selectedItem.kind === "logo") {
      state.logoLayers = state.logoLayers.filter((x) => x.id !== state.selectedItem.id);
    } else {
      state.eraseRegions = state.eraseRegions.filter((x) => x.id !== state.selectedItem.id);
    }
    state.selectedItem = null;
    syncSelectedInspectorUI();
    renderLayersList();
    drawEditorCanvas();
  }
  document.getElementById("edDeleteSelectedBtn").addEventListener("click", deleteSelectedEditorItem);

  function renderLayersList() {
    if (!state.logoLayers.length && !state.eraseRegions.length) {
      edLayersList.innerHTML = `<p class="empty-text">Chưa có lớp Logo hoặc vùng làm mờ nào. Hãy kéo chuột trên mặt video hoặc bấm "➕ Tải Ảnh Logo Mới"!</p>`;
      return;
    }
    edLayersList.innerHTML = "";

    state.logoLayers.forEach((lyr, idx) => {
      const isSel = state.selectedItem?.kind === "logo" && state.selectedItem?.id === lyr.id;
      const row = document.createElement("div");
      row.className = `layer-row ${isSel ? "selected" : ""}`;
      row.innerHTML = `
        <div style="cursor:pointer;flex:1;"><strong>🏷️ Logo #${idx + 1}:</strong> ${lyr.name} <span style="color:#94a3b8;">(Cỡ ${lyr.scale_pct}%)</span></div>
        <div class="layer-actions">
          <button type="button" class="btn-ghost-sm l-move">🖐️ Kéo/Sửa</button>
          <button type="button" class="btn-ghost-sm l-del" style="color:#fda4af;">🗑️ Xoá</button>
        </div>
      `;
      row.firstElementChild.addEventListener("click", () => {
        state.selectedItem = { kind: "logo", id: lyr.id };
        setEditorTool("move");
        syncSelectedInspectorUI();
        renderLayersList();
        drawEditorCanvas();
      });
      row.querySelector(".l-move").addEventListener("click", () => {
        state.selectedItem = { kind: "logo", id: lyr.id };
        setEditorTool("move");
        syncSelectedInspectorUI();
        renderLayersList();
        drawEditorCanvas();
      });
      row.querySelector(".l-del").addEventListener("click", () => {
        pushEditorUndo();
        state.logoLayers = state.logoLayers.filter((x) => x.id !== lyr.id);
        if (isSel) state.selectedItem = null;
        syncSelectedInspectorUI();
        renderLayersList();
        drawEditorCanvas();
      });
      edLayersList.appendChild(row);
    });

    const modeNames = { blur: "🌫️ Làm mờ", mosaic: "🔲 Pixel", delogo: "🧽 Xoá Logo", solid_bar: "⬛ Hộp tối" };
    state.eraseRegions.forEach((reg, idx) => {
      const isSel = state.selectedItem?.kind === "region" && state.selectedItem?.id === reg.id;
      const row = document.createElement("div");
      row.className = `layer-row ${isSel ? "selected" : ""}`;
      row.innerHTML = `
        <div style="cursor:pointer;flex:1;"><strong>${modeNames[reg.mode] || reg.mode} #${idx + 1}</strong></div>
        <div class="layer-actions">
          <select class="r-mode-sel" style="width:auto;padding:3px 6px;font-size:11.5px;">
            <option value="blur" ${reg.mode === "blur" ? "selected" : ""}>Làm mờ</option>
            <option value="mosaic" ${reg.mode === "mosaic" ? "selected" : ""}>Che Pixel</option>
            <option value="delogo" ${reg.mode === "delogo" ? "selected" : ""}>Xoá Delogo</option>
            <option value="solid_bar" ${reg.mode === "solid_bar" ? "selected" : ""}>Hộp tối</option>
          </select>
          <button type="button" class="btn-ghost-sm r-del" style="color:#fda4af;">🗑️ Xoá</button>
        </div>
      `;
      row.firstElementChild.addEventListener("click", () => {
        state.selectedItem = { kind: "region", id: reg.id };
        setEditorTool("move");
        syncSelectedInspectorUI();
        renderLayersList();
        drawEditorCanvas();
      });
      row.querySelector(".r-mode-sel").addEventListener("change", (ev) => {
        pushEditorUndo();
        reg.mode = ev.target.value;
        renderLayersList();
        drawEditorCanvas();
      });
      row.querySelector(".r-del").addEventListener("click", () => {
        pushEditorUndo();
        state.eraseRegions = state.eraseRegions.filter((x) => x.id !== reg.id);
        if (isSel) state.selectedItem = null;
        syncSelectedInspectorUI();
        renderLayersList();
        drawEditorCanvas();
      });
      edLayersList.appendChild(row);
    });
  }

  // Interactive Canvas Geometry & Hit-Testing (Supports Drawing, Dragging & Corner Resizing!)
  function getDisplayedVideoMetrics() {
    const wrapRect = document.getElementById("edStageWrap").getBoundingClientRect();
    const vRect = edPreviewVideo.getBoundingClientRect();
    const vw = edPreviewVideo.videoWidth || 1280;
    const vh = edPreviewVideo.videoHeight || 720;
    const elemW = Math.max(20, vRect.width);
    const elemH = Math.max(20, vRect.height);
    const scale = Math.min(elemW / vw, elemH / vh);
    const dispW = Math.max(20, Math.round(vw * scale));
    const dispH = Math.max(20, Math.round(vh * scale));
    const offsetLeft = Math.round((vRect.left - wrapRect.left) + (elemW - dispW) / 2);
    const offsetTop = Math.round((vRect.top - wrapRect.top) + (elemH - dispH) / 2);
    return { dispW, dispH, offsetLeft, offsetTop };
  }

  function syncCanvasSize() {
    const { dispW, dispH, offsetLeft, offsetTop } = getDisplayedVideoMetrics();
    const canvasH = Math.max(20, dispH - 40);
    edOverlayCanvas.style.left = `${offsetLeft}px`;
    edOverlayCanvas.style.top = `${offsetTop}px`;
    edOverlayCanvas.style.width = `${dispW}px`;
    edOverlayCanvas.style.height = `${canvasH}px`;
    edOverlayCanvas.width = dispW;
    edOverlayCanvas.height = canvasH;
    drawEditorCanvas();
  }
  window.addEventListener("resize", syncCanvasSize);
  edPreviewVideo.addEventListener("loadedmetadata", syncCanvasSize);

  function _normVideoPt(clientX, clientY) {
    const rect = edOverlayCanvas.getBoundingClientRect();
    const fullH = Math.max(1, rect.height + 40);
    return {
      x: Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width))),
      y: Math.max(0, Math.min(0.98, (clientY - rect.top) / fullH)),
    };
  }

  function _logoNormBox(lyr) {
    const w = lyr.scale_pct / 100.0;
    const fullH = edOverlayCanvas.height + 40;
    const aspect = lyr.imgObj && lyr.imgObj.naturalWidth ? lyr.imgObj.naturalHeight / lyr.imgObj.naturalWidth : 0.5;
    const pxW = w * edOverlayCanvas.width;
    const pxH = pxW * aspect;
    const h = Math.max(0.03, pxH / Math.max(1, fullH));
    return { x: lyr.x, y: lyr.y, w, h };
  }

  function drawEditorCanvas(tempRect = null) {
    const ctx = edOverlayCanvas.getContext("2d");
    const w = edOverlayCanvas.width;
    const h = edOverlayCanvas.height;
    const fullH = h + 40;
    ctx.clearRect(0, 0, w, h);

    // 1. Draw Blur / Mosaic / Delogo / Solid Regions
    state.eraseRegions.forEach((r, idx) => {
      const rx = r.x * w;
      const ry = r.y * fullH;
      const rw = r.w * w;
      const rh = r.h * fullH;
      const isSel = state.selectedItem?.kind === "region" && state.selectedItem?.id === r.id;

      ctx.fillStyle =
        r.mode === "blur"
          ? "rgba(56, 189, 248, 0.28)"
          : r.mode === "mosaic"
          ? "rgba(168, 85, 247, 0.30)"
          : r.mode === "delogo"
          ? "rgba(251, 114, 153, 0.28)"
          : "rgba(15, 23, 42, 0.90)";
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeStyle = isSel ? "#fde047" : "#38bdf8";
      ctx.lineWidth = isSel ? 2.5 : 1.8;
      ctx.strokeRect(rx, ry, rw, rh);

      ctx.fillStyle = "#fff";
      ctx.font = "bold 11.5px sans-serif";
      const tag = r.mode === "blur" ? "MỜ" : r.mode === "mosaic" ? "PIXEL" : r.mode === "delogo" ? "XOÁ" : "CHE";
      ctx.fillText(`#${idx + 1} ${tag}`, rx + 5, Math.min(h - 4, ry + 14));

      if (isSel) {
        ctx.fillStyle = "#fde047";
        ctx.fillRect(rx + rw - 9, ry + rh - 9, 9, 9);
      }
    });

    // 2. Draw Live Uploaded Logo Layers!
    state.logoLayers.forEach((lyr, idx) => {
      const box = _logoNormBox(lyr);
      const lx = box.x * w;
      const ly = box.y * fullH;
      const lw = box.w * w;
      const lh = box.h * fullH;
      const isSel = state.selectedItem?.kind === "logo" && state.selectedItem?.id === lyr.id;

      ctx.save();
      ctx.globalAlpha = lyr.opacity;
      if (lyr.rotate_deg) {
        ctx.translate(lx + lw / 2, ly + lh / 2);
        ctx.rotate((lyr.rotate_deg * Math.PI) / 180.0);
        ctx.translate(-(lx + lw / 2), -(ly + lh / 2));
      }
      if (lyr.imgObj && lyr.imgObj.complete && lyr.imgObj.naturalWidth) {
        ctx.drawImage(lyr.imgObj, lx, ly, lw, lh);
      } else {
        ctx.fillStyle = "rgba(16, 185, 129, 0.35)";
        ctx.fillRect(lx, ly, lw, lh);
      }
      ctx.restore();

      ctx.strokeStyle = isSel ? "#34d399" : "rgba(255,255,255,0.55)";
      ctx.lineWidth = isSel ? 2.4 : 1.2;
      ctx.setLineDash([5, 3]);
      ctx.strokeRect(lx, ly, lw, lh);
      ctx.setLineDash([]);

      if (isSel) {
        ctx.fillStyle = "#34d399";
        ctx.fillRect(lx + lw - 10, ly + lh - 10, 10, 10);
        ctx.fillStyle = "#fff";
        ctx.font = "bold 11px sans-serif";
        ctx.fillText(`Logo #${idx + 1}`, lx + 4, Math.max(12, ly - 4));
      }
    });

    if (tempRect) {
      ctx.strokeStyle = "#fb7299";
      ctx.lineWidth = 2;
      ctx.strokeRect(tempRect.x * w, tempRect.y * fullH, tempRect.w * w, tempRect.h * fullH);
    }
  }

  function hitTestCanvas(pt) {
    const handleTol = 0.032;
    // Check logos top-down
    for (let i = state.logoLayers.length - 1; i >= 0; i--) {
      const lyr = state.logoLayers[i];
      const b = _logoNormBox(lyr);
      if (Math.abs(pt.x - (b.x + b.w)) < handleTol && Math.abs(pt.y - (b.y + b.h)) < handleTol) {
        return { kind: "logo", id: lyr.id, action: "resize", item: lyr, box: b };
      }
      if (pt.x >= b.x && pt.x <= b.x + b.w && pt.y >= b.y && pt.y <= b.y + b.h) {
        return { kind: "logo", id: lyr.id, action: "drag", item: lyr, box: b };
      }
    }
    // Check regions top-down
    for (let i = state.eraseRegions.length - 1; i >= 0; i--) {
      const r = state.eraseRegions[i];
      if (Math.abs(pt.x - (r.x + r.w)) < handleTol && Math.abs(pt.y - (r.y + r.h)) < handleTol) {
        return { kind: "region", id: r.id, action: "resize", item: r, box: r };
      }
      if (pt.x >= r.x && pt.x <= r.x + r.w && pt.y >= r.y && pt.y <= r.y + r.h) {
        return { kind: "region", id: r.id, action: "drag", item: r, box: r };
      }
    }
    return null;
  }

  edOverlayCanvas.addEventListener("mousedown", (e) => {
    syncCanvasSize();
    const pt = _normVideoPt(e.clientX, e.clientY);
    const hit = hitTestCanvas(pt);

    if (hit && (state.edTool === "move" || hit.kind === "logo" || hit.action === "resize")) {
      pushEditorUndo();
      state.selectedItem = { kind: hit.kind, id: hit.id };
      syncSelectedInspectorUI();
      renderLayersList();
      state.interaction = {
        mode: hit.action,
        kind: hit.kind,
        item: hit.item,
        startPt: pt,
        origX: hit.box.x,
        origY: hit.box.y,
        origW: hit.box.w,
        origH: hit.box.h,
        origScale: hit.item.scale_pct || 16,
      };
      drawEditorCanvas();
      return;
    }

    if (state.edTool === "move") {
      state.selectedItem = null;
      syncSelectedInspectorUI();
      renderLayersList();
      drawEditorCanvas();
      return;
    }

    state.interaction = { mode: "draw", startPt: pt };
  });

  window.addEventListener("mousemove", (e) => {
    if (!state.interaction) return;
    const pt = _normVideoPt(e.clientX, e.clientY);
    const act = state.interaction;

    if (act.mode === "drag") {
      const dx = pt.x - act.startPt.x;
      const dy = pt.y - act.startPt.y;
      act.item.x = Math.max(0, Math.min(0.96, act.origX + dx));
      act.item.y = Math.max(0, Math.min(0.96, act.origY + dy));
      drawEditorCanvas();
    } else if (act.mode === "resize") {
      const dx = pt.x - act.startPt.x;
      const dy = pt.y - act.startPt.y;
      if (act.kind === "logo") {
        const newScale = Math.max(4, Math.min(60, Math.round((act.origW + dx) * 100)));
        act.item.scale_pct = newScale;
        document.getElementById("edLogoScaleRange").value = newScale;
        document.getElementById("edLogoScaleLabel").textContent = `${newScale}%`;
      } else {
        act.item.w = Math.max(0.02, Math.min(1 - act.item.x, act.origW + dx));
        act.item.h = Math.max(0.02, Math.min(0.98 - act.item.y, act.origH + dy));
      }
      drawEditorCanvas();
    } else if (act.mode === "draw") {
      drawEditorCanvas({
        x: Math.min(act.startPt.x, pt.x),
        y: Math.min(act.startPt.y, pt.y),
        w: Math.abs(pt.x - act.startPt.x),
        h: Math.abs(pt.y - act.startPt.y),
      });
    }
  });

  window.addEventListener("mouseup", (e) => {
    if (!state.interaction) return;
    const act = state.interaction;
    state.interaction = null;

    if (act.mode === "draw") {
      const pt = _normVideoPt(e.clientX, e.clientY);
      const w = Math.abs(pt.x - act.startPt.x);
      const h = Math.abs(pt.y - act.startPt.y);
      if (w >= 0.018 && h >= 0.018 && state.eraseRegions.length < 15) {
        pushEditorUndo();
        const id = uid("reg");
        state.eraseRegions.push({
          id,
          x: Math.min(act.startPt.x, pt.x),
          y: Math.min(act.startPt.y, pt.y),
          w,
          h,
          mode: state.edTool,
          blur_strength: parseInt(document.getElementById("edBlurStrengthRange").value, 10) || 22,
        });
        state.selectedItem = { kind: "region", id };
        syncSelectedInspectorUI();
        renderLayersList();
      }
      drawEditorCanvas();
    } else {
      renderLayersList();
      drawEditorCanvas();
    }
  });

  const addPresetRegion = (x, y, w, h) => {
    syncCanvasSize();
    if (state.eraseRegions.length < 15) {
      pushEditorUndo();
      const id = uid("reg");
      const mode = state.edTool === "move" ? "blur" : state.edTool;
      state.eraseRegions.push({
        id,
        x,
        y,
        w,
        h,
        mode,
        blur_strength: parseInt(document.getElementById("edBlurStrengthRange").value, 10) || 22,
      });
      state.selectedItem = { kind: "region", id };
      renderLayersList();
      drawEditorCanvas();
    }
  };
  document.getElementById("edPresetTopRightBtn").addEventListener("click", () => addPresetRegion(0.76, 0.03, 0.21, 0.11));
  document.getElementById("edPresetTopLeftBtn").addEventListener("click", () => addPresetRegion(0.03, 0.03, 0.21, 0.11));
  document.getElementById("edPresetBotRightBtn").addEventListener("click", () => addPresetRegion(0.74, 0.84, 0.23, 0.12));
  document.getElementById("edPresetBotSubBtn").addEventListener("click", () => addPresetRegion(0.06, 0.82, 0.88, 0.14));
  document.getElementById("edClearRegionsBtn").addEventListener("click", () => {
    if (!state.eraseRegions.length) return;
    pushEditorUndo();
    state.eraseRegions = [];
    if (state.selectedItem?.kind === "region") state.selectedItem = null;
    renderLayersList();
    drawEditorCanvas();
  });

  // Audio / Music Mode UI
  function updateEditorAudioModeUI() {
    const m = document.getElementById("edAudioModeSelect").value;
    document.getElementById("edNewMusicBox").classList.toggle("hidden", m !== "replace_music" && m !== "mix_music");
    document.getElementById("edOrigVolBox").classList.toggle("hidden", m !== "keep_orig" && m !== "mix_music");
  }
  document.getElementById("edAudioModeSelect").addEventListener("change", () => {
    pushEditorUndo();
    updateEditorAudioModeUI();
  });
  document.getElementById("edSpeedRange").addEventListener("change", pushEditorUndo);
  document.getElementById("edSpeedRange").addEventListener("input", (e) => {
    document.getElementById("edSpeedLabel").textContent = `${(parseInt(e.target.value, 10) / 100).toFixed(2)}x`;
  });
  document.getElementById("edOrigVolRange").addEventListener("input", (e) => {
    document.getElementById("edOrigVolLbl").textContent = `${e.target.value}%`;
  });
  document.getElementById("edBgmVolRange").addEventListener("input", (e) => {
    document.getElementById("edBgmVolLbl").textContent = `${e.target.value}%`;
  });

  // Cancel Active Editor Export
  document.getElementById("edCancelBtn").addEventListener("click", async () => {
    if (!state.activeEditId) return;
    await fetch(`/api/editor/${state.activeEditId}/cancel`, { method: "POST" });
  });

  // Continue Editing On Top Of Newly Exported Video (Pushes to edRenderHistory so user can rollback anytime!)
  document.getElementById("edContinueEditBtn").addEventListener("click", () => {
    const latest = state.edRenderHistory[state.edRenderHistory.length - 1];
    if (!latest?.videoPath) return;
    pushEditorUndo();
    state.eraseRegions = [];
    state.logoLayers = [];
    state.selectedItem = null;
    state.edMirror = false;
    state.edVertFlip = false;
    state.edRotate = 0;
    state.edFreeAngle = 0;
    document.getElementById("edFreeAngleRange").value = "0";
    document.getElementById("edFreeAngleLbl").textContent = "0.0°";
    updateFlipPreviewUI();
    renderLayersList();
    drawEditorCanvas();
    ensureOptionInSelect(edVaultVideoSelect, latest.videoPath, latest.label, latest.streamUrl);
    edPreviewVideo.src = latest.streamUrl;
    document.getElementById("edStageWrap").scrollIntoView({ behavior: "smooth", block: "center" });
  });

  // Run Video Export with Live 0% -> 100% Progress Bar!
  document.getElementById("runEditBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true;

    const opts = {
      title: document.getElementById("edBrandTextInput").value.trim() || "Video_NovaCut_Edited",
      trim_start: document.getElementById("edTrimStart").value.trim(),
      trim_end: document.getElementById("edTrimEnd").value.trim(),
      speed: parseInt(document.getElementById("edSpeedRange").value, 10) / 100.0,
      crop_top_pct: parseInt(document.getElementById("edCropTop").value || "0", 10),
      crop_bottom_pct: parseInt(document.getElementById("edCropBot").value || "0", 10),
      rotate: state.edRotate,
      free_angle: state.edFreeAngle || 0,
      mirror_flip: state.edMirror,
      vertical_flip: state.edVertFlip,
      aspect_mode: document.getElementById("edAspectSelect").value,
      aspect_fit_mode: document.getElementById("edFitModeSelect").value,
      output_res: document.getElementById("edOutResSelect").value,
      custom_width: parseInt(document.getElementById("edCustomWidthInput").value || "1920", 10),
      custom_height: parseInt(document.getElementById("edCustomHeightInput").value || "1080", 10),
      video_scale_pct: parseInt(document.getElementById("edVidScaleRange").value || "100", 10),
      video_pos_mode: document.getElementById("edVidPosSelect").value,
      frame_style: document.getElementById("edFrameStyleSelect").value,
      corner_radius: parseInt(document.getElementById("edCornerRange").value || "0", 10),
      border_style: document.getElementById("edBorderStyleSelect").value,
      shadow_strength: parseInt(document.getElementById("edShadowRange").value || "75", 10),
      viral_frame_preset: document.getElementById("edViralFrameSelect").value || "none",
      frame_top_text: document.getElementById("edFrameTopTextInput").value.trim(),
      frame_bottom_text: document.getElementById("edFrameBotTextInput").value.trim(),
      frame_badge_text: document.getElementById("edFrameBadgeInput").value.trim(),
      frame_bar_color: document.getElementById("edFrameBarColorInput").value || "#C93333",
      frame_accent_color: document.getElementById("edFrameAccentColorInput").value || "#F5D033",
      frame_text_color: document.getElementById("edUseCustomTextColorCheck").checked
        ? document.getElementById("edFrameTextColorInput").value || "#FFFFFF"
        : "",
      frame_border_color: document.getElementById("edFrameBorderColorInput").value || "#F5D033",
      frame_font_family: document.getElementById("edFrameFontSelect").value || "modern_bold",
      frame_bg_style: document.getElementById("edFrameBgStyleSelect").value || "preset_default",
      frame_bar_size_pct: parseInt(document.getElementById("edFrameBarSizeRange").value || "0", 10),
      frame_font_scale_pct: parseInt(document.getElementById("edFrameFontScaleRange").value || "100", 10),
      frame_stroke_px: parseInt(document.getElementById("edFrameStrokeRange").value || "-1", 10),
      frame_border_px: parseInt(document.getElementById("edFrameBorderPxRange").value || "-1", 10),
      scrolling_ticker_text: document.getElementById("edScrollingTickerInput").value.trim(),
      color_preset: document.getElementById("edColorSelect").value,
      brightness: parseInt(document.getElementById("edBrightRange").value || "0", 10) / 100.0,
      contrast: parseInt(document.getElementById("edContrastRange").value || "100", 10) / 100.0,
      saturation: parseInt(document.getElementById("edSatRange").value || "100", 10) / 100.0,
      warmth: parseInt(document.getElementById("edWarmthRange").value || "0", 10),
      sharpness: parseInt(document.getElementById("edSharpRange").value || "0", 10),
      vignette: document.getElementById("edVignetteCheck").checked,
      fade_in_out: document.getElementById("edFadeCheck").checked,
      loudnorm: document.getElementById("edLoudnormCheck").checked,
      strip_orig_vocals: document.getElementById("edStripVocalsCheck").checked,
      anti_copyright_shield: document.getElementById("edAntiCopyrightCheck").checked,
      yt_reup_mode: document.getElementById("edYtReupModeSelect").value || "off",
      yt_bgm_mood: document.getElementById("edYtBgmMoodSelect").value || "suspense_thriller",
      blur_corner_logo: document.getElementById("edBlurCornerSelect").value || "none",
      preserve_subtitles_on_transform: document.getElementById("edPreserveSubCheck").checked,
      viral_progress_bar: document.getElementById("edViralBarCheck").checked,
      custom_srt_text: document.getElementById("edCustomSrtInput").value.trim(),
      sub_theme: document.getElementById("edSubThemeSelect").value || "fb_karaoke_pink",
      sub_animation_mode: document.getElementById("edSubAnimSelect").value || "auto_theme",
      sub_highlight_color: document.getElementById("edSubHighlightColorInput").value || "#FF3DC8",
      sub_uppercase: document.getElementById("edSubUppercaseCheck").checked,
      sub_position_pct: parseInt(document.getElementById("edSubPosRange").value || "14", 10),
      sub_font_size: parseInt(document.getElementById("edSubSizeRange").value || "24", 10),
      erase_regions: state.eraseRegions,
      logo_layers: state.logoLayers.map((l) => ({
        id: l.id,
        logo_path: l.logo_path,
        x: l.x,
        y: l.y,
        scale_pct: l.scale_pct,
        opacity: l.opacity,
        rotate_deg: l.rotate_deg || 0,
        start_sec: l.start_sec || 0,
        end_sec: l.end_sec || 0,
      })),
      brand_text: document.getElementById("edBrandTextInput").value.trim(),
      top_hook_banner: document.getElementById("edTopHookInput").value.trim(),
      bottom_ticker_text: document.getElementById("edBotBannerInput").value.trim(),
      audio_mode: document.getElementById("edAudioModeSelect").value,
      orig_audio_vol: parseInt(document.getElementById("edOrigVolRange").value, 10) / 100.0,
      bgm_vol: parseInt(document.getElementById("edBgmVolRange").value, 10) / 100.0,
      bgm_url: document.getElementById("edBgmUrlInput").value.trim(),
    };

    const fd = new FormData();
    fd.append("options_json", JSON.stringify(opts));
    if (edVideoFileInput.files[0]) fd.append("video_file", edVideoFileInput.files[0]);
    fd.append("vault_video_path", edVaultVideoSelect.value);
    const bgmF = document.getElementById("edBgmFileInput").files[0];
    if (bgmF) fd.append("bgm_file", bgmF);
    fd.append("vault_bgm_path", edVaultAudioSelect.value);
    const bgImgF = document.getElementById("edCustomBgInput").files?.[0];
    if (bgImgF) fd.append("bg_file", bgImgF);

    try {
      const r = await fetch("/api/editor/run", { method: "POST", body: fd });
      const j = await r.json();
      if (!r.ok) throw new Error(parseApiError(j, "Lỗi chỉnh sửa."));

      state.activeEditId = j.edit_id;
      const resBox = document.getElementById("edResultBox");
      resBox.classList.remove("hidden");
      document.getElementById("edDoneActions").classList.add("hidden");
      document.getElementById("edResultVideo").classList.add("hidden");
      document.getElementById("edCancelBtn").classList.remove("hidden");
      document.getElementById("edStatusMsg").textContent = j.message;
      document.getElementById("edProgressPct").textContent = `${j.progress}%`;
      document.getElementById("edProgressFill").style.width = `${j.progress}%`;
      resBox.scrollIntoView({ behavior: "smooth", block: "center" });

      if (state.edPollTimer) clearInterval(state.edPollTimer);
      state.edPollTimer = setInterval(async () => {
        const pr = await fetch(`/api/editor/${j.edit_id}`);
        if (!pr.ok) {
          clearInterval(state.edPollTimer);
          btn.disabled = false;
          return;
        }
        const st = await pr.json();
        document.getElementById("edStatusMsg").textContent = st.message;
        document.getElementById("edProgressPct").textContent = `${st.progress}%`;
        document.getElementById("edProgressFill").style.width = `${st.progress}%`;

        if (st.status === "completed") {
          clearInterval(state.edPollTimer);
          btn.disabled = false;
          document.getElementById("edCancelBtn").classList.add("hidden");
          document.getElementById("edDoneActions").classList.remove("hidden");

          const rv = document.getElementById("edResultVideo");
          rv.src = st.output_url;
          rv.classList.remove("hidden");
          document.getElementById("edDownloadBtn").href = st.download_url;
          document.getElementById("edSaveMacBtn").onclick = (ev) => saveToMacDownloads(st.saved_disk_path, ev.target);
          document.getElementById("edRevealBtn").onclick = () => revealPathInFinder(st.saved_disk_path);

          if (!state.edRenderHistory.length && st.source_video_path) {
            state.edRenderHistory.push({
              label: "Bản gốc ban đầu",
              videoPath: st.source_video_path,
              streamUrl: `/api/storage/stream-abs?path=${encodeURIComponent(st.source_video_path)}`,
              downloadUrl: "",
            });
          }
          state.edRenderHistory.push({
            label: `Bản Xuất #${state.edRenderHistory.length}: ${st.title}`,
            videoPath: st.saved_disk_path,
            streamUrl: st.output_url,
            downloadUrl: st.download_url,
          });
          updateEditorUndoButtons();
          refreshVaultData();
        } else if (st.status === "failed" || st.status === "canceled") {
          clearInterval(state.edPollTimer);
          btn.disabled = false;
          document.getElementById("edCancelBtn").classList.add("hidden");
          document.getElementById("edStatusMsg").textContent = st.status === "canceled" ? st.message : `❌ ${st.error || st.message}`;
        }
      }, 650);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
      btn.disabled = false;
    }
  });

  document.getElementById("edAuditVideoYtBtn").addEventListener("click", async () => {
    const box = document.getElementById("edYtAuditBox");
    box.classList.remove("hidden");
    box.innerHTML = "⏳ Đang kiểm tra điểm an toàn Content-ID & Fair-Use YouTube...";
    try {
      const vp = (await ensureEditorServerVideoPath().catch(() => "")) || edVaultVideoSelect.value || "";
      const ytMode = document.getElementById("edYtReupModeSelect").value || "off";
      const r = await fetch("/api/yt-reup/audit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_path: vp,
          options_preview: {
            yt_reup_mode: ytMode,
            anti_copyright_shield: document.getElementById("edAntiCopyrightCheck").checked || ytMode !== "off",
            viral_frame_preset: document.getElementById("edViralFrameSelect").value || "none",
            output_mode: "dub_and_sub",
          },
        }),
      });
      const d = await r.json();
      box.innerHTML = renderYtAuditHtml(d, true);
    } catch (err) {
      box.textContent = `Lỗi kiểm tra: ${err.message}`;
    }
  });

  document.getElementById("edRunCondenseRecapBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const box = document.getElementById("edYtAuditBox");
    btn.disabled = true;
    const oldLbl = btn.textContent;
    btn.textContent = "⏳ Đang cắt nhịp 3.6s/cảnh & tạo Nhạc AI Độc Bản...";
    box.classList.remove("hidden");
    box.innerHTML = "🎬 Đang rút gọn phim dài thành bản Tóm tắt Highlight Fair-Use (bỏ Intro/Credit hãng phim, cắt 3.6s/cảnh, xoá 100% OST gốc, đóng khung Review 2 màu)...";
    try {
      const vp = await ensureEditorServerVideoPath();
      const targetMin = parseFloat(document.getElementById("edRecapMinutesSelect").value || "4");
      const topTxt = document.getElementById("edFrameTopTextInput").value.trim() || "Tóm Tắt & Phân Tích Phim [Chọn Lọc] Không Thể Rời Mắt";
      const botTxt = document.getElementById("edFrameBotTextInput").value.trim() || "Review Phim: [Bản Bình Luận Fair-Use] (HD)";
      const r = await fetch("/api/yt-reup/condense-recap", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_path: vp,
          target_minutes: targetMin,
          clip_len_sec: 3.6,
          bgm_mood: document.getElementById("edYtBgmMoodSelect").value || "suspense_thriller",
          frame_top_text: topTxt,
          frame_bottom_text: botTxt,
          blur_bottom_hardsub: true,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không thể rút gọn video."));
      ensureOptionInSelect(edVaultVideoSelect, d.saved_path, d.name, d.stream_url);
      loadEditorPreviewFromStream(d.stream_url, d.saved_path, d.name);
      refreshVaultData();
      box.innerHTML = `<div style="color:#6ee7b7;font-weight:700;">✅ Đã xuất xong Bản Tóm Tắt Fair-Use: ${escapeHtml(d.name)}</div>
        <div style="color:#cbd5e1;margin-top:4px;">• Đã rút gọn từ <b>${Math.round(d.orig_duration_sec / 60)} phút</b> xuống <b>${d.recap_duration_sec}s</b> (${d.clip_count} cảnh × ${d.clip_len_sec}s/cảnh, loại bỏ ${d.compression_pct}% cảnh thừa + xoá 100% OST gốc + Nhạc nền AI Độc Bản). Bạn có thể bấm <b>🎬 Lồng Giọng Mới & Sub Mới</b> để thu lời bình!</div>`;
      showAppToast(`✅ Đã tạo bản Tóm tắt Fair-Use (${d.clip_count} cảnh × 3.6s, 0% OST gốc)!`);
    } catch (err) {
      box.innerHTML = `<span style="color:#fca5a5;">❌ ${escapeHtml(err.message)}</span>`;
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = oldLbl;
    }
  });

  // ===========================================================================
  // ROOM 5: AI CREATOR HUB (STORY, VEO 3, MUSE, KLING, DANCER, MC, PROMPT FORM)
  // ===========================================================================
  function switchCreatorTab(ctab, recordNav = true) {
    if (recordNav && ctab !== state.currentCreatorTab) pushNavHistory();
    state.currentCreatorTab = ctab;
    document.getElementById("ws-creator").dataset.tab = ctab;
    document.querySelectorAll("[data-ctab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.ctab === ctab);
      b.setAttribute("aria-pressed", String(b.dataset.ctab === ctab));
    });
    document.querySelectorAll(".ctab-pane").forEach((p) => p.classList.toggle("hidden", p.id !== ctab));
  }

  document.querySelectorAll("[data-ctab]").forEach((btn) => {
    btn.addEventListener("click", () => switchCreatorTab(btn.dataset.ctab, true));
  });

  document.getElementById("aiBackTopBtn").addEventListener("click", () => {
    document.getElementById("ws-creator").scrollIntoView({ behavior: "smooth", block: "start" });
  });

  const storyEngine = document.getElementById("storyVideoEngineSelect");
  const storyProvider = document.getElementById("creatorProviderSelect");
  const storyKey = document.getElementById("creatorCloudKeyInput");
  const storyEndpoint = document.getElementById("creatorEndpointInput");
  // The four legacy creators share the same project, OAuth field and paid
  // confirmation as the queue. Do not copy credentials into saved settings.
  for (const [id, mode] of [
    ["storyVideoEngineSelect", "veo3"], ["danceMotionModeSelect", "veo3_dance"],
    ["cookMotionEngineSelect", "veo3"], ["mcCloudModeSelect", "veo3_talk"],
  ]) {
    const select = document.getElementById(id);
    const setup = select.closest?.(".form-group")?.querySelector(".veo-setup");
    const refresh = () => setup?.classList.toggle("hidden", select.value !== mode);
    select.addEventListener("change", refresh);
    refresh();
  }

  function legacyVeo(count, duration, ratio, sendsImage = true) {
    const panel = document.getElementById("c-muse");
    if (!panel?.veoOptions) throw new Error("Chưa tải được cài đặt Veo 3.1. Hãy tải lại trang.");
    const options = panel.veoOptions({count, duration, ratio, sendsImage});
    if (!options) return null;
    return {veo_project: options.veo_project, veo_token: options.veo_token, veo_model: options.model};
  }

  function syncStoryProvider() {
    const engine = storyEngine.value;
    const provider = engine === "muse_cloud" ? storyProvider.value : "fal";
    document.getElementById("storyCloudPanel").classList.toggle("hidden", engine === "free_cinema" || engine === "veo3");
    document.getElementById("creatorLegacyCloudFields").classList.toggle("hidden", engine === "veo3");
    document.getElementById("creatorProviderGroup").classList.toggle("hidden", engine !== "muse_cloud");
    const name = provider === "replicate" ? "Replicate" : "Fal.ai";
    document.getElementById("creatorCloudKeyLabel").textContent = `Khóa API ${name}`;
    storyKey.value = "";
    storyEndpoint.value = "";
    storyEndpoint.placeholder = provider === "replicate" ? "Bắt buộc nhập chủ sở hữu/tên mô hình" : "Để trống để dùng mô hình mặc định";
  }
  storyEngine.addEventListener("change", syncStoryProvider);
  storyProvider.addEventListener("change", syncStoryProvider);
  syncStoryProvider();

  function storyCredentials(count) {
    if (storyEngine.value === "free_cinema") return {};
    if (storyEngine.value === "veo3") {
      return legacyVeo(count, 8, document.getElementById("storyAspectSelect").value, count > 1);
    }
    const key = storyKey.value.trim();
    const endpoint = storyEndpoint.value.trim();
    if (!key) throw new Error("Vui lòng nhập khóa API của công cụ tạo video đã chọn.");
    const provider = storyEngine.value === "muse_cloud" ? storyProvider.value : "fal";
    if (provider === "replicate" && !/^[\w.-]+\/[\w.-]+$/.test(endpoint)) {
      throw new Error("Nhập mô hình Replicate theo dạng chủ sở hữu/tên mô hình.");
    }
    return { muse_provider: provider, muse_api_key: key, muse_model_endpoint: endpoint || null };
  }

  document.getElementById("danceDurRange").addEventListener("input", (e) => {
    document.getElementById("danceDurLabel").textContent = `${e.target.value}s`;
  });

  const sceneCountRange = document.getElementById("sceneCountSelect");
  const batchClipCountLbl = document.getElementById("batchClipCountLbl");
  sceneCountRange.addEventListener("input", () => {
    batchClipCountLbl.textContent = `${sceneCountRange.value} cảnh`;
  });

  const hyperDurRange = document.getElementById("hyperDurRange");
  const hyperDurLbl = document.getElementById("hyperDurLbl");
  hyperDurRange.addEventListener("input", () => {
    hyperDurLbl.textContent = `${hyperDurRange.value}s`;
  });

  document.getElementById("genHyperThousandScenesBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Đang tạo loạt cảnh ngắn…";
    try {
      const charParts = [
        document.getElementById("storyCharInput").value.trim(),
        document.getElementById("storyOutfitInput").value.trim(),
      ].filter(Boolean);
      const r = await fetch("/api/creator/hypercut-plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          domain: document.getElementById("hyperDomainSelect").value || "cooking",
          cut_cadence: document.getElementById("hyperCadenceSelect").value || "rapid_1_0s",
          duration_seconds: parseFloat(hyperDurRange.value || "30"),
          character_desc: charParts.join(", "),
          topic_vi: document.getElementById("storyIdeaInput").value.trim(),
          seed: Math.floor(2000 + Math.random() * 90000),
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không thể sinh kịch bản siêu dựng 1 giây."));
      state.aiScenes = d.scenes || [];
      document.getElementById("characterBibleInput").value = d.character_bible || "";
      document.getElementById("storyAspectSelect").value = "9:16";
      const banner = document.getElementById("memoryMatchBanner");
      banner.textContent = `⚡ Đã rút ${d.shot_count} cảnh cắt nhanh (${d.avg_shot_seconds}s/cảnh • 60fps 3D Parallax) từ Kho ${d.total_library_combinations.toLocaleString("vi-VN")}+ tổ hợp cảnh người thật! Bấm nút 🎬 Dựng Phim bên dưới để xuất ngay!`;
      banner.classList.remove("hidden");
      const clipCards = state.aiScenes.map((sc, idx) => ({
        clip_title: `Cảnh #${idx + 1} (${sc.duration_hint}s) • ${sc.title}`,
        speaker_role: "60fps Real-Human",
        narration: sc.narration || "",
        veo3_prompt: sc.veo3_prompt,
        entry_bridge: idx === 0 ? "Mở đầu góc rộng thực tế" : `Cắt nhanh 50ms whip-cut từ Cảnh #${idx}`,
        exit_bridge: `Chuyển góc sang Cảnh #${idx + 2}`,
      }));
      state.lastBatchClips = clipCards;
      state.activeProfileId = null;
      renderSceneCardsFromClips(clipCards);
      showAppToast(`⚡ Đã sinh ${d.shot_count} cảnh chuyển liên tục mỗi ~${d.avg_shot_seconds}s từ Kho 7.000+ cảnh người thật!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  async function loadMemoryProfiles() {
    const r = await fetch("/api/memory/profiles");
    if (!r.ok) return;
    const profiles = await r.json();
    const sel = document.getElementById("memoryProfileSelect");
    const prev = sel.value;
    sel.innerHTML = `<option value="">-- Tự động dò tìm từ Lịch sử --</option>`;
    profiles.forEach((p) => {
      const o = document.createElement("option");
      o.value = p.profile_id;
      o.textContent = `${p.name} (Đã lưu ${p.episodes.length} tập • Seed ${p.face_seed})`;
      if (p.profile_id === prev) o.selected = true;
      sel.appendChild(o);
    });

    const grid = document.getElementById("savedMemoryProfilesGrid");
    if (!profiles.length) {
      grid.innerHTML = `<p class="empty-text">Chưa có hồ sơ lịch sử nào. Hãy bấm Tạo Hàng Loạt Prompt ở trên để lưu Vũ trụ đầu tiên!</p>`;
      return;
    }
    grid.innerHTML = "";
    profiles.forEach((p) => {
      const card = document.createElement("div");
      card.className = "dl-card";
      const epTitles = (p.episodes || []).slice(-3).map((ep) => `• Tập ${ep.episode_num}: ${escapeHtml(ep.title)} (${ep.clip_count} cảnh)`).join("<br/>");
      card.innerHTML = `
        <div class="dl-card-top">
          <span class="dl-plat-tag">Seed #${p.face_seed}</span>
          <span class="dl-res-tag">${p.episodes.length} tập đã lưu</span>
        </div>
        <div class="dl-title"></div>
        <div class="small-note" style="color:#94a3b8;">${epTitles || "Mới khởi tạo"}</div>
        <div class="dl-btn-row">
          <button type="button" class="btn-send-tr mem-next-ep">➕ Làm Tập ${p.episodes.length + 1} Nối Tiếp</button>
          <button type="button" class="btn-ghost-sm mem-new-topic">🔄 Dùng Nhân Vật Này Làm Chủ Đề Khác</button>
          <button type="button" class="btn-del-vid mem-del">🗑️ Xoá</button>
        </div>
      `;
      card.querySelector(".dl-title").textContent = p.name;
      card.querySelector(".mem-del").addEventListener("click", async () => {
        await removeHistoryItem(`/api/memory/profiles/${encodeURIComponent(p.profile_id)}`, card.querySelector(".mem-del"), loadMemoryProfiles);
      });
      card.querySelector(".mem-next-ep").addEventListener("click", () => {
        document.getElementById("memoryModeSelect").value = "continue_story";
        sel.value = p.profile_id;
        const ideaEl = document.getElementById("storyIdeaInput");
        ideaEl.value = `Làm tiếp Tập ${p.episodes.length + 1} nối tiếp từ ${p.name}: nhân vật khám phá thử thách bất ngờ mới`;
        ideaEl.focus();
        generateCreatorPrompts();
      });
      card.querySelector(".mem-new-topic").addEventListener("click", () => {
        document.getElementById("memoryModeSelect").value = "reuse_character_new_topic";
        sel.value = p.profile_id;
        const ideaEl = document.getElementById("storyIdeaInput");
        ideaEl.value = "";
        ideaEl.placeholder = `Nhập chủ đề hoàn toàn mới cho nhân vật của '${p.name}'...`;
        ideaEl.focus();
      });
      grid.appendChild(card);
    });
  }
  document.getElementById("refreshMemoryBtn").addEventListener("click", loadMemoryProfiles);

  function renderSceneCardsFromClips(clips) {
    const box = document.getElementById("scenesContainer");
    box.innerHTML = "";
    clips.forEach((cl, idx) => {
      const card = document.createElement("div");
      card.className = "dl-card";
      card.innerHTML = `
        <div class="dl-card-top">
          <span class="dl-plat-tag">${escapeHtml(cl.clip_title)}</span>
          <button type="button" class="btn-ghost-sm cp-one">📋 Copy Prompt</button>
        </div>
        <div class="small-note" style="color:#38bdf8;">🔗 Khớp đầu cảnh: ${escapeHtml(cl.entry_bridge)}</div>
        <label class="small-note">Lời dẫn / Thoại (${escapeHtml(cl.speaker_role)}):</label>
        <textarea rows="2" class="ai-sc-narr" data-idx="${idx}"></textarea>
        <label class="small-note">Prompt tạo video</label>
        <textarea rows="3" class="ai-sc-veo" data-idx="${idx}"></textarea>
        <div class="small-note" style="color:#34d399;">➡️ Khớp sang cảnh sau: ${escapeHtml(cl.exit_bridge)}</div>
      `;
      card.querySelector(".ai-sc-narr").value = cl.narration;
      card.querySelector(".ai-sc-veo").value = cl.veo3_prompt;
      card.querySelector(".cp-one").addEventListener("click", async (ev) => {
        await navigator.clipboard.writeText(card.querySelector(".ai-sc-veo").value);
        ev.target.textContent = "✓ Đã Copy";
        setTimeout(() => (ev.target.textContent = "📋 Copy Prompt"), 1200);
      });
      box.appendChild(card);
    });
  }

  // Reuse the complete editable storyboard without another generation call.
  document.addEventListener("novacut:storyboard", ({ detail: draft }) => {
    const { brief, shots } = draft;
    state.activeProfileId = null;
    state.lastBatchClips = shots.map(shot => ({
      clip_title: `Cảnh ${shot.index} · ${shot.title}`,
      speaker_role: "narrator", narration: shot.narration,
      veo3_prompt: shot.prompt, muse_prompt: shot.prompt, kling_prompt: shot.prompt,
      entry_bridge: shot.start, exit_bridge: shot.end,
    }));
    state.aiScenes = shots.map(shot => ({
      scene_number: shot.index, title: shot.title, speaker_role: "narrator",
      narration: shot.narration, veo3_prompt: shot.prompt, muse_prompt: shot.prompt,
      duration_hint: brief.duration, camera_motion: "zoom_in",
    }));
    document.getElementById("storyIdeaInput").value = brief.idea;
    document.getElementById("memoryProfileSelect").value = "";
    document.getElementById("storyCharInput").value = brief.character;
    document.getElementById("storyOutfitInput").value = "";
    document.getElementById("characterBibleInput").value = [brief.character, brief.setting, brief.style].filter(Boolean).join(" · ");
    document.getElementById("storyAspectSelect").value = brief.ratio;
    document.getElementById("storyLangSelect").value = "vi";
    sceneCountRange.value = String(brief.count);
    batchClipCountLbl.textContent = `${brief.count} cảnh`;
    const banner = document.getElementById("memoryMatchBanner");
    banner.textContent = `Đã nhập ${brief.count} cảnh từ “${draft.title}”. Chọn cách dựng và giọng đọc bên dưới.`;
    banner.classList.remove("hidden");
    renderSceneCardsFromClips(state.lastBatchClips);
    switchCreatorTab("c-story");
    banner.scrollIntoView({block:"center"});
  });

  async function generateCreatorPrompts() {
    const btn = document.getElementById("generatePromptsBtn");
    btn.disabled = true;
    const origTxt = btn.textContent;
    btn.textContent = "⏳ AI đang khóa DNA nhân vật, đối chiếu Lịch sử & tạo hàng loạt Prompt liền mạch...";
    try {
      const selProf = document.getElementById("memoryProfileSelect").value || null;
      const r = await fetch("/api/memory/batch-generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          idea: document.getElementById("storyIdeaInput").value.trim(),
          clip_count: parseInt(sceneCountRange.value, 10),
          memory_mode: document.getElementById("memoryModeSelect").value,
          profile_id: selProf,
          character_desc: document.getElementById("storyCharInput").value.trim(),
          outfit_desc: document.getElementById("storyOutfitInput").value.trim(),
          narration_lang: document.getElementById("storyLangSelect").value,
          voice_id: document.getElementById("storyVoiceSelect").value || "vi-VN-HoaiMyNeural",
          dialogue_mode: true,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Lỗi tạo hàng loạt prompt."));

      state.activeProfileId = d.profile.profile_id;
      state.lastBatchClips = d.clips || [];
      state.aiScenes = d.scenes_for_render || [];

      document.getElementById("characterBibleInput").value =
        `${d.profile.immutable_character_dna} | ${d.profile.immutable_outfit_dna} | Seed:${d.profile.face_seed}`;

      const banner = document.getElementById("memoryMatchBanner");
      banner.textContent = `🧠 ${d.match_reason}`;
      banner.classList.remove("hidden");

      renderSceneCardsFromClips(state.lastBatchClips);
      await loadMemoryProfiles();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = origTxt;
    }
  }
  document.getElementById("generatePromptsBtn").addEventListener("click", generateCreatorPrompts);

  document.getElementById("copyAllBatchPromptsBtn").addEventListener("click", async (e) => {
    const allPrompts = Array.from(document.querySelectorAll(".ai-sc-veo"))
      .map((el, i) => `=== VIDEO #${i + 1} ===\n${el.value}`)
      .join("\n\n");
    if (!allPrompts) return;
    await navigator.clipboard.writeText(allPrompts);
    e.target.textContent = "✓ Đã Copy Trọn Bộ!";
    setTimeout(() => (e.target.textContent = "Sao chép tất cả"), 1500);
  });

  document.getElementById("downloadBatchTxtBtn").addEventListener("click", () => {
    const lines = [
      `=== BỘ PROMPT HÀNG LOẠT LIỀN MẠCH NOVACUT AI STUDIO ===`,
      `DNA Khóa Cứng: ${document.getElementById("characterBibleInput").value}`,
      ``,
    ];
    state.lastBatchClips.forEach((cl, i) => {
      const veoVal = document.querySelector(`.ai-sc-veo[data-idx='${i}']`)?.value || cl.veo3_prompt;
      const narVal = document.querySelector(`.ai-sc-narr[data-idx='${i}']`)?.value || cl.narration;
      lines.push(`--- ${cl.clip_title} ---`);
      lines.push(`Lời thoại: ${narVal}`);
      lines.push(`Entry Match-Cut: ${cl.entry_bridge}`);
      lines.push(`Exit Match-Cut : ${cl.exit_bridge}`);
      lines.push(`Veo 3 Prompt   : ${veoVal}`);
      lines.push(`Muse Prompt    : ${veoVal !== cl.veo3_prompt ? veoVal : cl.muse_prompt || veoVal}`);
      lines.push(`Kling Prompt   : ${veoVal !== cl.veo3_prompt ? veoVal : cl.kling_prompt || veoVal}`);
      lines.push(``);
    });
    const blob = new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "bo-prompt-hang-loat-lien-mach.txt";
    a.click();
  });

  function lockDressedModelFromJob(j) {
    if (!j || !j.dressed_model_path) return;
    state.precomputedTryOnModelPath = j.dressed_model_path;
    if (j.preview_images?.length) {
      document.getElementById("tryOnPreviewImg").src = j.preview_images[0];
    }
    document.getElementById("tryOnPreviewBadge").textContent =
      "✅ Đã khóa nguyên Người Mẫu & Bộ Đồ vừa nhảy — Chỉ cần đổi Link Nhạc bên dưới để làm tiếp bài mới!";
    document.getElementById("tryOnPreviewBox").classList.remove("hidden");
    document.getElementById("clearPrecomputedModelBtn").classList.remove("hidden");
    switchCreatorTab("c-dance", false);
    const urlInp = document.getElementById("danceMusicUrlInput");
    urlInp.focus();
    urlInp.select();
    showAppToast("🎵 Đã khóa nguyên Người mẫu & Bộ đồ! Hãy dán Link nhạc TikTok mới rồi bấm Tạo Video!");
  }

  function renderCompletedAiJob(j, shouldScroll = false) {
    const panel = document.getElementById("aiCreatorResultCard");
    panel.classList.remove("hidden");
    document.getElementById("aiJobTitle").textContent = j.title || "Video AI Đã Hoàn Tất";
    document.getElementById("aiJobMsg").textContent = j.message || "✅ Đã hoàn tất";
    document.getElementById("aiJobPct").textContent = `${j.progress ?? 100}%`;
    document.getElementById("aiJobFill").style.width = `${j.progress ?? 100}%`;
    document.getElementById("aiCompletedArea").classList.remove("hidden");

    const motEl = document.getElementById("aiMotionStatusBanner");
    if (j.kind === "dance" || j.kind === "cooking") {
      motEl.classList.remove("hidden");
      if (j.motion_warning) {
        motEl.style.background = "rgba(245,158,11,0.14)";
        motEl.style.border = "1px solid rgba(245,158,11,0.55)";
        motEl.style.color = "#fde68a";
        motEl.innerHTML = `${escapeHtml(j.motion_warning)} <button type="button" class="btn-ghost-sm" id="jumpGpuTokenBtn" style="margin-left:6px;border-color:#38bdf8;color:#7dd3fc;">🔑 Dán Token GPU Ngay</button>`;
        const jb = document.getElementById("jumpGpuTokenBtn");
        if (jb) {
          jb.onclick = () => {
            switchCreatorTab("c-dance", false);
            const det = document.getElementById("danceGpuTokensPanel");
            if (det) {
              det.open = true;
              det.scrollIntoView({ behavior: "smooth", block: "center" });
            }
          };
        }
      } else {
        motEl.style.background = "rgba(16,185,129,0.14)";
        motEl.style.border = "1px solid rgba(16,185,129,0.50)";
        motEl.style.color = "#6ee7b7";
        motEl.textContent = `✅ Chuyển Động Người Thật 3D 100%${j.motion_engine_used ? ` — Động cơ: ${j.motion_engine_used}` : ""}`;
      }
    } else {
      motEl.classList.add("hidden");
    }

    if (j.output_video_url) {
      document.getElementById("aiResVideo").src = j.output_video_url;
    }
    document.getElementById("aiDlMp4").href = `/api/creator/jobs/${j.job_id}/media/output.mp4?download=true`;
    const srtBtn = document.getElementById("aiDlSrt");
    if (j.srt_url) {
      srtBtn.href = j.srt_url;
      srtBtn.classList.remove("hidden");
    } else {
      srtBtn.classList.add("hidden");
    }
    const thBtn = document.getElementById("aiDlThumb");
    if (j.thumbnail_url) {
      thBtn.href = `/api/creator/jobs/${j.job_id}/media/thumbnail.jpg?download=true`;
      thBtn.classList.remove("hidden");
    } else {
      thBtn.classList.add("hidden");
    }
    document.getElementById("aiRevealBtn").onclick = () => revealPathInFinder(j.saved_disk_path);
    document.getElementById("aiSaveMacBtn").onclick = (ev) => saveToMacDownloads(j.saved_disk_path, ev.target);
    document.getElementById("aiSendToEditorBtn").onclick = () => {
      if (j.saved_disk_path) {
        const stUrl = `/api/storage/stream-abs?path=${encodeURIComponent(j.saved_disk_path)}`;
        sendVideoToEditor(j.saved_disk_path, stUrl, j.saved_disk_path.split(/[\\/]/).pop());
      } else {
        showAppToast("Chưa tìm thấy đường dẫn tệp video trên ổ đĩa.", true);
      }
    };
    const sendSplicerBtn = document.getElementById("aiSendToSplicerBtn");
    if (sendSplicerBtn) {
      sendSplicerBtn.onclick = () => {
        if (!j.saved_disk_path) return showAppToast("Chưa có tệp video để đưa sang Phòng 4.", true);
        sendVideoToSplicer(j.saved_disk_path);
      };
    }
    const sendCapcutBtn = document.getElementById("aiSendToCapcutBtn");
    if (sendCapcutBtn) {
      sendCapcutBtn.onclick = (ev) => {
        if (!j.saved_disk_path) return showAppToast("Chưa có tệp video để đẩy vào CapCut.", true);
        quickExportToCapcut(
          {
            video_path: j.saved_disk_path,
            draft_title: (j.title || "NovaCut_AI_Video").slice(0, 56),
            use_clean_source_video: false,
            open_capcut_after: true,
          },
          ev.currentTarget
        );
      };
    }
    const sendLivePubBtn = document.getElementById("aiSendToLivePubBtn");
    if (sendLivePubBtn) {
      sendLivePubBtn.onclick = async () => {
        if (!j.saved_disk_path) return showAppToast("Chưa có tệp video để đưa sang Phòng 7.", true);
        await refreshVaultData();
        switchWorkspace("livepub", true);
        if (typeof switchLiveSourceMode === "function") switchLiveSourceMode("playlist_files");
        setTimeout(() => {
          if (liveVideosSelect) {
            Array.from(liveVideosSelect.options).forEach((o) => (o.selected = o.value === j.saved_disk_path));
          }
          if (pubVideoSelect) pubVideoSelect.value = j.saved_disk_path;
          showAppToast("📡 Đã nạp Video AI sang Phòng 7 (Live 24/7 & Đăng Kênh / Telegram)!");
        }, 120);
      };
    }
    const againBtn = document.getElementById("aiDanceAnotherSongBtn");
    const toCookBtn = document.getElementById("aiSendModelToCookingBtn");
    if (j.kind === "dance" && j.dressed_model_path) {
      againBtn.classList.remove("hidden");
      againBtn.onclick = () => lockDressedModelFromJob(j);
      toCookBtn.classList.remove("hidden");
      toCookBtn.onclick = () => {
        const previewUrl = (j.preview_images && j.preview_images[0]) || j.thumbnail_url || "";
        bridgeFashionModelToCooking({
          modelPath: j.dressed_model_path,
          previewUrl,
          label: j.title || "Người mẫu KOC từ video nhảy",
        });
      };
    } else {
      againBtn.classList.add("hidden");
      toCookBtn.classList.add("hidden");
    }

    const capBox = document.getElementById("aiShopCaptionBox");
    if ((j.kind === "dance" || j.kind === "cooking") && j.shop_caption_pack) {
      const pack = j.shop_caption_pack;
      document.getElementById("aiShopCaptionTitle").textContent =
        j.kind === "cooking"
          ? "🍳 Bộ Caption & Hashtag Đăng Facebook Reels / TikTok Vlog Nấu Ăn (Chuẩn Kim Anh):"
          : "🛒 Bộ Caption & Hashtag Đăng Bán Quần Áo TikTok Shop / Affiliate:";
      const caps = (pack.captions || []).map((c, idx) => `[Mẫu ${idx + 1}] ${c}`).join("\n\n");
      const tags = pack.hashtags || "";
      document.getElementById("aiShopCaptionText").value = `${caps}\n\n${tags}`.trim();
      document.getElementById("aiShopCartTip").textContent = pack.cart_audio_tip || pack.shop_cart_audio_tip || "";
      capBox.classList.remove("hidden");
    } else {
      capBox.classList.add("hidden");
    }

    document.getElementById("aiGallery").innerHTML = (j.preview_images || [])
      .map((u) => `<img src="${u}" style="width:100%;border-radius:10px;" />`)
      .join("");
    if (shouldScroll) {
      panel.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  document.getElementById("copyShopCaptionBtn").addEventListener("click", async () => {
    const txt = document.getElementById("aiShopCaptionText").value.trim();
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      showAppToast("📋 Đã copy trọn bộ Caption & Hashtag bán quần áo TikTok Shop!");
    } catch (_) {
      document.getElementById("aiShopCaptionText").select();
      document.execCommand("copy");
      showAppToast("📋 Đã copy Caption & Hashtag!");
    }
  });

  async function loadAiCreatorHistory() {
    const listEl = document.getElementById("aiCreatorHistoryList");
    if (!listEl) return;
    try {
      const r = await fetch("/api/creator/jobs");
      if (!r.ok) return;
      const jobs = await r.json();
      if (!Array.isArray(jobs) || !jobs.length) {
        listEl.innerHTML = `<div class="small-note" style="color:#94a3b8;">Chưa có video AI nào trong lịch sử. Hãy chọn 1 mẫu ở trên và bấm Tạo Video để bắt đầu!</div>`;
        return;
      }
      listEl.innerHTML = jobs
        .slice(0, 18)
        .map((j) => {
          const kindBadge =
            j.kind === "dance"
              ? "🛍️💃 Mẫu Nhảy Bán Đồ"
              : j.kind === "cooking"
              ? "🍳 Vlog Nấu Ăn Dài"
              : j.kind === "mc"
              ? "🎤 Nữ MC AI"
              : "🎬 Phim AI";
          const bpmBadge = j.bpm_detected ? ` • ${j.bpm_detected} BPM` : "";
          const stColor = j.status === "completed" ? "#34d399" : j.status === "failed" ? "#f87171" : "#38bdf8";
          const vidHtml =
            j.status === "completed" && j.output_video_url
              ? `<video data-lazy-vid="1" preload="none" controls playsinline src="${escapeHtml(j.output_video_url)}" style="width:100%;max-height:240px;border-radius:9px;background:#000;"></video>`
              : `<div class="small-note" style="color:${stColor};">${escapeHtml(j.message || j.error || j.status)}</div>`;
          const reuseBtn =
            j.status === "completed" && j.kind === "dance" && j.dressed_model_path
              ? `<button type="button" class="btn-ghost-sm ai-hist-reuse-btn" data-jid="${escapeHtml(j.job_id)}" style="border-color:#facc15;color:#fef08a;">🎵 Đổi Nhạc Nhảy Tiếp</button>
                 <button type="button" class="btn-ghost-sm ai-hist-cook-btn" data-jid="${escapeHtml(j.job_id)}" style="border-color:#34d399;color:#6ee7b7;">🍳 Quay Vlog Nấu Ăn</button>`
              : "";
          const openBtn =
            j.status === "completed"
              ? `<button type="button" class="btn-ghost-sm ai-hist-open-btn" data-jid="${escapeHtml(j.job_id)}" style="border-color:#38bdf8;color:#7dd3fc;">▶️ Mở &amp; Caption</button>
                 <a class="btn-ghost-sm" href="/api/creator/jobs/${encodeURIComponent(j.job_id)}/media/output.mp4?download=true" download style="text-decoration:none;">⬇️ MP4</a>`
              : "";
          return `<div class="dl-card">
            <div class="dl-card-top">
              <span class="dl-plat-tag" style="color:#fda4af;">${kindBadge}${bpmBadge}</span>
              <span style="font-size:11.5px;color:${stColor};font-weight:700;">${j.status === "completed" ? "✅ Hoàn tất" : j.status === "failed" ? "❌ Lỗi" : `⏳ ${j.progress}%`}</span>
            </div>
            <strong style="font-size:13.5px;color:#f8fafc;">${escapeHtml(j.title || j.job_id)}</strong>
            ${vidHtml}
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${openBtn}
              ${reuseBtn}
              <button type="button" class="btn-ghost-sm ai-hist-del-btn" data-jid="${escapeHtml(j.job_id)}" style="color:#fca5a5;">🗑️ Xoá</button>
            </div>
          </div>`;
        })
        .join("");
      observeLazyVideos(listEl);

      const jobMap = new Map(jobs.map((it) => [it.job_id, it]));
      listEl.querySelectorAll(".ai-hist-open-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const item = jobMap.get(b.dataset.jid);
          if (item) renderCompletedAiJob(item, true);
        });
      });
      listEl.querySelectorAll(".ai-hist-reuse-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const item = jobMap.get(b.dataset.jid);
          if (item) lockDressedModelFromJob(item);
        });
      });
      listEl.querySelectorAll(".ai-hist-cook-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const item = jobMap.get(b.dataset.jid);
          if (item) {
            bridgeFashionModelToCooking({
              modelPath: item.dressed_model_path || "",
              previewUrl: (item.preview_images && item.preview_images[0]) || item.thumbnail_url || "",
              label: item.title || "Người mẫu KOC",
            });
          }
        });
      });
      listEl.querySelectorAll(".ai-hist-del-btn").forEach((b) => {
        b.addEventListener("click", async () => {
          const jid = b.dataset.jid;
          const ok = await openCustomConfirmModal(
            "🗑️ Xoá mục lịch sử AI này?",
            "Tệp video đã lưu trong thư mục Output_Files trên máy vẫn được giữ nguyên an toàn.",
            "🗑️ Xoá khỏi lịch sử"
          );
          if (!ok) return;
          await removeHistoryItem(`/api/creator/jobs/${encodeURIComponent(jid)}`, b, loadAiCreatorHistory);
        });
      });
    } catch (_) {}
  }

  document.getElementById("refreshAiHistoryBtn").addEventListener("click", () => loadAiCreatorHistory());

  let _activeAiWatchTimer = null;
  function watchAiJob(jobId) {
    if (_activeAiWatchTimer) {
      clearInterval(_activeAiWatchTimer);
      _activeAiWatchTimer = null;
    }
    const panel = document.getElementById("aiCreatorResultCard");
    panel.classList.remove("hidden");
    document.getElementById("aiCompletedArea").classList.add("hidden");
    panel.scrollIntoView({ behavior: "smooth", block: "center" });
    const startedMs = performance.now();

    _activeAiWatchTimer = setInterval(async () => {
      try {
        const r = await fetch(`/api/creator/jobs/${jobId}`, { cache: "no-store" });
        if (!r.ok) return;
        const j = await r.json();
        const elapsedSec = ((performance.now() - startedMs) / 1000).toFixed(1);
        document.getElementById("aiJobTitle").textContent = j.title;
        document.getElementById("aiJobMsg").textContent =
          j.status === "completed"
            ? `${j.message} (⚡ Hoàn tất sau ${elapsedSec}s)`
            : `${j.message} • ⏱️ ${elapsedSec}s`;
        document.getElementById("aiJobPct").textContent = `${j.progress}%`;
        document.getElementById("aiJobFill").style.width = `${j.progress}%`;

        if (j.status === "completed") {
          clearInterval(_activeAiWatchTimer);
          _activeAiWatchTimer = null;
          renderCompletedAiJob(j, false);
          refreshVaultData();
          loadAiCreatorHistory();
        } else if (j.status === "failed") {
          clearInterval(_activeAiWatchTimer);
          _activeAiWatchTimer = null;
          document.getElementById("aiJobMsg").textContent = `❌ ${j.error || j.message}`;
          loadAiCreatorHistory();
        }
      } catch (_) {}
    }, 650);
  }

  document.getElementById("createStoryMovieBtn").addEventListener("click", async (ev) => {
    const button = ev.currentTarget;
    button.disabled = true;
    try {
      if (!state.aiScenes.length) await generateCreatorPrompts();
      if (!state.aiScenes.length) return;
      const box = document.getElementById("scenesContainer");
      const scenes = state.aiScenes.map((sc, idx) => {
        const prompt = box.querySelector(`.ai-sc-veo[data-idx='${idx}']`)?.value.trim() || sc.veo3_prompt;
        return {
          ...sc,
          narration: box.querySelector(`.ai-sc-narr[data-idx='${idx}']`)?.value.trim() ?? sc.narration,
          veo3_prompt: prompt,
          muse_prompt: prompt === sc.veo3_prompt ? sc.muse_prompt || prompt : prompt,
        };
      });
      const credentials = storyCredentials(scenes.length);
      if (!credentials) return;
      const job = await checkedRequest("/api/creator/story", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          story_title: (document.getElementById("storyIdeaInput").value.trim() || "Phim AI").slice(0, 50),
          profile_id: state.activeProfileId,
          character_bible: document.getElementById("characterBibleInput").value.trim(),
          scenes,
          video_engine: storyEngine.value,
          aspect_ratio: document.getElementById("storyAspectSelect").value,
          voice_id: document.getElementById("storyVoiceSelect").value,
          narration_lang: document.getElementById("storyLangSelect").value,
          color_grade: document.getElementById("storyColorGradeSelect").value,
          transition: document.getElementById("storyTransitionSelect").value,
          ...credentials,
        }),
      });
      watchAiJob(job.job_id);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      button.disabled = false;
    }
  });

  // ===========================================================================
  // TIKTOK SHOP REALISTIC FASHION MODEL TRY-ON & DANCE-TO-MUSIC STUDIO
  // ===========================================================================
  function updateRealHumanPresetPreview(presetId) {
    const pid = presetId || document.getElementById("dancerPresetSelect").value || "tt_shop_hallway_camisole";
    const imgEl = document.getElementById("realHumanPresetImg");
    const pf = document.getElementById("dancerPhotoInput")?.files?.[0];
    if (pf) {
      imgEl.src = URL.createObjectURL(pf);
      document.getElementById("realHumanPresetBadge").textContent = `📷 Đang dùng Ảnh Người Thật từ máy của bạn: ${pf.name}`;
      return;
    }
    imgEl.src = `/api/creator/realistic-model-preview/${encodeURIComponent(pid)}?v=${Date.now()}`;
    document.getElementById("realHumanPresetBadge").textContent =
      "📷 Người Mẫu Người Thật 100% (Chuẩn Quay Điện Thoại • Không Da Nhựa AI • Không Xoá Phông Ảo)";
  }

  function invalidateLockedTryOnModel() {
    if (!state.precomputedTryOnModelPath) return;
    state.precomputedTryOnModelPath = "";
    document.getElementById("tryOnPreviewBox")?.classList.add("hidden");
    document.getElementById("clearPrecomputedModelBtn")?.classList.add("hidden");
  }

  document.querySelectorAll(".tt-ref-dance-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tt-ref-dance-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const presetId = btn.dataset.ttpreset || "tt_shop_hallway_camisole";
      const styleId = btn.dataset.ttstyle || "tiktok_shop_cute_sway";
      const refUrl = btn.dataset.tturl || "";
      state.danceFaceSeed = 2026;
      document.getElementById("realHumanSeedLabel").textContent = "Mã khuôn mặt: Mặc định";
      document.getElementById("resetPresetFaceBtn").classList.add("hidden");
      document.getElementById("dancerPresetSelect").value = presetId;
      document.getElementById("danceStyleSelect").value = styleId;
      document.getElementById("danceFramingSelect").value = "auto_preset";
      const motionSelect = document.getElementById("danceMotionModeSelect");
      motionSelect.value = "wan22_realistic_dance";
      motionSelect.dispatchEvent(new Event("change"));
      document.getElementById("danceCamCutSelect").value = "locked_tiktok_static";
      document.getElementById("stageParticlesSelect").value = "none";
      if (document.getElementById("useRefTiktokAudioCheck").checked && refUrl) {
        document.getElementById("danceMusicUrlInput").value = refUrl;
      }
      invalidateLockedTryOnModel();
      updateRealHumanPresetPreview(presetId);
      showAppToast("📷 Đã nạp Người mẫu người thật 100% + Bối cảnh phòng + Vũ đạo uốn eo & múa tay!");
    });
  });

  document.querySelectorAll(".quick-dance-style-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sid = btn.dataset.qstyle || "tiktok_uon_eo_mua_tay";
      document.getElementById("danceStyleSelect").value = sid;
      showAppToast(`💃 Đã chọn kiểu vũ đạo: ${btn.textContent.trim()}`);
    });
  });

  const garmentPhotoInput = document.getElementById("garmentPhotoInput");
  const clearGarmentBtn = document.getElementById("clearGarmentBtn");
  garmentPhotoInput.addEventListener("change", () => {
    invalidateLockedTryOnModel();
    const f = garmentPhotoInput.files?.[0];
    const row = document.getElementById("garmentThumbRow");
    if (!f) {
      row.classList.add("hidden");
      clearGarmentBtn.classList.add("hidden");
      return;
    }
    document.getElementById("garmentThumbImg").src = URL.createObjectURL(f);
    document.getElementById("garmentThumbLbl").textContent = `✓ Đã chọn đồ bán: ${f.name}`;
    row.classList.remove("hidden");
    clearGarmentBtn.classList.remove("hidden");
  });
  clearGarmentBtn.addEventListener("click", () => {
    garmentPhotoInput.value = "";
    document.getElementById("garmentThumbRow").classList.add("hidden");
    clearGarmentBtn.classList.add("hidden");
    invalidateLockedTryOnModel();
  });

  ["dancerPresetSelect", "danceFramingSelect", "dancerPhotoInput", "garmentCategorySelect"].forEach((id) => {
    document.getElementById(id)?.addEventListener("change", () => {
      invalidateLockedTryOnModel();
      if (id === "dancerPresetSelect" || id === "dancerPhotoInput") {
        updateRealHumanPresetPreview();
      }
    });
  });

  document.getElementById("quickPickRealPhotoBtn").addEventListener("click", () => {
    document.getElementById("dancerPhotoInput").click();
  });

  document.getElementById("resetPresetFaceBtn").addEventListener("click", () => {
    state.danceFaceSeed = 2026;
    document.getElementById("realHumanSeedLabel").textContent = "Mã khuôn mặt: Mặc định";
    document.getElementById("resetPresetFaceBtn").classList.add("hidden");
    invalidateLockedTryOnModel();
    updateRealHumanPresetPreview();
    showAppToast("📷 Đã quay về gương mặt người thật mặc định của mẫu này!");
  });

  document.getElementById("randomizeRealFaceBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    state.danceFaceSeed = Math.floor(3000 + Math.random() * 900000);
    document.getElementById("realHumanSeedLabel").textContent = `Mã khuôn mặt: #${state.danceFaceSeed}`;
    document.getElementById("resetPresetFaceBtn").classList.remove("hidden");
    invalidateLockedTryOnModel();
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang chụp gương mặt người thật mới...";
    try {
      const fd = new FormData();
      fd.append("request_json", JSON.stringify({ ...buildDanceRequestPayload(), precomputed_model_path: "" }));
      const gf = garmentPhotoInput.files?.[0];
      if (gf) fd.append("garment", gf);
      const r = await fetch("/api/creator/tryon-preview", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không thể tạo gương mặt mới."));
      state.precomputedTryOnModelPath = d.model_abs_path || "";
      document.getElementById("realHumanPresetImg").src = d.preview_url;
      document.getElementById("tryOnPreviewImg").src = d.preview_url;
      document.getElementById("tryOnPreviewBadge").textContent = `✅ Đã khóa gương mặt người thật mới (#${state.danceFaceSeed} • ${d.engine_used})`;
      document.getElementById("tryOnPreviewBox").classList.remove("hidden");
      document.getElementById("clearPrecomputedModelBtn").classList.remove("hidden");
      showAppToast("📷 Đã tạo & khóa gương mặt người thật mới!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });
  ["customDancerInput", "danceOutfitPromptInput"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", invalidateLockedTryOnModel);
  });

  document.getElementById("clearPrecomputedModelBtn").addEventListener("click", () => {
    invalidateLockedTryOnModel();
    showAppToast("🔄 Đã bỏ khóa ảnh mẫu cũ — hệ thống sẽ chụp/mặc thử mẫu mới!");
  });

  function syncDrivingDanceBoxVisibility() {
    const mode = document.getElementById("danceMotionModeSelect").value;
    const show = mode === "viggle_motion_clone" || mode === "musepose_cloud";
    document.getElementById("drivingDanceBox").classList.toggle("hidden", !show);
  }
  document.getElementById("danceMotionModeSelect").addEventListener("change", syncDrivingDanceBoxVisibility);

  function buildDanceRequestPayload() {
    const stagePart = document.getElementById("stageParticlesSelect").value || "none";
    const mode = document.getElementById("danceMotionModeSelect").value || "wan22_realistic_dance";
    const hfTok = (document.getElementById("topHfTokenQuickInput")?.value.trim() || document.getElementById("danceHfTokenInput").value.trim());
    const falKey = document.getElementById("danceFalKeyInput").value.trim();
    return {
      title: "Người Mẫu AI Nhảy Bán Quần Áo",
      preset_id: document.getElementById("dancerPresetSelect").value,
      custom_character_prompt: document.getElementById("customDancerInput").value.trim(),
      outfit_prompt: document.getElementById("danceOutfitPromptInput").value.trim(),
      garment_category: document.getElementById("garmentCategorySelect").value || "dresses",
      precomputed_model_path: state.precomputedTryOnModelPath || "",
      dance_style_id: document.getElementById("danceStyleSelect").value,
      motion_mode: mode,
      camera_cut_mode: document.getElementById("danceCamCutSelect").value || "locked_tiktok_static",
      target_fps: document.getElementById("dance60FpsCheck")?.checked ? 60 : 30,
      framing_mode: document.getElementById("danceFramingSelect").value || "auto_preset",
      stage_particles: stagePart,
      shop_tag_text: document.getElementById("shopTagTextInput").value.trim(),
      tiktok_format: document.getElementById("danceTiktokFormatSelect")?.value || "standard_dance",
      conversion_pill_style: document.getElementById("danceConversionPillSelect")?.value || "none",
      hook_headline_vi: document.getElementById("danceHookHeadlineInput")?.value.trim() || "",
      model_size_badge: document.getElementById("danceModelSizeBadgeInput")?.value.trim() || "",
      shop_safe_audio: Boolean(document.getElementById("shopSafeAudioCheck").checked),
      driving_dance_url: document.getElementById("drivingDanceUrlInput").value.trim(),
      builtin_beat_id: document.getElementById("builtinBeatSelect").value,
      music_url: document.getElementById("danceMusicUrlInput").value.trim(),
      duration_seconds: parseFloat(document.getElementById("danceDurRange").value || "10"),
      beat_effects: stagePart !== "none",
      speed_mode: document.getElementById("creatorSpeedModeSelect")?.value || "turbo",
      require_real_motion: Boolean(document.getElementById("danceStrictMotionCheck")?.checked),
      aspect_ratio: "9:16",
      seed: state.danceFaceSeed || 2026,
      ...(mode === "veo3_dance" ? {} : {hf_token: hfTok || null, muse_api_key: falKey || null}),
    };
  }

  document.getElementById("previewTryOnBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const origLbl = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ AI đang chụp & mặc thử bộ đồ lên người mẫu...";
    try {
      const fd = new FormData();
      const payload = { ...buildDanceRequestPayload(), precomputed_model_path: "" };
      fd.append("request_json", JSON.stringify(payload));
      const pf = document.getElementById("dancerPhotoInput").files?.[0];
      if (pf) fd.append("photo", pf);
      const gf = garmentPhotoInput.files?.[0];
      if (gf) fd.append("garment", gf);
      const r = await fetch("/api/creator/tryon-preview", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không thể tạo ảnh mặc thử đồ."));
      state.precomputedTryOnModelPath = d.model_abs_path || "";
      document.getElementById("realHumanPresetImg").src = d.preview_url;
      document.getElementById("tryOnPreviewImg").src = d.preview_url;
      document.getElementById("tryOnPreviewBadge").textContent = `✅ Đã mặc đồ chuẩn 100% (${d.engine_used}) — Đã khóa mẫu sẵn sàng nhảy!`;
      document.getElementById("tryOnPreviewBox").classList.remove("hidden");
      document.getElementById("clearPrecomputedModelBtn").classList.remove("hidden");
      refreshVaultData();
      showAppToast("👗 Đã mặc thử đồ lên người mẫu thành công! Bấm Tạo Video bên dưới để nhảy theo bất kỳ bài nhạc nào!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = origLbl;
    }
  });

  document.getElementById("openHfTokenPageBtn").addEventListener("click", async () => {
    await openExternalBrowserUrl("https://huggingface.co/settings/tokens");
  });

  const topOpenHfBtn = document.getElementById("topOpenHfBtn");
  if (topOpenHfBtn) {
    topOpenHfBtn.addEventListener("click", async () => {
      await openExternalBrowserUrl("https://huggingface.co/settings/tokens");
    });
  }

  async function saveGpuTokensUnified({ hfVal, falVal, triggerBtn }) {
    if (triggerBtn) triggerBtn.disabled = true;
    try {
      const payload = {};
      if (hfVal !== undefined) payload.hf_token = hfVal;
      if (falVal !== undefined) payload.fal_api_key = falVal;
      const r = await fetch("/api/creator/save-gpu-tokens", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      if (state.aiHubCfg) {
        if (hfVal !== undefined) state.aiHubCfg.hf_token = hfVal;
        if (falVal !== undefined) state.aiHubCfg.fal_api_key = falVal;
      }
      const dHf = document.getElementById("danceHfTokenInput");
      const tHf = document.getElementById("topHfTokenQuickInput");
      if (hfVal !== undefined) {
        if (dHf) dHf.value = hfVal;
        if (tHf) tHf.value = hfVal;
      }
      refreshMotionCapBanners();
      const userNote = d.hf_username ? ` (Tài khoản HF: @${d.hf_username})` : "";
      showAppToast(`✅ Đã lưu Token GPU trên máy${userNote} — Đã mở khóa x10 lượt tạo chuyển động người thật 3D!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  const topSaveHfBtn = document.getElementById("topSaveHfTokenQuickBtn");
  if (topSaveHfBtn) {
    topSaveHfBtn.addEventListener("click", async (e) => {
      const hf_token = (document.getElementById("topHfTokenQuickInput")?.value || "").trim();
      await saveGpuTokensUnified({ hfVal: hf_token, triggerBtn: e.currentTarget });
    });
  }

  document.getElementById("saveDanceGpuTokenBtn").addEventListener("click", async (e) => {
    const hf_token = document.getElementById("danceHfTokenInput").value.trim();
    const fal_api_key = document.getElementById("danceFalKeyInput").value.trim();
    await saveGpuTokensUnified({ hfVal: hf_token, falVal: fal_api_key, triggerBtn: e.currentTarget });
  });

  // Preview requests must never include a Veo token or trigger a billable job.
  function danceRenderRequest(base, songs = 1) {
    if (base.motion_mode !== "veo3_dance") return base;
    if (base.tiktok_format !== "standard_dance") {
      throw new Error("Để dùng Veo 3.1, hãy chọn định dạng Nhảy Khoe Form Đồ Chuẩn Shop.");
    }
    const options = legacyVeo(Math.ceil(base.duration_seconds / 6) * songs, 6, base.aspect_ratio);
    return options && {...base, ...options};
  }

  document.getElementById("createDanceBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const fd = new FormData();
      const payload = danceRenderRequest(buildDanceRequestPayload());
      if (!payload) return;
      fd.append("request_json", JSON.stringify(payload));
      if (!payload.precomputed_model_path) {
        const pf = document.getElementById("dancerPhotoInput").files?.[0];
        if (pf) fd.append("photo", pf);
        const gf = garmentPhotoInput.files?.[0];
        if (gf) fd.append("garment", gf);
      }
      const mf = document.getElementById("danceMusicInput").files?.[0];
      if (mf) fd.append("music", mf);
      const dvf = document.getElementById("drivingDanceFileInput").files?.[0];
      if (dvf) fd.append("driving_video", dvf);
      const r = await fetch("/api/creator/dance", { method: "POST", body: fd });
      const j = await r.json();
      if (r.ok) {
        showAppToast("💃 Đang tạo Video Người Mẫu Mặc Đồ & Nhảy Theo Nhạc (Full HD 9:16 • 30fps)...");
        watchAiJob(j.job_id);
      } else {
        showAppToast(parseApiError(j), true);
      }
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("fillSampleTiktokSongsBtn").addEventListener("click", () => {
    document.getElementById("batchDanceUrlsInput").value = [
      "https://vt.tiktok.com/ZSsK3sArp/",
      "https://vt.tiktok.com/ZSsK3quc8/",
      "https://vt.tiktok.com/ZSsK3ufM2/",
      "https://vt.tiktok.com/ZSsK3GxrK/",
      "https://vt.tiktok.com/ZSsK3U3TY/",
      "https://vt.tiktok.com/ZSsK3bjxq/",
    ].join("\n");
    showAppToast("🎵 Đã nạp sẵn 6 bài nhạc TikTok mẫu để sản xuất hàng loạt!");
  });

  function waitAiJobCompletion(jobId, onProgress) {
    return new Promise((resolve, reject) => {
      const tmr = setInterval(async () => {
        try {
          const r = await fetch(`/api/creator/jobs/${encodeURIComponent(jobId)}`);
          if (!r.ok) return;
          const j = await r.json();
          if (onProgress) onProgress(j);
          if (j.status === "completed") {
            clearInterval(tmr);
            resolve(j);
          } else if (j.status === "failed") {
            clearInterval(tmr);
            reject(new Error(j.error || j.message || "Lỗi tạo video."));
          }
        } catch (e) {
          clearInterval(tmr);
          reject(e);
        }
      }, 1200);
    });
  }

  document.getElementById("runBatchDanceBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const rawUrls = document
      .getElementById("batchDanceUrlsInput")
      .value.split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 10);
    if (!rawUrls.length) {
      showAppToast("Hãy dán ít nhất 1 link nhạc TikTok / YouTube (hoặc bấm nút Nạp Sẵn 6 Nhạc Hot Trend)!", true);
      return;
    }
    const statusBox = document.getElementById("batchDanceStatusBox");
    const gridEl = document.getElementById("batchDanceResultsGrid");
    statusBox.classList.remove("hidden");
    btn.disabled = true;
    const origLbl = btn.textContent;
    try {
      // Freeze the approved provider, model and clip count for the whole batch.
      const base = buildDanceRequestPayload();
      const approved = danceRenderRequest(base, rawUrls.length);
      if (!approved) {
        statusBox.classList.add("hidden");
        return;
      }
      // Bước 1: Khóa cứng 1 người mẫu mặc bộ đồ 1 lần duy nhất
      if (!state.precomputedTryOnModelPath) {
        statusBox.textContent = "👗 Bước 1: Đang chụp & mặc bộ đồ lên người mẫu 1 lần duy nhất để khóa đồng nhất cho cả lô...";
        const fdTry = new FormData();
        fdTry.append("request_json", JSON.stringify({ ...base, precomputed_model_path: "" }));
        const pf = document.getElementById("dancerPhotoInput").files?.[0];
        if (pf) fdTry.append("photo", pf);
        const gf = garmentPhotoInput.files?.[0];
        if (gf) fdTry.append("garment", gf);
        const rTry = await fetch("/api/creator/tryon-preview", { method: "POST", body: fdTry });
        const dTry = await rTry.json();
        if (!rTry.ok) throw new Error(parseApiError(dTry, "Không thể tạo ảnh mặc đồ khóa mẫu."));
        state.precomputedTryOnModelPath = dTry.model_abs_path || "";
        document.getElementById("tryOnPreviewImg").src = dTry.preview_url;
        document.getElementById("tryOnPreviewBadge").textContent = `✅ Đã khóa mẫu mặc đồ cho lô ${rawUrls.length} bài nhạc (${dTry.engine_used})`;
        document.getElementById("tryOnPreviewBox").classList.remove("hidden");
        document.getElementById("clearPrecomputedModelBtn").classList.remove("hidden");
      }

      const lockedModel = state.precomputedTryOnModelPath;
      gridEl.innerHTML = "";
      let doneCount = 0;
      for (let i = 0; i < rawUrls.length; i++) {
        const songUrl = rawUrls[i];
        btn.textContent = `⏳ Đang xuất bài #${i + 1}/${rawUrls.length}...`;
        statusBox.textContent = `💃 Đang dựng video #${i + 1}/${rawUrls.length} với bài nhạc: ${songUrl}`;
        const payload = {
          ...approved,
          title: `Mẫu Nhảy Bán Đồ #${i + 1}`,
          music_url: songUrl,
          precomputed_model_path: lockedModel,
        };
        const fd = new FormData();
        fd.append("request_json", JSON.stringify(payload));
        const dvf = document.getElementById("drivingDanceFileInput").files?.[0];
        if (dvf) fd.append("driving_video", dvf);
        const r = await fetch("/api/creator/dance", { method: "POST", body: fd });
        const d = await r.json();
        if (!r.ok) {
          if (approved.motion_mode === "veo3_dance") throw new Error(parseApiError(d));
          statusBox.textContent = `⚠️ Bài #${i + 1} lỗi: ${parseApiError(d)}`;
          continue;
        }
        try {
          const finJob = await waitAiJobCompletion(d.job_id, (pj) => {
            statusBox.textContent = `💃 Bài #${i + 1}/${rawUrls.length} (${pj.progress}%): ${pj.message}`;
          });
          doneCount++;
          const card = document.createElement("div");
          card.className = "dl-card";
          card.innerHTML = `
            <div class="dl-card-top">
              <span class="dl-plat-tag" style="color:#fde047;">🛍️ Bài #${i + 1}/${rawUrls.length} • ${finJob.bpm_detected || 120} BPM</span>
              <span style="font-size:11.5px;color:#34d399;font-weight:700;">✅ Đã lưu máy</span>
            </div>
            <video controls playsinline preload="metadata" src="${escapeHtml(finJob.output_video_url)}" style="width:100%;max-height:260px;border-radius:9px;background:#000;"></video>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <a class="btn-ghost-sm" href="/api/creator/jobs/${encodeURIComponent(finJob.job_id)}/media/output.mp4?download=true" download style="text-decoration:none;border-color:#34d399;color:#6ee7b7;">⬇️ Tải MP4</a>
              <button type="button" class="btn-ghost-sm batch-open-cap-btn" style="border-color:#38bdf8;color:#7dd3fc;">🛒 Xem &amp; Copy Caption</button>
            </div>`;
          card.querySelector(".batch-open-cap-btn").addEventListener("click", () => renderCompletedAiJob(finJob, true));
          gridEl.appendChild(card);
        } catch (jobErr) {
          if (approved.motion_mode === "veo3_dance") throw jobErr;
          statusBox.textContent = `⚠️ Bài #${i + 1} bỏ qua: ${jobErr.message}`;
        }
      }
      statusBox.textContent = `✅ Hoàn tất xuất hàng loạt ${doneCount}/${rawUrls.length} video người mẫu nhảy bán quần áo! Toàn bộ đã lưu vào Kho Tệp & ngăn Video Đã Làm.`;
      refreshVaultData();
      loadAiCreatorHistory();
      showAppToast(`✅ Đã xuất xong ${doneCount}/${rawUrls.length} video người mẫu nhảy theo các bài nhạc!`);
    } catch (err) {
      statusBox.textContent = `❌ ${err.message}`;
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = origLbl;
    }
  });

  // ===========================================================================
  // LONG-FORM REAL-HUMAN COOKING VLOG STUDIO (KIM ANH FB REELS FORMAT 30-90s)
  // ===========================================================================
  document.querySelectorAll(".tt-viral-quick-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const fmt = btn.dataset.ttfmt || "standard_dance";
      const pid = btn.dataset.ttpreset || "";
      const pill = btn.dataset.ttpill || "none";
      const fmtEl = document.getElementById("danceTiktokFormatSelect");
      const pillEl = document.getElementById("danceConversionPillSelect");
      if (fmtEl) fmtEl.value = fmt;
      if (pillEl) pillEl.value = pill;
      if (pid && document.getElementById("dancerPresetSelect")) {
        document.getElementById("dancerPresetSelect").value = pid;
        document.getElementById("dancerPresetSelect").dispatchEvent(new Event("change"));
      }
      const hookEl = document.getElementById("danceHookHeadlineInput");
      const sizeEl = document.getElementById("danceModelSizeBadgeInput");
      if (pill === "pain_point_yellow") {
        if (hookEl && !hookEl.value.trim()) hookEl.value = "Che bắp tay • Mỡ lưng • Lên form tôn eo đỉnh ✨";
        if (sizeEl && !sizeEl.value.trim()) sizeEl.value = "Mẫu 1m60 - 47kg (Mặc Size S) • Sẵn giỏ hàng 🛒";
      } else if (fmt === "split_50_50_compare") {
        if (hookEl && !hookEl.value.trim()) hookEl.value = "Ở nhà hay Lên đồ cháy phố hợp hơn mấy bà? 💕";
      }
      showAppToast(`🔥 Đã nạp mẫu kịch bản xu hướng TikTok: ${btn.textContent.trim()}!`);
    });
  });

  const CLIENT_APP_VERSION = "11.0.0";
  async function checkServerVersionUpgrade() {
    try {
      const r = await fetch("/api/config", { cache: "no-store" });
      if (!r.ok) return;
      const c = await r.json();
      if (c.app_version && c.app_version !== CLIENT_APP_VERSION) {
        window.location.replace(`/?v=${encodeURIComponent(c.app_version)}`);
      }
    } catch (_) {}
  }
  window.addEventListener("focus", checkServerVersionUpgrade);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) checkServerVersionUpgrade();
  });

  async function refreshMotionCapBanners() {
    try {
      const r = await fetch("/api/creator/motion-status");
      if (!r.ok) return;
      const cap = await r.json();
      const parts = [];
      if (cap.fal_key) parts.push("💎 Kling AI 1.6 Pro (Fal.ai — Không giới hạn)");
      if (cap.hf_token) parts.push("⚡ Wan 2.2 14B ZeroGPU (Đã gắn HF Token x10 lượt)");
      const isStrong = parts.length > 0;
      const html = isStrong
        ? `🟢 <strong>Động cơ Cloud 3D + MoveNet 17-Khớp 60fps đã sẵn sàng:</strong> ${parts.join(" + ")}`
        : `🟢 <strong>Động cơ MoveNet 17-Khớp Xương &amp; Đa Tư Thế Optical Flow 60fps đang bật sẵn trên máy:</strong> Tay, bàn tay, eo/hông và chân cử động mượt ngay không cần khóa! <em>(Tuỳ chọn: dán miễn phí <code>hf_...</code> ở thanh trên cùng để mở thêm x10 lượt Cloud 3D Wan 2.2 14B)</em>.`;
      ["danceMotionCapBanner", "cookMotionCapBanner"].forEach((id) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.innerHTML = html;
        el.style.borderColor = "rgba(52,211,153,0.55)";
        el.style.color = "#a7f3d0";
      });
      const topStatus = document.getElementById("topGpuQuickStatusText");
      if (topStatus) {
        topStatus.innerHTML = isStrong
          ? `Cloud 3D đã nối (${parts.join(" + ")}) + MoveNet 17-Khớp 60fps`
          : `Tay • Bàn tay • Eo/Hông • Đầu gối/Chân cử động thật ngay trên máy (0 cần khóa)`;
      }
    } catch (_) {}
  }

  function bridgeFashionModelToCooking({ modelPath = "", previewUrl = "", label = "" } = {}) {
    const pid = document.getElementById("dancerPresetSelect").value || "tt_shop_hallway_camisole";
    const dPresets = state.cfg.dancer_presets || [];
    const dp = dPresets.find((it) => it.id === pid);
    const customChar = document.getElementById("customDancerInput").value.trim();
    const customOutfit = document.getElementById("danceOutfitPromptInput").value.trim();

    let cookDesc = customChar;
    if (!cookDesc && dp) {
      const baseP = (dp.base_person_prompt || "")
        .replace(/^Unedited candid.*?of\s+/i, "")
        .replace(/,\s*(3\/4 thigh-up framing|entire body from head to high heels visible).*$/i, "")
        .trim();
      const outP = customOutfit || dp.default_outfit_prompt || "";
      cookDesc = [baseP, outP].filter(Boolean).join(", ");
    } else if (customOutfit) {
      cookDesc = `${cookDesc}, ${customOutfit}`;
    }

    state.precomputedCookModelPath = modelPath || state.precomputedTryOnModelPath || "";
    state.bridgedCookPreviewUrl =
      previewUrl ||
      document.getElementById("realHumanPresetImg")?.getAttribute("src") ||
      `/api/creator/realistic-model-preview/${encodeURIComponent(pid)}`;

    if (cookDesc) {
      document.getElementById("cookCustomPersonInput").value = cookDesc;
    }
    if (state.bridgedCookPreviewUrl) {
      document.getElementById("cookPresetPreviewImg").src = state.bridgedCookPreviewUrl;
    }
    const bar = document.getElementById("cookLockedModelBar");
    const lbl = document.getElementById("cookLockedModelLbl");
    if (bar && lbl) {
      lbl.textContent = `✅ Đang đồng bộ Người Mẫu KOC: ${label || (dp ? dp.name.split(":")[0] : "Mẫu Thời Trang")}`;
      bar.classList.remove("hidden");
    }
    switchCreatorTab("c-cooking", true);
    document.getElementById("c-cooking").scrollIntoView({ behavior: "smooth", block: "start" });
    showAppToast("🍳 Đã đưa Người Mẫu KOC sang phòng Vlog Nấu Ăn Dài — Giữ đồng nhất 1 nhân vật cho cả kênh bán đồ & vlog đời thường!");
  }

  document.getElementById("sendModelToCookingBtn").addEventListener("click", () => {
    bridgeFashionModelToCooking({});
  });

  document.getElementById("clearCookLockedModelBtn").addEventListener("click", () => {
    state.precomputedCookModelPath = "";
    state.bridgedCookPreviewUrl = "";
    document.getElementById("cookCustomPersonInput").value = "";
    document.getElementById("cookLockedModelBar").classList.add("hidden");
    syncCookingPresetUi(document.getElementById("cookPresetSelect").value);
    showAppToast("🔄 Đã quay về nhân vật mẫu gốc của phòng bếp!");
  });

  function syncCookingPresetUi(presetId) {
    const list = state.cfg.cooking_presets || [];
    const p = list.find((it) => it.id === presetId) || list[0];
    if (!p) return;
    document.getElementById("cookPresetSelect").value = p.id;
    document.getElementById("cookDishInput").value = p.default_dish || "";
    const imgEl = document.getElementById("cookPresetPreviewImg");
    const pf = document.getElementById("cookPhotoInput")?.files?.[0];
    if (pf) {
      imgEl.src = URL.createObjectURL(pf);
    } else if (state.bridgedCookPreviewUrl) {
      imgEl.src = state.bridgedCookPreviewUrl;
    } else {
      imgEl.src = `/api/creator/cooking-preview/${encodeURIComponent(p.id)}?v=${Date.now()}`;
    }
    document.querySelectorAll(".cook-preset-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.cookpreset === p.id);
    });
    const styleSel = document.getElementById("cookTiktokVlogStyleSelect");
    if (styleSel && p.id === "cottagecore_garden_minivlog") {
      styleSel.value = "cottagecore_minivlog";
    }
  }

  document.querySelectorAll(".cook-preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const pid = btn.dataset.cookpreset || "kim_anh_lunchbox";
      const dur = btn.dataset.cookdur || "39";
      document.getElementById("cookDurRange").value = dur;
      document.getElementById("cookDurLabel").textContent = `${dur}s`;
      syncCookingPresetUi(pid);
      updateCookLiveShotCounter();
      showAppToast("🍳 Đã nạp mẫu Vlog Nấu Ăn Dài! Bạn có thể đổi tên món hoặc bấm Tạo Video ngay.");
    });
  });

  function updateCookLiveShotCounter() {
    const el = document.getElementById("cookLiveShotCounter");
    if (!el) return;
    const dur = parseFloat(document.getElementById("cookDurRange").value || "39");
    const cad = document.getElementById("cookCutCadenceSelect").value || "rapid_1_0s";
    const fps = parseInt(document.getElementById("cookFpsSelect").value || "60", 10);
    const secPerShot = cad === "hyper_0_6s" ? 0.65 : cad === "rapid_1_0s" ? 1.0 : cad === "lively_1_8s" ? 1.8 : 4.2;
    const estShots = Math.max(6, Math.round(dur / secPerShot));
    const totalFrames = Math.round(dur * fps).toLocaleString("vi-VN");
    const libSize = (state.cfg.hypercut_library_size || 7000).toLocaleString("vi-VN");
    el.textContent = `⚡ ~${estShots} cảnh chuyển liên tục (${secPerShot}s/cảnh • ${totalFrames} khung hình ${fps}fps • Kho ${libSize}+ cảnh người thật)`;
  }

  document.getElementById("cookPresetSelect").addEventListener("change", (e) => {
    syncCookingPresetUi(e.target.value);
  });
  document.getElementById("cookPhotoInput").addEventListener("change", () => {
    syncCookingPresetUi(document.getElementById("cookPresetSelect").value);
  });
  document.getElementById("cookDurRange").addEventListener("input", (e) => {
    document.getElementById("cookDurLabel").textContent = `${e.target.value}s`;
    updateCookLiveShotCounter();
  });
  document.getElementById("cookCutCadenceSelect").addEventListener("change", updateCookLiveShotCounter);
  document.getElementById("cookFpsSelect").addEventListener("change", updateCookLiveShotCounter);

  const cookStepPhotosInput = document.getElementById("cookStepPhotosInput");
  const clearCookStepPhotosBtn = document.getElementById("clearCookStepPhotosBtn");
  const cookStepPhotosInfo = document.getElementById("cookStepPhotosInfo");
  cookStepPhotosInput.addEventListener("change", () => {
    const cnt = cookStepPhotosInput.files?.length || 0;
    if (cnt > 0) {
      cookStepPhotosInfo.textContent = `✓ Đã chọn ${cnt} ảnh món ăn / bước nấu thực tế (sẽ dựng thành ${Math.min(10, cnt)} cảnh nối tiếp)`;
      cookStepPhotosInfo.classList.remove("hidden");
      clearCookStepPhotosBtn.classList.remove("hidden");
      document.getElementById("cookPresetPreviewImg").src = URL.createObjectURL(cookStepPhotosInput.files[0]);
    } else {
      cookStepPhotosInfo.classList.add("hidden");
      clearCookStepPhotosBtn.classList.add("hidden");
      syncCookingPresetUi(document.getElementById("cookPresetSelect").value);
    }
  });
  clearCookStepPhotosBtn.addEventListener("click", () => {
    cookStepPhotosInput.value = "";
    cookStepPhotosInfo.classList.add("hidden");
    clearCookStepPhotosBtn.classList.add("hidden");
    syncCookingPresetUi(document.getElementById("cookPresetSelect").value);
  });

  document.getElementById("createCookingBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const list = state.cfg.cooking_presets || [];
      const pid = document.getElementById("cookPresetSelect").value || "kim_anh_lunchbox";
      const pMeta = list.find((it) => it.id === pid);
      const mode = document.getElementById("cookMotionEngineSelect").value || "auto";
      const hfTok = (document.getElementById("topHfTokenQuickInput")?.value.trim() || document.getElementById("danceHfTokenInput").value.trim());
      const falKey = document.getElementById("danceFalKeyInput").value.trim();
      const payload = {
        title: (pMeta?.default_title || "Vlog Nấu Ăn Dài Chuẩn Thực Tế").slice(0, 68),
        preset_id: pid,
        dish_name: document.getElementById("cookDishInput").value.trim(),
        custom_cook_prompt: document.getElementById("cookCustomPersonInput").value.trim(),
        custom_steps_vi: document.getElementById("cookCustomStepsInput").value.trim(),
        precomputed_cook_path: state.precomputedCookModelPath || "",
        duration_seconds: parseFloat(document.getElementById("cookDurRange").value || "39"),
        aspect_ratio: "9:16",
        audio_mode: document.getElementById("cookAudioModeSelect").value || "voiceover_bgm",
        tiktok_vlog_style: document.getElementById("cookTiktokVlogStyleSelect")?.value || "kim_anh_rec",
        voice_id: document.getElementById("cookVoiceSelect").value || "vi-VN-HoaiMyNeural",
        voiceover_script_vi: document.getElementById("cookVoiceoverScriptInput").value.trim(),
        music_url: document.getElementById("cookMusicUrlInput").value.trim(),
        kitchen_asmr: Boolean(document.getElementById("cookAsmrCheck").checked),
        burn_subtitles: Boolean(document.getElementById("cookBurnSubCheck").checked),
        ending_rec_overlay: Boolean(document.getElementById("cookRecOverlayCheck").checked),
        cut_cadence: document.getElementById("cookCutCadenceSelect").value || "rapid_1_0s",
        target_fps: parseInt(document.getElementById("cookFpsSelect").value || "60", 10) >= 50 ? 60 : 30,
        motion_engine: mode,
        speed_mode: document.getElementById("creatorSpeedModeSelect")?.value || "turbo",
        require_real_motion: Boolean(document.getElementById("cookStrictMotionCheck").checked),
        seed: 2029,
        ...(mode === "veo3" ? {} : {hf_token: hfTok || null, muse_api_key: falKey || null}),
      };
      const spFiles = Array.from(cookStepPhotosInput.files || []).slice(0, 10);
      if (payload.motion_engine === "veo3") {
        const lines = payload.custom_steps_vi.split(/\r?\n/).filter(line => line.trim()).length;
        const photos = spFiles.filter(file => file.size > 0).length;
        const count = lines >= 2 ? Math.min(lines, 10) : photos >= 2 ? photos : pMeta?.steps?.length;
        const options = legacyVeo(count, 6, payload.aspect_ratio);
        if (!options) return;
        Object.assign(payload, options, {veo_clip_limit: count});
      }
      const fd = new FormData();
      fd.append("request_json", JSON.stringify(payload));
      const pf = document.getElementById("cookPhotoInput").files?.[0];
      if (pf) fd.append("photo", pf);
      spFiles.forEach((f) => fd.append("step_photos", f));
      const mf = document.getElementById("cookMusicFileInput").files?.[0];
      if (mf) fd.append("music", mf);
      const r = await fetch("/api/creator/cooking", { method: "POST", body: fd });
      const j = await r.json();
      if (r.ok) {
        showAppToast("🍳⚡ Đang dựng Vlog Nấu Ăn Dài (Full HD 9:16 • 60fps Turbo Đa Nhân M1)...");
        watchAiJob(j.job_id);
      } else {
        showAppToast(parseApiError(j), true);
      }
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("createMcBtn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const mode = document.getElementById("mcCloudModeSelect").value || "free_live";
      const options = mode === "veo3_talk" ? legacyVeo(1, 8, "9:16") : {};
      if (!options) return;
      const fd = new FormData();
      fd.append("request_json", JSON.stringify({
        title: "Nữ MC AI Thuyết Minh",
        preset_id: document.getElementById("mcPresetSelect").value,
        custom_avatar_prompt: document.getElementById("mcCustomPromptInput").value.trim(),
        script_text: document.getElementById("mcScriptInput").value.trim(),
        voice_id: document.getElementById("mcVoiceSelect").value,
        aspect_ratio: "9:16",
        cloud_mode: mode,
        ...options,
      }));
      const pf = document.getElementById("mcPhotoInput").files[0];
      if (pf) fd.append("photo", pf);
      const job = await checkedRequest("/api/creator/talking", {method: "POST", body: fd});
      watchAiJob(job.job_id);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      button.disabled = false;
    }
  });

  document.getElementById("buildFormPromptBtn").addEventListener("click", async () => {
    const r = await fetch("/api/creator/build-form-prompt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        subject: document.getElementById("pfSubject").value.trim(),
        action: document.getElementById("pfAction").value.trim(),
        environment: document.getElementById("pfEnv").value.trim(),
        camera: document.getElementById("pfCamera").value,
        lighting: document.getElementById("pfLighting").value,
        negative: document.getElementById("pfNegative").value.trim(),
      }),
    });
    const d = await r.json();
    document.getElementById("pfOutputBox").classList.remove("hidden");
    document.getElementById("pfOutVeo").value = d.veo3_prompt;
    document.getElementById("pfOutMuse").value = d.muse_prompt;
    document.getElementById("pfOutKling").value = d.kling_prompt;
  });

  const stitchFilesInput = document.getElementById("stitchFilesInput");
  stitchFilesInput.addEventListener("change", () => {
    const box = document.getElementById("stitchNarrationsBox");
    box.innerHTML = "";
    Array.from(stitchFilesInput.files || []).forEach((f, idx) => {
      const c = document.createElement("div");
      c.className = "dl-card";
      c.innerHTML = `<div class="dl-title">#${idx + 1}: ${f.name}</div><textarea rows="2" class="st-narr" placeholder="Lời dẫn truyện cho đoạn #${idx + 1}..."></textarea>`;
      box.appendChild(c);
    });
  });

  document.getElementById("runStitchBtn").addEventListener("click", async () => {
    const files = Array.from(stitchFilesInput.files || []);
    if (!files.length) return showAppToast("Hãy chọn các tệp video cần nối!", true);
    const narrs = document.querySelectorAll(".st-narr");
    const scenes = files.map((f, idx) => ({
      scene_number: idx + 1,
      title: f.name,
      speaker_role: "narrator",
      narration: narrs[idx]?.value.trim() || "",
      veo3_prompt: "",
      muse_prompt: "",
      camera_motion: "zoom_in",
      duration_hint: 5.0,
    }));
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("request_json", JSON.stringify({ story_title: "Phim_Noi_Lien_Mach", scenes, aspect_ratio: "16:9", voice_id: "vi-VN-HoaiMyNeural" }));
    const r = await fetch("/api/creator/stitch", { method: "POST", body: fd });
    const j = await r.json();
    if (r.ok) watchAiJob(j.job_id);
  });

  // ===========================================================================
  // ROOM 6: LIVE-TO-LIVE RESTREAMER (FB/TIKTOK/YT -> MY NICKS) & 24/7 LIVE
  // ===========================================================================
  const liveSrcTabRelayBtn = document.getElementById("liveSrcTabRelayBtn");
  const liveSrcTabFilesBtn = document.getElementById("liveSrcTabFilesBtn");
  const liveRelaySourcePanel = document.getElementById("liveRelaySourcePanel");
  const livePlaylistSourcePanel = document.getElementById("livePlaylistSourcePanel");

  function switchLiveSourceMode(mode) {
    state.liveSourceMode = mode;
    const isRelay = mode === "live_url_relay";
    liveSrcTabRelayBtn.classList.toggle("active", isRelay);
    liveSrcTabFilesBtn.classList.toggle("active", !isRelay);
    liveRelaySourcePanel.classList.toggle("hidden", !isRelay);
    livePlaylistSourcePanel.classList.toggle("hidden", isRelay);
  }
  liveSrcTabRelayBtn.addEventListener("click", () => switchLiveSourceMode("live_url_relay"));
  liveSrcTabFilesBtn.addEventListener("click", () => switchLiveSourceMode("playlist_files"));

  document.getElementById("livePasteUrlBtn").addEventListener("click", async () => {
    try {
      const t = await navigator.clipboard.readText();
      if (t) document.getElementById("liveSourceUrlInput").value = t.trim();
    } catch (_) {}
  });

  document.getElementById("liveProbeSourceBtn").addEventListener("click", async (e) => {
    const url = document.getElementById("liveSourceUrlInput").value.trim();
    if (!url) return showAppToast("Hãy dán đường dẫn Livestream đang phát (Facebook, TikTok, YouTube...) vào ô trước!", true);
    const btn = e.target;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang dò sóng...";
    try {
      const r = await fetch("/api/live/probe-source", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, cookies_browser: document.getElementById("liveCookieSelect").value }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d, "Không bắt được luồng Livestream."));
      const card = document.getElementById("liveSourcePreviewCard");
      card.classList.remove("hidden");
      const th = document.getElementById("liveSrcThumb");
      th.src = d.thumbnail || "";
      th.style.display = d.thumbnail ? "block" : "none";
      document.getElementById("liveSrcPlatBadge").textContent = `${d.is_live ? "🔴 ĐANG LIVE" : "🎬 VIDEO"} • ${d.platform}`;
      document.getElementById("liveSrcResBadge").textContent = d.resolution_hint || "HD";
      document.getElementById("liveSrcTitle").textContent = d.title;
      document.getElementById("liveSrcMeta").textContent = d.streamer ? `Kênh gốc: ${d.streamer} — Sẵn sàng tiếp sóng trực tiếp sang Nick của bạn!` : "Sẵn sàng tiếp sóng trực tiếp sang Nick của bạn!";
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("liveVolRange").addEventListener("input", (e) => {
    document.getElementById("liveVolLbl").textContent = `${e.target.value}%`;
  });

  document.getElementById("liveLogoFileInput").addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) {
      state.liveUploadedLogoPath = "";
      return;
    }
    try {
      const asset = await uploadLogoAsset(f);
      state.liveUploadedLogoPath = asset.logo_path;
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    }
  });

  const savedLiveNicksList = document.getElementById("savedLiveNicksList");

  function renderSavedLiveNicks() {
    if (!state.savedLiveNicks.length) {
      savedLiveNicksList.innerHTML = `<p class="empty-text">Chưa lưu Nick nào. Hãy thêm các Nick Facebook / TikTok / YouTube ở khung Kết nối nhanh phía trên để tích chọn phát cùng lúc, hoặc bấm "🧪 Test Bắt Sóng & Phát Thử Trên Máy"!</p>`;
      return;
    }
    const platIcons = {
      youtube: "▶️ YouTube",
      facebook: "📘 Facebook",
      tiktok: "🎵 TikTok",
      telegram: "✈️ Telegram",
      custom: "🌐 RTMP",
    };
    savedLiveNicksList.innerHTML = "";
    state.savedLiveNicks.forEach((acc) => {
      const row = document.createElement("div");
      row.className = `layer-row ${acc.enabled ? "selected" : ""}`;
      const tailKey = acc.stream_key ? `••••${acc.stream_key.slice(-4)}` : "Chưa có key";
      row.innerHTML = `
        <label class="check-item" style="flex:1;cursor:pointer;">
          <input type="checkbox" class="nick-enable-chk" ${acc.enabled ? "checked" : ""} />
          <span><strong>${platIcons[acc.platform] || acc.platform}:</strong> <span class="nick-lbl"></span> <small style="color:#94a3b8;">(${tailKey})</small></span>
        </label>
        <div style="display:flex;gap:5px;align-items:center;">
          <button type="button" class="btn-ghost-sm nick-test" style="color:#7dd3fc;border-color:rgba(56,189,248,0.4);">🔌 Test Key</button>
          <button type="button" class="btn-ghost-sm nick-del" style="color:#fda4af;">🗑️ Xoá</button>
        </div>
      `;
      row.querySelector(".nick-lbl").textContent = acc.nickname;
      row.querySelector(".nick-enable-chk").addEventListener("change", async (ev) => {
        acc.enabled = ev.target.checked;
        await fetch("/api/live/accounts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(acc),
        });
        renderSavedLiveNicks();
      });
      row.querySelector(".nick-test").addEventListener("click", (ev) =>
        runLiveKeyPreFlightTest(
          {
            nickname: acc.nickname,
            platform: acc.platform,
            server_url: acc.server_url,
            stream_key: acc.stream_key,
          },
          ev.currentTarget
        )
      );
      row.querySelector(".nick-del").addEventListener("click", async () => {
        const r = await fetch(`/api/live/accounts/${encodeURIComponent(acc.account_id)}`, { method: "DELETE" });
        if (r.ok) {
          state.savedLiveNicks = await r.json();
          renderSavedLiveNicks();
        }
      });
      savedLiveNicksList.appendChild(row);
    });
  }

  async function loadSavedLiveNicks() {
    const r = await fetch("/api/live/accounts");
    if (!r.ok) return;
    state.savedLiveNicks = await r.json();
    renderSavedLiveNicks();
  }

  document.getElementById("addLiveNickBtn").addEventListener("click", async () => {
    const nickname = document.getElementById("newNickNameInput").value.trim() || "Nick Mới";
    const platform = document.getElementById("newNickPlatSelect").value;
    const server_url = document.getElementById("newNickServerInput").value.trim();
    const stream_key = document.getElementById("newNickKeyInput").value.trim();
    if (!stream_key) return showAppToast("Hãy dán Mã Khoá Luồng (Stream Key) của Nick này!", true);
    if ((platform === "tiktok" || platform === "custom") && !server_url) {
      return showAppToast("Với TikTok hoặc RTMP Tuỳ chỉnh, hãy dán thêm cả dòng RTMP Server URL (VD: rtmp://push-...)!", true);
    }
    const r = await fetch("/api/live/accounts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nickname, platform, server_url, stream_key, enabled: true }),
    });
    const d = await r.json();
    if (!r.ok) return showAppToast(parseApiError(d), true);
    state.savedLiveNicks = d;
    document.getElementById("newNickNameInput").value = "";
    document.getElementById("newNickKeyInput").value = "";
    renderSavedLiveNicks();
  });

  function getSelectedLiveVideoPaths() {
    let videoPaths = Array.from(liveVideosSelect.selectedOptions).map((o) => o.value);
    if (!videoPaths.length && liveVideosSelect.options.length > 0) {
      liveVideosSelect.options[0].selected = true;
      videoPaths = [liveVideosSelect.options[0].value];
    }
    return videoPaths;
  }

  function collectLiveRequestPayload(dests) {
    const isRelay = state.liveSourceMode === "live_url_relay";
    let videoPaths = [];
    let srcUrl = "";
    if (isRelay) {
      srcUrl = document.getElementById("liveSourceUrlInput").value.trim();
      if (!srcUrl) {
        throw new Error("Hãy dán Link Livestream người khác đang phát (Facebook, TikTok, YouTube...) vào ô số 1, hoặc chuyển sang tab '🎞️ Phát Lặp 24/7 Từ Kho Video Máy'!");
      }
    } else {
      videoPaths = getSelectedLiveVideoPaths();
      if (!videoPaths.length) {
        throw new Error("Hãy tải hoặc chọn ít nhất 1 video trong Kho Tệp để phát trực tiếp!");
      }
    }
    return {
      title: isRelay ? "" : `Live 24/7 (${videoPaths.length} video • ${dests.length} nick)`,
      source_mode: state.liveSourceMode,
      video_paths: videoPaths,
      source_live_url: srcUrl,
      cookies_browser: document.getElementById("liveCookieSelect").value,
      destinations: dests,
      loop_forever: document.getElementById("liveLoopCheck").checked,
      auto_reconnect: document.getElementById("liveReconnectCheck").checked,
      resolution: document.getElementById("liveResSelect").value,
      encoder_mode: document.getElementById("liveEncoderSelect")?.value || "auto_hw",
      aspect_fill_mode: document.getElementById("liveAspectFillSelect").value,
      bitrate_kbps: parseInt(document.getElementById("liveBitrateInput").value || "3200", 10),
      mirror_flip: document.getElementById("liveMirrorCheck").checked,
      blur_source_logo: document.getElementById("liveBlurSourceSelect").value,
      live_color_preset: document.getElementById("liveColorSelect").value,
      overlay_live_badge: document.getElementById("liveBadgeInput").value.trim(),
      bottom_banner_text: document.getElementById("liveBannerInput").value.trim(),
      live_logo_path: state.liveUploadedLogoPath || "",
      live_logo_pos: document.getElementById("liveLogoPosSelect").value,
      audio_vol: parseInt(document.getElementById("liveVolRange").value || "100", 10) / 100.0,
      record_copy: document.getElementById("liveRecordCopyCheck").checked,
    };
  }

  document.getElementById("startLiveBtn").addEventListener("click", async (e) => {
    const dests = [];
    state.savedLiveNicks.forEach((acc) => {
      if (acc.enabled) {
        dests.push({
          nickname: acc.nickname,
          platform: acc.platform,
          server_url: acc.server_url,
          stream_key: acc.stream_key,
          enabled: true,
        });
      }
    });
    if (document.getElementById("liveYtCheck").checked) {
      dests.push({ nickname: "YouTube Quick", platform: "youtube", server_url: "", stream_key: document.getElementById("liveYtKey").value.trim(), enabled: true });
    }
    if (document.getElementById("liveFbCheck").checked) {
      dests.push({ nickname: "Facebook Quick", platform: "facebook", server_url: "", stream_key: document.getElementById("liveFbKey").value.trim(), enabled: true });
    }
    if (document.getElementById("liveTtCheck").checked) {
      dests.push({ nickname: "TikTok Quick", platform: "tiktok", server_url: document.getElementById("liveTtServer").value.trim(), stream_key: document.getElementById("liveTtKey").value.trim(), enabled: true });
    }
    if (document.getElementById("liveCustomCheck").checked) {
      dests.push({ nickname: "RTMP Quick", platform: "custom", server_url: document.getElementById("liveCustomServer").value.trim(), stream_key: document.getElementById("liveCustomKey").value.trim(), enabled: true });
    }

    if (!dests.length) {
      return showAppToast("Chưa có Nick nào được chọn! Hãy lưu & tích chọn ít nhất 1 Nick ở mục (2), hoặc bấm nút '🧪 Test Bắt Sóng & Phát Thử Trên Máy' bên cạnh để kiểm tra ngay!", true);
    }

    const btn = e.target;
    btn.disabled = true;
    try {
      const payload = collectLiveRequestPayload(dests);
      const r = await fetch("/api/live/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      loadLiveSessions();
      if (!state.livePollTimer) state.livePollTimer = setInterval(loadLiveSessions, 2000);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  async function openExternalBrowserUrl(url) {
    try {
      await checkedRequest("/api/system/open-external", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      showAppToast("✓ Đã mở trên trình duyệt chính của máy!");
    } catch (_) {
      if (/^https?:\/\//i.test(url)) window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  // 3-Platform Quick-Connect Tabs, Cookie File Uploader & Stream Key Pre-Flight Tester
  document.querySelectorAll("[data-qplat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.dataset.qplat;
      document.querySelectorAll("[data-qplat]").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".qplat-pane").forEach((p) => p.classList.toggle("hidden", p.id !== targetId));
    });
  });

  async function refreshLiveCookiesBadge() {
    try {
      const r = await fetch("/api/live/cookies-status");
      if (!r.ok) return;
      const st = await r.json();
      const badge = document.getElementById("liveCookieFileBadge");
      if (badge) {
        if (st.has_cookies_file) {
          badge.style.color = "#6ee7b7";
          badge.textContent = `✅ Đã nạp cookies.txt (${st.cookies_file_kb} KB)`;
        } else {
          badge.style.color = "#94a3b8";
          badge.textContent = `Chưa nạp tệp cookies.txt • Phát hiện trình duyệt: ${(st.detected_browsers || []).join(", ") || "chưa tìm thấy"}`;
        }
      }
    } catch (_) {}
  }
  refreshLiveCookiesBadge();

  const liveUploadCookieFileBtn = document.getElementById("liveUploadCookieFileBtn");
  const liveCookieFileInput = document.getElementById("liveCookieFileInput");
  if (liveUploadCookieFileBtn && liveCookieFileInput) {
    liveUploadCookieFileBtn.addEventListener("click", () => liveCookieFileInput.click());
    liveCookieFileInput.addEventListener("change", async (ev) => {
      const f = ev.target.files?.[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        const r = await fetch("/api/live/upload-cookies", { method: "POST", body: fd });
        const d = await r.json();
        if (!r.ok) throw new Error(parseApiError(d));
        document.getElementById("liveCookieSelect").value = "cookies_file";
        const dlCk = document.getElementById("dlCookieSelect");
        if (dlCk) dlCk.value = "cookies_file";
        await refreshLiveCookiesBadge();
        showAppToast(`✅ Đã nạp tệp ${f.name} (${d.cookies_file_kb} KB) để mở khoá Live FB / TikTok / YT!`);
      } catch (err) {
        showAppToast(err.message || "Không thể nạp tệp cookies.txt.", true);
      } finally {
        liveCookieFileInput.value = "";
      }
    });
  }

  async function runLiveKeyPreFlightTest(payload, btnEl = null) {
    if (!payload.stream_key && !payload.server_url) {
      return showAppToast("Hãy dán Mã Khoá Luồng (Stream Key) trước khi bấm Kiểm Tra!", true);
    }
    const orig = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "⏳ Đang thử...";
    }
    const box = document.getElementById("quickKeyTestResultBox");
    try {
      const r = await fetch("/api/live/test-destination", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      if (box) {
        box.classList.remove("hidden");
        box.style.background = d.ok ? "rgba(16,185,129,0.16)" : "rgba(245,158,11,0.16)";
        box.style.border = d.ok ? "1px solid rgba(52,211,153,0.55)" : "1px solid rgba(251,191,36,0.55)";
        box.style.color = d.ok ? "#6ee7b7" : "#fde68a";
        box.textContent = d.message;
      }
      showAppToast(d.message, !d.ok);
    } catch (err) {
      if (box) {
        box.classList.remove("hidden");
        box.style.background = "rgba(239,68,68,0.16)";
        box.style.border = "1px solid rgba(248,113,113,0.55)";
        box.style.color = "#fca5a5";
        box.textContent = `❌ ${err.message}`;
      }
      showAppToast(err.message || "Lỗi kiểm tra Stream Key.", true);
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = orig;
      }
    }
  }

  document.getElementById("openFbProducerExtBtn").addEventListener("click", () =>
    openExternalBrowserUrl("https://www.facebook.com/live/producer")
  );
  document.getElementById("openYtStudioExtBtn").addEventListener("click", () =>
    openExternalBrowserUrl("https://studio.youtube.com")
  );
  document.getElementById("openTtProducerExtBtn").addEventListener("click", () =>
    openExternalBrowserUrl("https://livecenter.tiktok.com/producer")
  );

  document.getElementById("quickTestFbKeyBtn").addEventListener("click", (ev) =>
    runLiveKeyPreFlightTest(
      {
        nickname: document.getElementById("quickFbNickName").value.trim() || "Kênh Facebook",
        platform: "facebook",
        server_url: "rtmps://live-api-s.facebook.com:443/rtmp",
        stream_key: document.getElementById("quickFbStreamKeyInput").value.trim(),
      },
      ev.currentTarget
    )
  );

  document.getElementById("quickSaveFbNickBtn").addEventListener("click", async () => {
    const skey = document.getElementById("quickFbStreamKeyInput").value.trim();
    if (!skey) {
      return showAppToast("Hãy dán Mã Khoá Luồng (Stream Key FB-...) vừa copy từ Facebook vào ô Bước 2!", true);
    }
    const nickname = document.getElementById("quickFbNickName").value.trim() || "Kênh Facebook Của Tôi";
    const r = await fetch("/api/live/accounts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        nickname,
        platform: "facebook",
        server_url: "rtmps://live-api-s.facebook.com:443/rtmp",
        stream_key: skey,
        enabled: true,
      }),
    });
    const d = await r.json();
    if (!r.ok) return showAppToast(parseApiError(d), true);
    document.getElementById("quickFbStreamKeyInput").value = "";
    await loadSavedLiveNicks();
    showAppToast(`✓ Đã gắn "${nickname}"! Bây giờ bấm nút đỏ "🔴 Bắt Sóng & Phát Trực Tiếp" bên dưới là lên sóng!`);
  });

  document.getElementById("quickTestTtKeyBtn").addEventListener("click", (ev) =>
    runLiveKeyPreFlightTest(
      {
        nickname: document.getElementById("quickTtNickName").value.trim() || "Kênh TikTok",
        platform: "tiktok",
        server_url: document.getElementById("quickTtServerInput").value.trim(),
        stream_key: document.getElementById("quickTtStreamKeyInput").value.trim(),
      },
      ev.currentTarget
    )
  );

  document.getElementById("quickSaveTtNickBtn").addEventListener("click", async () => {
    const srv = document.getElementById("quickTtServerInput").value.trim();
    const skey = document.getElementById("quickTtStreamKeyInput").value.trim();
    if (!srv && !skey) {
      return showAppToast("Hãy dán cả TikTok Server URL (rtmp://push-...) và TikTok Stream Key!", true);
    }
    const nickname = document.getElementById("quickTtNickName").value.trim() || "Kênh TikTok Bán Hàng";
    const r = await fetch("/api/live/accounts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        nickname,
        platform: "tiktok",
        server_url: srv,
        stream_key: skey,
        enabled: true,
      }),
    });
    const d = await r.json();
    if (!r.ok) return showAppToast(parseApiError(d), true);
    document.getElementById("quickTtStreamKeyInput").value = "";
    await loadSavedLiveNicks();
    showAppToast(`✓ Đã gắn "${nickname}" (Chuẩn Dọc 9:16 tự động)! Bấm nút đỏ Phát Trực Tiếp để lên sóng TikTok!`);
  });

  document.getElementById("quickTestYtKeyBtn").addEventListener("click", (ev) =>
    runLiveKeyPreFlightTest(
      {
        nickname: document.getElementById("quickYtNickName").value.trim() || "Kênh YouTube",
        platform: "youtube",
        server_url: document.getElementById("quickYtServerSelect").value,
        stream_key: document.getElementById("quickYtStreamKeyInput").value.trim(),
      },
      ev.currentTarget
    )
  );

  document.getElementById("quickSaveYtNickBtn").addEventListener("click", async () => {
    const skey = document.getElementById("quickYtStreamKeyInput").value.trim();
    if (!skey) {
      return showAppToast("Hãy dán Mã Sự Kiện Trực Tiếp (YouTube Stream Key) vào ô Bước 2!", true);
    }
    const nickname = document.getElementById("quickYtNickName").value.trim() || "Kênh YouTube 24/7";
    const srv = document.getElementById("quickYtServerSelect").value;
    const r = await fetch("/api/live/accounts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        nickname,
        platform: "youtube",
        server_url: srv,
        stream_key: skey,
        enabled: true,
      }),
    });
    const d = await r.json();
    if (!r.ok) return showAppToast(parseApiError(d), true);
    document.getElementById("quickYtStreamKeyInput").value = "";
    await loadSavedLiveNicks();
    showAppToast(`✓ Đã gắn "${nickname}"! Bấm nút đỏ Phát Trực Tiếp bên dưới để lên sóng YouTube!`);
  });

  document.getElementById("testNewNickBtn").addEventListener("click", (ev) =>
    runLiveKeyPreFlightTest(
      {
        nickname: document.getElementById("newNickNameInput").value.trim() || "Nick Mới",
        platform: document.getElementById("newNickPlatSelect").value,
        server_url: document.getElementById("newNickServerInput").value.trim(),
        stream_key: document.getElementById("newNickKeyInput").value.trim(),
      },
      ev.currentTarget
    )
  );

  document.getElementById("autoCreateFbLiveBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang gọi Facebook Graph API tạo phòng Live...";
    try {
      const r = await fetch("/api/live/facebook-create-live", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page_id: document.getElementById("autoFbLivePageId").value.trim(),
          page_access_token: document.getElementById("autoFbLiveToken").value.trim(),
          title: "Trực tiếp trên Fanpage",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await loadSavedLiveNicks();
      showAppToast("✓ Đã tạo phòng Live trên Fanpage & gắn sẵn khoá luồng! Bấm nút đỏ Phát Trực Tiếp ngay!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("testLocalLiveBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true;
    try {
      // If in relay mode without URL entered yet, fall back cleanly if playlist videos exist, else prompt
      if (state.liveSourceMode === "live_url_relay" && !document.getElementById("liveSourceUrlInput").value.trim()) {
        return showAppToast("Hãy dán 1 đường link Livestream đang phát trên YouTube / TikTok / Facebook vào ô số 1 để test bắt sóng & phát thử ngay trên máy!", true);
      }
      const payload = collectLiveRequestPayload([{ nickname: "Máy Cục Bộ (Test CBR 30fps)", platform: "test_local", enabled: true }]);
      const r = await fetch("/api/live/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      loadLiveSessions();
      if (!state.livePollTimer) state.livePollTimer = setInterval(loadLiveSessions, 2000);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  async function loadLiveSessions() {
    const r = await fetch("/api/live/list");
    if (!r.ok) return;
    const list = await r.json();
    const box = document.getElementById("activeStreamsList");
    box.innerHTML = "";
    list.forEach((s) => {
      const div = document.createElement("div");
      div.className = "live-badge-card";
      if (s.status === "failed") {
        div.style.borderColor = "rgba(248,113,113,0.65)";
        div.style.background = "rgba(127,29,29,0.28)";
      } else if (s.status === "stopped") {
        div.style.borderColor = "rgba(148,163,184,0.3)";
        div.style.background = "rgba(15,23,42,0.55)";
      }
      const isLive = s.status === "live" || s.status === "starting" || s.status === "reconnecting";
      const headerBadge =
        s.status === "live"
          ? "🔴 ĐANG PHÁT LIVE"
          : s.status === "reconnecting"
          ? `🔄 ĐANG NỐI LẠI SÓNG (#${s.reconnect_count})`
          : s.status === "starting"
          ? "⏳ ĐANG KHỞI TẠO LUỒNG"
          : s.status === "failed"
          ? "❌ LỖI KẾT NỐI / STREAM KEY"
          : "⏹️ ĐÃ DỪNG";
      const monHtml =
        isLive && s.monitor_url
          ? `<img src="${s.monitor_url}?t=${Date.now()}" alt="Live Monitor" onerror="this.style.display='none'" style="width:100%;max-height:220px;object-fit:contain;border-radius:8px;background:#000;margin-top:8px;border:1px solid rgba(255,255,255,0.12);" />`
          : "";
      const destMap = s.destination_statuses || {};
      const destPills = Object.entries(destMap)
        .map(
          ([k, v]) =>
            `<span style="display:inline-block;padding:3px 8px;border-radius:999px;font-size:11.5px;background:rgba(15,23,42,0.75);border:1px solid rgba(255,255,255,0.14);color:#e2e8f0;"><strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}</span>`
        )
        .join(" ");
      const techLine = [s.aspect_summary, s.encoder_used].filter(Boolean).join(" • ");
      div.innerHTML = `
        <div class="dl-card-top">
          <strong>${headerBadge} → ${(s.active_platforms || []).map(escapeHtml).join(" + ")}</strong>
          <span>⏱️ ${s.uptime_seconds}s • ${escapeHtml(s.current_fps || "")} ${escapeHtml(s.current_bitrate || "")}</span>
        </div>
        <div class="small-note" style="color:#7dd3fc;margin-top:3px;">${escapeHtml(s.source_label || s.title)}${techLine ? ` — <span style="color:#a7f3d0;">${escapeHtml(techLine)}</span>` : ""}</div>
        ${destPills ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${destPills}</div>` : ""}
        ${monHtml}
        ${s.error ? `<div class="small-note" style="margin-top:6px;color:#fecaca;font-weight:600;">⚠️ ${escapeHtml(s.error)}</div>` : ""}
        <div class="small-note" style="margin-top:5px;color:#cbd5e1;">${escapeHtml((s.recent_logs || []).slice(-2).join(" | "))}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
          ${isLive ? `<button type="button" class="btn-ghost-sm stop-live-btn" style="color:#fca5a5;">⏹️ Dừng Phát Trực Tiếp</button>` : ""}
          ${s.recorded_mp4_path ? `<button type="button" class="btn-probe open-rec-btn" style="padding:4px 10px;font-size:12px;">📂 Mở Bản Ghi MP4 Đã Lưu</button>` : ""}
        </div>
      `;
      if (isLive) {
        div.querySelector(".stop-live-btn").addEventListener("click", async () => {
          await fetch(`/api/live/${s.stream_id}/stop`, { method: "POST" });
          setTimeout(() => {
            loadLiveSessions();
            refreshVaultData();
          }, 900);
        });
      }
      if (s.recorded_mp4_path) {
        div.querySelector(".open-rec-btn").addEventListener("click", () => revealPathInFinder(s.recorded_mp4_path));
      }
      box.appendChild(div);
    });
  }

  document.getElementById("savePubAccountsBtn").addEventListener("click", async () => {
    const r = await fetch("/api/publisher/accounts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        youtube_access_token: document.getElementById("accYtToken").value.trim(),
        youtube_refresh_token: document.getElementById("accYtRefresh").value.trim(),
        youtube_client_id: document.getElementById("accYtClientId").value.trim(),
        youtube_client_secret: document.getElementById("accYtClientSecret").value.trim(),
        facebook_page_id: document.getElementById("accFbPageId").value.trim(),
        facebook_page_access_token: document.getElementById("accFbToken").value.trim(),
        tiktok_access_token: document.getElementById("accTtToken").value.trim(),
        webhook_url: document.getElementById("accWebhookUrl").value.trim(),
      }),
    });
    if (r.ok) showAppToast("✓ Đã lưu cấu hình tài khoản API đăng tự động!");
  });

  document.getElementById("submitPublishBtn").addEventListener("click", async () => {
    const platforms = [];
    if (document.getElementById("pubYtCheck").checked) platforms.push("youtube");
    if (document.getElementById("pubTtCheck").checked) platforms.push("tiktok");
    if (document.getElementById("pubFbCheck").checked) platforms.push("facebook");
    if (document.getElementById("pubTgCheck").checked) platforms.push("telegram");
    if (document.getElementById("pubWhCheck").checked) platforms.push("webhook");

    const r = await fetch("/api/publisher/post", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        video_path: pubVideoSelect.value,
        title: document.getElementById("pubTitleInput").value.trim() || "Video Mới",
        description: document.getElementById("pubDescInput").value.trim(),
        hashtags: document.getElementById("pubTagsInput").value.trim(),
        platforms,
        schedule_iso: document.getElementById("pubScheduleInput").value || "",
      }),
    });
    const d = await r.json();
    if (!r.ok) return showAppToast(parseApiError(d), true);
    setTimeout(loadPubHistory, 1200);
    loadPubHistory();
  });

  async function loadPubHistory() {
    const r = await fetch("/api/publisher/list");
    if (!r.ok) return;
    const list = await r.json();
    const box = document.getElementById("pubHistoryList");
    box.innerHTML = "";
    list.slice(0, 8).forEach((j) => {
      const div = document.createElement("div");
      div.className = "history-item";
      const resTxt = Object.entries(j.results || {}).map(([k, v]) => `[${k.toUpperCase()}] ${v}`).join(" • ");
      div.innerHTML = `<div class="history-title"></div><div class="history-sub">${j.status.toUpperCase()} ${j.schedule_iso ? "• Hẹn: " + j.schedule_iso : ""} ${resTxt ? "• " + resTxt : ""}</div>`;
      div.firstElementChild.textContent = j.title;
      box.appendChild(div);
    });
  }

  // ===========================================================================
  // 2-WAY TELEGRAM BOT, CHANNEL AUTO-PUBLISHER & PHONE REMOTE CONTROL
  // ===========================================================================
  // Switching rooms must not restore a recipient the user just cleared.
  let telegramDirty = false;
  let telegramRevision = 0;
  function markTelegramEdited() {
    telegramDirty = true;
    telegramRevision++;
  }
  document.getElementById("telegramHubPanel").addEventListener("input", markTelegramEdited);

  function telegramRecipient() {
    const bot_token = document.getElementById("tgBotTokenInput").value.trim();
    const chat_id = document.getElementById("tgChatIdInput").value.trim();
    if (!bot_token || !chat_id) throw new Error("Nhập Bot Token và Chat ID nhận bài trước khi gửi.");
    return { bot_token, chat_id };
  }

  async function saveTelegramConfig() {
    const remote = document.getElementById("tgRemoteBotCheck").checked;
    const raw = document.getElementById("tgAllowedUsersInput").value.trim();
    const ids = raw ? raw.split(",").map(id => id.trim()) : [];
    if (remote && !ids.length) throw new Error("Nhập ít nhất một ID Telegram cá nhân để bật điều khiển từ xa.");
    if (ids.some(id => !/^[1-9]\d*$/.test(id))) {
      throw new Error("Chỉ nhập ID Telegram cá nhân bằng số dương, cách nhau bằng dấu phẩy.");
    }
    const cfg = {
      bot_token: document.getElementById("tgBotTokenInput").value.trim(),
      default_chat_id: document.getElementById("tgChatIdInput").value.trim(),
      allowed_user_ids: [...new Set(ids)].join(","),
      cta_button_text: document.getElementById("tgBtnTextInput").value.trim(),
      cta_button_url: document.getElementById("tgBtnUrlInput").value.trim(),
      remote_bot_enabled: remote,
      auto_compress_over_50mb: document.getElementById("tgAutoCompressCheck").checked,
    };
    if (remote && !cfg.bot_token) throw new Error("Nhập Bot Token để bật điều khiển từ xa.");
    const revision = ++telegramRevision;
    await checkedRequest("/api/telegram/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cfg),
    });
    if (revision !== telegramRevision) throw new Error("Cấu hình đã thay đổi trong khi lưu. Kiểm tra lại trước khi gửi.");
    telegramDirty = false;
  }

  async function loadTelegramHub() {
    const revision = telegramRevision;
    try {
      const [rCfg, rSt] = await Promise.all([fetch("/api/telegram/config"), fetch("/api/telegram/status")]);
      const cfg = rCfg.ok ? await rCfg.json() : null;
      if (cfg && !telegramDirty && revision === telegramRevision) {
        document.getElementById("tgBotTokenInput").value = cfg.bot_token || "";
        document.getElementById("tgChatIdInput").value = cfg.default_chat_id || "";
        document.getElementById("tgBtnTextInput").value = cfg.cta_button_text || "";
        document.getElementById("tgBtnUrlInput").value = cfg.cta_button_url || "";
        document.getElementById("tgRemoteBotCheck").checked = Boolean(cfg.remote_bot_enabled);
        document.getElementById("tgAllowedUsersInput").value = cfg.allowed_user_ids || "";
        document.getElementById("tgAutoCompressCheck").checked = cfg.auto_compress_over_50mb !== false;
      }
      if (rSt.ok) {
        const st = await rSt.json();
        const badge = document.getElementById("tgStatusBadge");
        badge.textContent = st.running
          ? `🟢 Bot 2 chiều đang bật ${st.bot_username || ""}`
          : st.configured
          ? "✈️ Đã lưu cấu hình Bot"
          : "Chưa cấu hình Bot";
        document.getElementById("tgLogsBox").textContent =
          (st.recent_logs || []).slice(-3).join("  •  ") ||
          "💡 Khi bật Bot 2 chiều, bạn có thể nhắn Link Video hoặc /tts từ điện thoại để máy tự xử lý & gửi trả tệp!";
      }
    } catch (_) {}
  }

  async function quickSendFileToTelegram(filePath, defaultTitle, btnEl = null) {
    const orig = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "⏳ Đang gửi...";
    }
    try {
      if (telegramDirty) throw new Error("Hãy lưu cấu hình Telegram ở Phòng 7 trước khi gửi từ Kho Tệp.");
      const { chat_id } = telegramRecipient();
      const r = await fetch("/api/telegram/send-media", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id,
          file_path: filePath,
          caption: `🎬 ${defaultTitle}`,
        }),
      });
      const d = await r.json();
      if (!r.ok) {
        throw new Error(parseApiError(d, "Hãy nhập Telegram Bot Token & Chat ID ở mục Liên Kết Telegram trước!"));
      }
      if (btnEl) {
        btnEl.textContent = "✓ Đã lên Telegram!";
        setTimeout(() => (btnEl.textContent = orig), 2200);
      } else {
        showAppToast(d.message || "✅ Đã gửi thành công!");
      }
    } catch (err) {
      if (btnEl) btnEl.textContent = orig;
      switchWorkspace("livepub", true);
      setTimeout(() => document.getElementById("telegramHubPanel")?.scrollIntoView({ behavior: "smooth", block: "center" }), 140);
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  document.getElementById("tgVerifyBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳...";
    try {
      const r = await fetch("/api/telegram/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bot_token: document.getElementById("tgBotTokenInput").value.trim() }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      showAppToast(`✅ Bot hợp lệ: ${d.name} (${d.username || d.bot_id})`);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("tgDiscoverBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang dò...";
    const box = document.getElementById("tgDiscoveredList");
    box.classList.add("hidden");
    try {
      const r = await fetch("/api/telegram/discover-chats", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bot_token: document.getElementById("tgBotTokenInput").value.trim() }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      const chats = d.chats || [];
      if (!chats.length) {
        return showAppToast("Chưa thấy cuộc trò chuyện nào mới! Hãy mở Telegram nhắn 1 chữ 'hi' vào Bot của bạn (hoặc gửi 1 bài trong Kênh đã thêm Bot làm Admin) rồi bấm lại nút này nhé!", true);
      }
      box.innerHTML = "";
      chats.forEach((c) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "lang-chip active";
        b.textContent = `📌 Chọn [${c.type}] ${c.title} (${c.chat_id})`;
        b.addEventListener("click", () => {
          document.getElementById("tgChatIdInput").value = c.chat_id;
          markTelegramEdited();
        });
        box.appendChild(b);
      });
      box.classList.remove("hidden");
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("tgSaveCfgBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    try {
      await saveTelegramConfig();
      btn.textContent = "✓ Đã lưu cấu hình Telegram!";
      await loadTelegramHub();
      setTimeout(() => (btn.textContent = orig), 2000);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("tgSendTestBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang gửi...";
    try {
      const r = await fetch("/api/telegram/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...telegramRecipient(),
          message: "✅ NovaCut AI Studio đã kết nối thành công với Telegram của bạn!",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      showAppToast(`✅ Đã gửi tin nhắn thử thành công tới Telegram (${d.chat_id})!`);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("tgSendSelectedVidBtn").addEventListener("click", async (e) => {
    const vPath = pubVideoSelect.value;
    if (!vPath) return showAppToast("Hãy chọn 1 Video ở mục '1. Chọn Video từ Kho Tệp cần đăng' phía trên!", true);
    const title = document.getElementById("pubTitleInput").value.trim() || vPath.split(/[\\/]/).pop();
    const desc = document.getElementById("pubDescInput").value.trim();
    const tags = document.getElementById("pubTagsInput").value.trim();
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang đẩy video lên Telegram...";
    try {
      const { chat_id } = telegramRecipient();
      await saveTelegramConfig();
      const r = await fetch("/api/telegram/send-media", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id,
          file_path: vPath,
          caption: [title, desc, tags].filter(Boolean).join("\n\n"),
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      showAppToast(d.message || "✅ Đã gửi thành công!");
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  // ===========================================================================
  // ROOM 4: MULTI-CLIP VIDEO CUTTER, PLAYHEAD SPLITTER, MIDDLE CUTOUT & MERGER
  // ===========================================================================
  const spPreviewVideo = document.getElementById("spPreviewVideo");
  const spPreviewImage = document.getElementById("spPreviewImage");
  const spTimelineStrip = document.getElementById("spTimelineStrip");
  const spClipsList = document.getElementById("spClipsList");
  const spSummaryBadge = document.getElementById("spSummaryBadge");
  const spActiveClipTitle = document.getElementById("spActiveClipTitle");
  const spPlayheadClock = document.getElementById("spPlayheadClock");
  const spUndoBtn = document.getElementById("spUndoBtn");
  const spRedoBtn = document.getElementById("spRedoBtn");

  function fmtSecClock(sec) {
    const v = Math.max(0, Number(sec) || 0);
    const m = Math.floor(v / 60);
    const s = v - m * 60;
    return `${String(m).padStart(2, "0")}:${s.toFixed(2).padStart(5, "0")}`;
  }

  function parseFlexibleSecJs(raw, fallback = null) {
    if (raw === null || raw === undefined) return fallback;
    if (typeof raw === "number") return Number.isFinite(raw) ? Math.max(0, raw) : fallback;
    const s = String(raw).trim().replace(",", ".");
    if (!s || ["end", "het", "đến hết", "den het"].includes(s.toLowerCase())) return fallback;
    if (!s.includes(":")) {
      const n = parseFloat(s);
      return Number.isFinite(n) ? Math.max(0, n) : fallback;
    }
    const parts = s.split(":").map((x) => parseFloat(x.trim()));
    if (parts.some((x) => !Number.isFinite(x))) return fallback;
    if (parts.length === 2) return Math.max(0, parts[0] * 60 + parts[1]);
    if (parts.length === 3) return Math.max(0, parts[0] * 3600 + parts[1] * 60 + parts[2]);
    return fallback;
  }

  function clipEffectiveDuration(cl) {
    if (cl.is_image) return Math.max(0.5, Number(cl.image_duration) || 4.0);
    const st = Math.max(0, Number(cl.start_sec) || 0);
    const et = Math.min(Number(cl.duration) || 0, cl.end_sec > 0 ? Number(cl.end_sec) : Number(cl.duration) || 0);
    const spd = Math.max(0.25, Number(cl.speed) || 1.0);
    return Math.max(0.1, (et - st) / spd);
  }

  function cloneSpClips(arr) {
    return (arr || []).map((c) => ({ ...c }));
  }

  function updateSpUndoButtons() {
    spUndoBtn.disabled = state.spUndoStack.length === 0;
    spUndoBtn.textContent = `↶ Hoàn tác (${state.spUndoStack.length})`;
    spRedoBtn.disabled = state.spRedoStack.length === 0;
    spRedoBtn.textContent = `↷ Làm lại (${state.spRedoStack.length})`;
  }

  function pushSplicerUndo() {
    state.spUndoStack.push({
      clips: cloneSpClips(state.spClips),
      selectedId: state.spSelectedId,
    });
    if (state.spUndoStack.length > 80) state.spUndoStack.shift();
    state.spRedoStack = [];
    updateSpUndoButtons();
  }

  spUndoBtn.addEventListener("click", () => {
    if (!state.spUndoStack.length) return;
    state.spRedoStack.push({ clips: cloneSpClips(state.spClips), selectedId: state.spSelectedId });
    const prev = state.spUndoStack.pop();
    state.spClips = prev.clips;
    state.spSelectedId = prev.selectedId;
    updateSpUndoButtons();
    renderSplicerUI(true);
  });

  spRedoBtn.addEventListener("click", () => {
    if (!state.spRedoStack.length) return;
    state.spUndoStack.push({ clips: cloneSpClips(state.spClips), selectedId: state.spSelectedId });
    const nxt = state.spRedoStack.pop();
    state.spClips = nxt.clips;
    state.spSelectedId = nxt.selectedId;
    updateSpUndoButtons();
    renderSplicerUI(true);
  });

  document.getElementById("spClearAllBtn").addEventListener("click", () => {
    if (!state.spClips.length) return;
    pushSplicerUndo();
    state.spClips = [];
    state.spSelectedId = null;
    spPreviewVideo.pause();
    spPreviewVideo.removeAttribute("src");
    spPreviewImage.classList.add("hidden");
    spPreviewVideo.classList.remove("hidden");
    spActiveClipTitle.textContent = "🎬 Chưa chọn đoạn xem trước";
    spPlayheadClock.textContent = "00:00.00 / 00:00.00";
    renderSplicerUI(false);
  });

  function makeClipObjFromMeta(meta) {
    const dur = Math.max(0.5, Number(meta.duration) || 4.0);
    return {
      id: uid("spc"),
      path: meta.path,
      name: meta.name || meta.path.split(/[\\/]/).pop(),
      is_image: Boolean(meta.is_image),
      duration: dur,
      width: meta.width || 1920,
      height: meta.height || 1080,
      has_audio: Boolean(meta.has_audio),
      size_mb: meta.size_mb || 0,
      thumb_url: meta.thumb_url || "",
      stream_url: meta.stream_url || `/api/storage/stream-abs?path=${encodeURIComponent(meta.path)}`,
      start_sec: 0.0,
      end_sec: Number(dur.toFixed(2)),
      image_duration: 4.0,
      speed: 1.0,
      volume: 1.0,
      muted: false,
      mirror: false,
      vertical_flip: false,
      rotate_deg: 0,
    };
  }

  function getActiveSpClip() {
    return state.spClips.find((c) => c.id === state.spSelectedId) || state.spClips[0] || null;
  }

  function selectSplicerClip(clipId, seekToStart = true) {
    const cl = state.spClips.find((c) => c.id === clipId);
    if (!cl) return;
    state.spSelectedId = cl.id;
    state.spPreviewStopAt = null;
    const idx = state.spClips.indexOf(cl) + 1;
    spActiveClipTitle.textContent = `🎬 Đoạn #${idx}: ${cl.name} (${cl.width}×${cl.height})`;

    if (cl.is_image) {
      spPreviewVideo.pause();
      spPreviewVideo.classList.add("hidden");
      spPreviewImage.src = cl.stream_url;
      spPreviewImage.classList.remove("hidden");
      spPlayheadClock.textContent = `Ảnh tĩnh • ${cl.image_duration.toFixed(1)}s`;
    } else {
      spPreviewImage.classList.add("hidden");
      spPreviewVideo.classList.remove("hidden");
      if (spPreviewVideo.dataset.loadedPath !== cl.path) {
        spPreviewVideo.dataset.loadedPath = cl.path;
        spPreviewVideo.src = cl.stream_url;
      }
      if (seekToStart) {
        const applySeek = () => {
          try {
            spPreviewVideo.currentTime = Math.max(0, cl.start_sec || 0);
          } catch (_) {}
        };
        if (spPreviewVideo.readyState >= 1) applySeek();
        else spPreviewVideo.addEventListener("loadedmetadata", applySeek, { once: true });
      }
    }
    renderSplicerUI(false);
  }

  spPreviewVideo.addEventListener("timeupdate", () => {
    const cur = spPreviewVideo.currentTime || 0;
    const tot = spPreviewVideo.duration || 0;
    spPlayheadClock.textContent = `${fmtSecClock(cur)} / ${fmtSecClock(tot)}`;
    if (state.spPreviewStopAt !== null && cur >= state.spPreviewStopAt) {
      spPreviewVideo.pause();
      state.spPreviewStopAt = null;
    }
  });

  function renderSplicerUI(refreshPlayer = false) {
    if (!state.spSelectedId && state.spClips.length) {
      state.spSelectedId = state.spClips[0].id;
    }
    const totalDur = state.spClips.reduce((acc, c) => acc + clipEffectiveDuration(c), 0);
    spSummaryBadge.textContent = `${state.spClips.length} đoạn • Tổng: ${fmtSecClock(totalDur)}`;

    // 1. Render visual Timeline Strip
    if (!state.spClips.length) {
      spTimelineStrip.innerHTML = `<span class="empty-text" style="margin:auto;">Chưa có đoạn nào — Hãy thêm 1 hoặc nhiều Video / Ảnh ở bên dưới để bắt đầu cắt ghép!</span>`;
      spClipsList.innerHTML = `<p class="empty-text">Chưa có đoạn video/ảnh nào trong danh sách.</p>`;
      return;
    }

    spTimelineStrip.innerHTML = "";
    state.spClips.forEach((cl, idx) => {
      const eff = clipEffectiveDuration(cl);
      const blk = document.createElement("div");
      blk.className = `sp-tl-block ${cl.id === state.spSelectedId ? "active" : ""}`;
      blk.style.flex = `${Math.max(1, Math.min(8, eff))} 1 88px`;
      blk.innerHTML = `
        <div class="sp-tl-title">#${idx + 1} ${cl.name}</div>
        <div class="sp-tl-dur">${cl.is_image ? `🖼️ ${eff.toFixed(1)}s` : `✂️ ${cl.start_sec.toFixed(1)}s → ${cl.end_sec.toFixed(1)}s (${eff.toFixed(1)}s)`}</div>
      `;
      blk.addEventListener("click", () => selectSplicerClip(cl.id, true));
      spTimelineStrip.appendChild(blk);
    });

    // 2. Render Editable Multi-Clip Cards
    spClipsList.innerHTML = "";
    state.spClips.forEach((cl, idx) => {
      const eff = clipEffectiveDuration(cl);
      const card = document.createElement("div");
      card.className = `sp-clip-card ${cl.id === state.spSelectedId ? "active" : ""}`;
      card.innerHTML = `
        <div class="sp-clip-thumb-wrap">
          ${cl.thumb_url ? `<img src="${cl.thumb_url}" alt="thumb" />` : `<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;color:#64748b;font-size:22px;">🎞️</div>`}
          <span class="sp-clip-idx">#${idx + 1}</span>
          <span class="sp-clip-dur-badge">${eff.toFixed(2)}s</span>
        </div>
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong style="font-size:12.8px;color:#f1f5f9;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" class="sp-c-name"></strong>
            <div style="display:flex;gap:4px;flex-wrap:wrap;">
              <button type="button" class="btn-ghost-sm sp-c-play" title="Xem & chọn đoạn này">▶️ Xem</button>
              <button type="button" class="btn-ghost-sm sp-c-up" ${idx === 0 ? "disabled" : ""} title="Đưa lên trước">⬆️</button>
              <button type="button" class="btn-ghost-sm sp-c-down" ${idx === state.spClips.length - 1 ? "disabled" : ""} title="Đưa xuống sau">⬇️</button>
              <button type="button" class="btn-ghost-sm sp-c-dup" title="Nhân bản đoạn này">📋</button>
              <button type="button" class="btn-ghost-sm sp-c-del" style="color:#fda4af;" title="Xoá đoạn này">🗑️</button>
            </div>
          </div>
          ${
            cl.is_image
              ? `<div class="sp-clip-grid">
                   <div><label class="small-note">🖼️ Thời lượng ảnh (giây)</label><input type="number" step="0.5" min="0.5" max="60" class="sp-c-imgdur" value="${cl.image_duration}" /></div>
                   <div style="display:flex;align-items:end;"><label class="check-item"><input type="checkbox" class="sp-c-mirror" ${cl.mirror ? "checked" : ""} /><span>↔️ Lật ngang</span></label></div>
                 </div>`
              : `<div class="sp-clip-grid">
                   <div><label class="small-note">Từ (giây / mm:ss)</label><input type="text" class="sp-c-in" value="${cl.start_sec.toFixed(2)}" /></div>
                   <div><label class="small-note">Đến (tối đa ${cl.duration.toFixed(1)}s)</label><input type="text" class="sp-c-out" value="${cl.end_sec.toFixed(2)}" /></div>
                   <div><label class="small-note">⚡ Tốc độ</label>
                     <select class="sp-c-spd">
                       ${[0.5, 0.75, 1.0, 1.1, 1.25, 1.5, 2.0].map((v) => `<option value="${v}" ${Math.abs(cl.speed - v) < 0.02 ? "selected" : ""}>${v}x</option>`).join("")}
                     </select>
                   </div>
                   <div><label class="small-note">🔊 Âm lượng (%)</label><input type="number" min="0" max="200" step="10" class="sp-c-vol" value="${Math.round((cl.muted ? 0 : cl.volume) * 100)}" /></div>
                 </div>
                 <div style="display:flex;gap:10px;margin-top:6px;flex-wrap:wrap;align-items:center;">
                   <label class="check-item"><input type="checkbox" class="sp-c-mute" ${cl.muted ? "checked" : ""} /><span>🔇 Tắt tiếng</span></label>
                   <label class="check-item"><input type="checkbox" class="sp-c-mirror" ${cl.mirror ? "checked" : ""} /><span>↔️ Lật ngang</span></label>
                   <label class="check-item"><input type="checkbox" class="sp-c-vflip" ${cl.vertical_flip ? "checked" : ""} /><span>↕️ Lật dọc</span></label>
                   <select class="sp-c-rot" style="max-width:125px;padding:3px 6px;font-size:11.5px;">
                     ${[
                       [0, "🔄 Xoay: 0°"],
                       [90, "↻ Xoay Phải 90°"],
                       [180, "🔄 Xoay 180°"],
                       [270, "↺ Xoay Trái 90°"],
                     ]
                       .map(([deg, lbl]) => `<option value="${deg}" ${Number(cl.rotate_deg || 0) === deg ? "selected" : ""}>${lbl}</option>`)
                       .join("")}
                   </select>
                 </div>`
          }
        </div>
      `;
      card.querySelector(".sp-c-name").textContent = cl.name;
      card.querySelector(".sp-clip-thumb-wrap").addEventListener("click", () => selectSplicerClip(cl.id, true));
      card.querySelector(".sp-c-play").addEventListener("click", () => {
        selectSplicerClip(cl.id, true);
        if (!cl.is_image) {
          state.spPreviewStopAt = cl.end_sec;
          spPreviewVideo.playbackRate = cl.speed || 1.0;
          spPreviewVideo.play().catch(() => {});
        }
      });
      card.querySelector(".sp-c-up").addEventListener("click", () => {
        if (idx === 0) return;
        pushSplicerUndo();
        const tmp = state.spClips[idx - 1];
        state.spClips[idx - 1] = state.spClips[idx];
        state.spClips[idx] = tmp;
        renderSplicerUI(false);
      });
      card.querySelector(".sp-c-down").addEventListener("click", () => {
        if (idx >= state.spClips.length - 1) return;
        pushSplicerUndo();
        const tmp = state.spClips[idx + 1];
        state.spClips[idx + 1] = state.spClips[idx];
        state.spClips[idx] = tmp;
        renderSplicerUI(false);
      });
      card.querySelector(".sp-c-dup").addEventListener("click", () => {
        pushSplicerUndo();
        const copy = { ...cl, id: uid("spc") };
        state.spClips.splice(idx + 1, 0, copy);
        state.spSelectedId = copy.id;
        renderSplicerUI(false);
      });
      card.querySelector(".sp-c-del").addEventListener("click", () => {
        pushSplicerUndo();
        state.spClips.splice(idx, 1);
        if (state.spSelectedId === cl.id) {
          state.spSelectedId = state.spClips[Math.min(idx, state.spClips.length - 1)]?.id || null;
        }
        renderSplicerUI(true);
      });

      const mirrorChk = card.querySelector(".sp-c-mirror");
      if (mirrorChk) {
        mirrorChk.addEventListener("change", (e) => {
          pushSplicerUndo();
          cl.mirror = e.target.checked;
        });
      }
      const vflipChk = card.querySelector(".sp-c-vflip");
      if (vflipChk) {
        vflipChk.addEventListener("change", (e) => {
          pushSplicerUndo();
          cl.vertical_flip = e.target.checked;
        });
      }
      const rotSel = card.querySelector(".sp-c-rot");
      if (rotSel) {
        rotSel.addEventListener("change", (e) => {
          pushSplicerUndo();
          cl.rotate_deg = parseInt(e.target.value || "0", 10);
        });
      }

      if (cl.is_image) {
        card.querySelector(".sp-c-imgdur").addEventListener("change", (e) => {
          pushSplicerUndo();
          cl.image_duration = Math.max(0.5, Math.min(60, parseFloat(e.target.value) || 4.0));
          renderSplicerUI(false);
        });
      } else {
        card.querySelector(".sp-c-in").addEventListener("change", (e) => {
          const v = parseFlexibleSecJs(e.target.value, cl.start_sec);
          pushSplicerUndo();
          cl.start_sec = Math.max(0, Math.min(cl.end_sec - 0.15, v));
          renderSplicerUI(false);
        });
        card.querySelector(".sp-c-out").addEventListener("change", (e) => {
          const v = parseFlexibleSecJs(e.target.value, cl.duration);
          pushSplicerUndo();
          cl.end_sec = Math.min(cl.duration, Math.max(cl.start_sec + 0.15, v));
          renderSplicerUI(false);
        });
        card.querySelector(".sp-c-spd").addEventListener("change", (e) => {
          pushSplicerUndo();
          cl.speed = parseFloat(e.target.value) || 1.0;
          renderSplicerUI(false);
        });
        card.querySelector(".sp-c-vol").addEventListener("change", (e) => {
          pushSplicerUndo();
          const pct = Math.max(0, Math.min(200, parseFloat(e.target.value) || 0));
          cl.volume = pct / 100.0;
          cl.muted = pct === 0;
          renderSplicerUI(false);
        });
        card.querySelector(".sp-c-mute").addEventListener("change", (e) => {
          pushSplicerUndo();
          cl.muted = e.target.checked;
          renderSplicerUI(false);
        });
      }

      spClipsList.appendChild(card);
    });

    if (refreshPlayer && state.spSelectedId) {
      selectSplicerClip(state.spSelectedId, false);
    }
  }

  async function addPathToSplicer(absPath) {
    if (!absPath) return;
    const r = await fetch("/api/splicer/probe-path", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: absPath }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(parseApiError(d, "Không đọc được tệp đã chọn."));
    pushSplicerUndo();
    const obj = makeClipObjFromMeta(d);
    state.spClips.push(obj);
    selectSplicerClip(obj.id, true);
  }

  async function sendVideoToSplicer(absPath) {
    switchWorkspace("splicer", true);
    if (!absPath) return;
    try {
      await addPathToSplicer(absPath);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    }
  }

  document.getElementById("edOpenSplicerBtn").addEventListener("click", async () => {
    const curPath = (await ensureEditorServerVideoPath().catch(() => "")) || edVaultVideoSelect.value || "";
    sendVideoToSplicer(curPath);
  });

  // Vault Search & Temp Cache Cleaner
  document.getElementById("vaultSearchInput").addEventListener("input", () => renderVaultGrid());
  document.getElementById("vaultClearCatBtn").addEventListener("click", async () => {
    const category = state.vaultFilter || null;
    const catName = category ? `ngăn "${category}"` : "TẤT CẢ các ngăn trong Kho Tệp";
    const ok = await openCustomConfirmModal(
      `🗑️ Xoá sạch tệp trong ${catName}?`,
      `Xóa vĩnh viễn mọi tệp trong ${catName}, bao gồm các trang khác và tệp không khớp với từ khóa tìm kiếm.`,
      "🗑️ Xoá sạch ngay"
    );
    if (!ok) return;
    try {
      const d = await checkedRequest("/api/storage/clear-category", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category }),
      });
      showAppToast(`✓ Đã xoá ${d.deleted_count} tệp!`);
      await refreshVaultData();
      await loadDownloadsList();
    } catch (err) {
      showAppToast(err.message, true);
    }
  });
  document.getElementById("vaultCleanCacheBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang dọn...";
    try {
      const r = await fetch("/api/storage/clean-cache", { method: "POST" });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      btn.textContent = `✓ Đã dọn ${d.freed_mb} MB!`;
      await refreshVaultData();
      setTimeout(() => (btn.textContent = orig), 2200);
    } catch (err) {
      btn.textContent = orig;
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  // Split-Screen & Picture-in-Picture Simultaneous Dual-Video Compositor
  document.getElementById("ssRunBtn").addEventListener("click", async (e) => {
    const v1 = ssVid1Select.value || getActiveSpClip()?.path || "";
    const v2 = ssVid2Select.value || state.spClips[1]?.path || "";
    if (!v1 || !v2) {
      return showAppToast("Hãy chọn đủ Video 1 (Chính) và Video 2 (Phụ / Cam PiP) từ ô chọn hoặc thêm 2 video lên Bàn Cắt Ghép!", true);
    }
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang ghép đôi 2 màn hình chạy song song...";
    const outBox = document.getElementById("ssResultBox");
    outBox.classList.add("hidden");
    try {
      const r = await fetch("/api/extras/split-screen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video1_path: v1,
          video2_path: v2,
          layout: document.getElementById("ssLayoutSelect").value,
          audio_source: document.getElementById("ssAudioSelect").value,
          duration_mode: "match_video1",
          title: "Video_GhepDoiManHinh",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      outBox.innerHTML = `
        <video controls playsinline src="${d.stream_url}&t=${Date.now()}" style="width:100%;max-height:300px;border-radius:9px;background:#000;"></video>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">
          <a class="btn-download-main" href="${d.download_url}" download>⬇️ Tải Video Ghép Đôi (${d.name})</a>
          <button type="button" class="btn-ghost-sm ss-find">📂 Mở thư mục</button>
          <button type="button" class="btn-send-tr ss-edit">✂️ Đưa Sang Phòng Edit</button>
        </div>
      `;
      outBox.querySelector(".ss-find").addEventListener("click", () => revealPathInFinder(d.saved_path));
      outBox.querySelector(".ss-edit").addEventListener("click", () => sendVideoToEditor(d.saved_path, d.stream_url, d.name));
      outBox.classList.remove("hidden");
      refreshVaultData();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  // Quick 1-Click Utilities in Editor: High-Color GIF, Reverse Video, Smart Zalo/Web Compressor
  async function triggerQuickEditorUtil(utilMode, btnEl, busyText) {
    const orig = btnEl.textContent;
    btnEl.disabled = true;
    const banner = document.getElementById("edStemResultBanner");
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video ở trên trước khi chạy tiện ích này!");
      btnEl.textContent = busyText;
      const r = await fetch("/api/extras/quick-util", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_path: vp,
          utility: utilMode,
          start_time: document.getElementById("edTrimStart").value.trim() || null,
          end_time: document.getElementById("edTrimEnd").value.trim() || null,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      banner.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <span>✅ Đã xuất xong: <strong>${d.name}</strong> (${d.orig_mb} MB → <strong>${d.new_mb} MB</strong>)</span>
          <div style="display:flex;gap:6px;">
            <a class="btn-ghost-sm" href="${d.download_url}" download>⬇️ Tải Về</a>
            <button type="button" class="btn-ghost-sm qu-find">📂 Thư mục</button>
          </div>
        </div>
      `;
      banner.querySelector(".qu-find").addEventListener("click", () => revealPathInFinder(d.saved_path));
      banner.classList.remove("hidden");
      refreshVaultData();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = orig;
    }
  }

  document.getElementById("edMakeGifBtn").addEventListener("click", (e) =>
    triggerQuickEditorUtil("gif", e.currentTarget, "⏳ Đang tạo .GIF nét cao...")
  );
  document.getElementById("edReverseVideoBtn").addEventListener("click", (e) =>
    triggerQuickEditorUtil("reverse", e.currentTarget, "⏳ Đang tua ngược...")
  );
  document.getElementById("edCompressLightBtn").addEventListener("click", (e) =>
    triggerQuickEditorUtil("compress_light", e.currentTarget, "⏳ Đang nén siêu nhẹ...")
  );

  // Viral Click-Magnet Thumbnail Designer (16:9 YT / 9:16 TikTok / 4:5 FB)
  document.getElementById("thUsePlayheadBtn").addEventListener("click", () => {
    const pv = document.getElementById("edPreviewVideo");
    document.getElementById("thTimeSecInput").value = (pv?.currentTime || 0).toFixed(2);
  });

  document.getElementById("thGenerateBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    const resArea = document.getElementById("thResultArea");
    try {
      const vp = await ensureEditorServerVideoPath();
      if (!vp) throw new Error("Hãy chọn 1 Video ở trên để trích xuất khung hình làm Ảnh Bìa Thumbnail!");
      btn.textContent = "⏳ Đang thiết kế Ảnh Bìa...";
      const r = await fetch("/api/extras/thumbnail", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          media_path: vp,
          timestamp_sec: parseFloat(document.getElementById("thTimeSecInput").value) || 1.0,
          aspect_ratio: document.getElementById("thAspectSelect").value,
          headline: document.getElementById("thHeadlineInput").value.trim(),
          sub_headline: document.getElementById("thSubInput").value.trim(),
          badge_text: document.getElementById("thBadgeInput").value.trim(),
          theme: document.getElementById("thThemeSelect").value,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      resArea.innerHTML = `
        <div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap;">
          <img src="${d.stream_url}&t=${Date.now()}" alt="Thumbnail" style="max-height:220px;max-width:100%;border-radius:10px;border:1.5px solid rgba(250,204,21,0.6);" />
          <div style="display:flex;flex-direction:column;gap:8px;">
            <strong style="color:#fef08a;">✅ Ảnh Bìa Thumbnail (${d.width}×${d.height}): ${d.name}</strong>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <a class="btn-download-main" href="${d.download_url}" download>⬇️ Tải Ảnh Bìa (.JPG)</a>
              <button type="button" class="btn-probe th-mac">💾 Lưu Về Downloads</button>
              <button type="button" class="btn-ghost th-find">📂 Mở thư mục</button>
              <button type="button" class="btn-send-tr th-to-sp">🎞️ Chèn Làm Ảnh Mở Đầu Ở Bàn Cắt Ghép</button>
            </div>
          </div>
        </div>
      `;
      resArea.querySelector(".th-mac").addEventListener("click", (ev) => saveToMacDownloads(d.saved_path, ev.target));
      resArea.querySelector(".th-find").addEventListener("click", () => revealPathInFinder(d.saved_path));
      resArea.querySelector(".th-to-sp").addEventListener("click", () => sendVideoToSplicer(d.saved_path));
      resArea.classList.remove("hidden");
      refreshVaultData();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btnElReset();
    }
    function btnElReset() {
      btn.textContent = orig;
    }
  });

  // Ingestion 1: Upload 1 or multiple Video / Image files
  const spFilesInput = document.getElementById("spFilesInput");
  document.getElementById("spAddFilesBtn").addEventListener("click", () => spFilesInput.click());
  spFilesInput.addEventListener("change", async () => {
    const files = Array.from(spFilesInput.files || []);
    if (!files.length) return;
    const btn = document.getElementById("spAddFilesBtn");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = `⏳ Đang nạp ${files.length} tệp...`;
    try {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      const r = await fetch("/api/splicer/upload-clips", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      pushSplicerUndo();
      let lastId = null;
      (d.clips || []).forEach((meta) => {
        const obj = makeClipObjFromMeta(meta);
        state.spClips.push(obj);
        lastId = obj.id;
      });
      if (lastId) selectSplicerClip(lastId, true);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
      spFilesInput.value = "";
    }
  });

  // Ingestion 2: Native file picker
  document.getElementById("spPickBigFileBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const d = await pickLocalVideo();
      if (d.picked && d.abs_path) {
        await addPathToSplicer(d.abs_path);
      }
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
    }
  });

  // Ingestion 3: Add from Vault Dropdown
  document.getElementById("spAddFromVaultBtn").addEventListener("click", async () => {
    if (!spVaultSelect.value) return showAppToast("Hãy chọn 1 Video từ Kho Tệp bên trái trước!", true);
    try {
      await addPathToSplicer(spVaultSelect.value);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    }
  });

  // Ingestion 4: Import Video from URL
  document.getElementById("spImportUrlBtn").addEventListener("click", async (e) => {
    const inp = document.getElementById("spUrlInput");
    const url = inp.value.trim();
    if (!url) return showAppToast("Vui lòng dán đường dẫn video (YouTube, TikTok, FB...)!", true);
    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang tải...";
    try {
      const r = await fetch("/api/splicer/import-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      pushSplicerUndo();
      const obj = makeClipObjFromMeta(d);
      state.spClips.push(obj);
      inp.value = "";
      selectSplicerClip(obj.id, true);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  // Live Scrubber Controls: Set IN, Set OUT, Split at Playhead, Preview Trim, Duplicate
  document.getElementById("spSetInBtn").addEventListener("click", () => {
    const cl = getActiveSpClip();
    if (!cl || cl.is_image) return showAppToast("Hãy chọn 1 đoạn video để đặt Điểm Đầu (IN)!", true);
    const cur = Number((spPreviewVideo.currentTime || 0).toFixed(2));
    if (cur >= cl.end_sec - 0.15) return showAppToast(`Điểm Đầu (${cur}s) phải nhỏ hơn Điểm Cuối (${cl.end_sec}s)!`, true);
    pushSplicerUndo();
    cl.start_sec = cur;
    renderSplicerUI(false);
  });

  document.getElementById("spSetOutBtn").addEventListener("click", () => {
    const cl = getActiveSpClip();
    if (!cl || cl.is_image) return showAppToast("Hãy chọn 1 đoạn video để đặt Điểm Cuối (OUT)!", true);
    const cur = Number((spPreviewVideo.currentTime || 0).toFixed(2));
    if (cur <= cl.start_sec + 0.15) return showAppToast(`Điểm Cuối (${cur}s) phải lớn hơn Điểm Đầu (${cl.start_sec}s)!`, true);
    pushSplicerUndo();
    cl.end_sec = Math.min(cl.duration, cur);
    renderSplicerUI(false);
  });

  document.getElementById("spSplitPlayheadBtn").addEventListener("click", () => {
    const cl = getActiveSpClip();
    if (!cl || cl.is_image) return showAppToast("Hãy chọn 1 đoạn video đang phát để chẻ đôi!", true);
    let cutAt = Number((spPreviewVideo.currentTime || 0).toFixed(2));
    if (cutAt <= cl.start_sec + 0.2 || cutAt >= cl.end_sec - 0.2) {
      cutAt = Number(((cl.start_sec + cl.end_sec) / 2).toFixed(2));
    }
    if (cutAt <= cl.start_sec + 0.15 || cutAt >= cl.end_sec - 0.15) {
      return showAppToast("Đoạn hiện tại quá ngắn để chẻ đôi thêm.", true);
    }
    pushSplicerUndo();
    const idx = state.spClips.indexOf(cl);
    const secondHalf = {
      ...cl,
      id: uid("spc"),
      start_sec: cutAt,
      end_sec: cl.end_sec,
    };
    cl.end_sec = cutAt;
    state.spClips.splice(idx + 1, 0, secondHalf);
    state.spSelectedId = secondHalf.id;
    renderSplicerUI(false);
  });

  document.getElementById("spPreviewTrimBtn").addEventListener("click", () => {
    const cl = getActiveSpClip();
    if (!cl || cl.is_image) return;
    spPreviewVideo.currentTime = cl.start_sec;
    spPreviewVideo.playbackRate = cl.speed || 1.0;
    state.spPreviewStopAt = cl.end_sec;
    spPreviewVideo.play().catch(() => {});
  });

  document.getElementById("spDuplicateClipBtn").addEventListener("click", () => {
    const cl = getActiveSpClip();
    if (!cl) return;
    pushSplicerUndo();
    const idx = state.spClips.indexOf(cl);
    const dup = { ...cl, id: uid("spc") };
    state.spClips.splice(idx + 1, 0, dup);
    state.spSelectedId = dup.id;
    renderSplicerUI(false);
  });

  // Middle Cutout (Khoét vứt bỏ khúc thừa ở giữa, giữ lại phần Đầu + phần Cuối nối khít)
  document.getElementById("spCaptureMidStartBtn").addEventListener("click", () => {
    document.getElementById("spCutMidStartInput").value = (spPreviewVideo.currentTime || 0).toFixed(2);
  });
  document.getElementById("spCaptureMidEndBtn").addEventListener("click", () => {
    document.getElementById("spCutMidEndInput").value = (spPreviewVideo.currentTime || 0).toFixed(2);
  });
  document.getElementById("spRunCutoutMiddleBtn").addEventListener("click", () => {
    const cl = getActiveSpClip();
    if (!cl || cl.is_image) return showAppToast("Hãy chọn 1 đoạn video trên Bàn Cắt Ghép trước!", true);
    const mStart = parseFlexibleSecJs(document.getElementById("spCutMidStartInput").value, null);
    const mEnd = parseFlexibleSecJs(document.getElementById("spCutMidEndInput").value, null);
    if (mStart === null || mEnd === null || mEnd <= mStart + 0.1) {
      return showAppToast("Vui lòng nhập mốc 'Bỏ từ' và 'Đến' hợp lệ (Mốc Đến > Mốc Bỏ từ)!", true);
    }
    if (mStart < cl.start_sec || mEnd > cl.end_sec) {
      return showAppToast(`Khoảng cần khoét bỏ (${mStart.toFixed(2)}s → ${mEnd.toFixed(2)}s) phải nằm trong phạm vi đoạn đang chọn (${cl.start_sec.toFixed(2)}s → ${cl.end_sec.toFixed(2)}s)!`, true);
    }
    pushSplicerUndo();
    const idx = state.spClips.indexOf(cl);
    const replacements = [];
    if (mStart - cl.start_sec >= 0.2) {
      replacements.push({ ...cl, id: uid("spc"), start_sec: cl.start_sec, end_sec: Number(mStart.toFixed(2)) });
    }
    if (cl.end_sec - mEnd >= 0.2) {
      replacements.push({ ...cl, id: uid("spc"), start_sec: Number(mEnd.toFixed(2)), end_sec: cl.end_sec });
    }
    if (!replacements.length) {
      return showAppToast("Khoảng bỏ đã bao trùm hết cả đoạn — hãy dùng nút 🗑️ Xoá đoạn nếu muốn bỏ toàn bộ!", true);
    }
    state.spClips.splice(idx, 1, ...replacements);
    state.spSelectedId = replacements[0].id;
    document.getElementById("spCutMidStartInput").value = "";
    document.getElementById("spCutMidEndInput").value = "";
    renderSplicerUI(true);
  });

  // Sliders & BGM Controls
  document.getElementById("spTransDurRange").addEventListener("input", (e) => {
    document.getElementById("spTransDurLbl").textContent = `${(parseInt(e.target.value, 10) / 100).toFixed(2)}s`;
  });
  document.getElementById("spBgmVolRange").addEventListener("input", (e) => {
    document.getElementById("spBgmVolLbl").textContent = `${e.target.value}%`;
  });
  const spBgmFileInput = document.getElementById("spBgmFileInput");
  spBgmFileInput.addEventListener("change", () => {
    state.spUploadedBgmPath = "";
    if (spBgmFileInput.files.length) spBgmVaultSelect.value = "";
  });
  spBgmVaultSelect.addEventListener("change", () => {
    state.spUploadedBgmPath = "";
    if (spBgmVaultSelect.value) spBgmFileInput.value = "";
  });
  document.getElementById("spBgmClearBtn").addEventListener("click", () => {
    document.getElementById("spBgmFileInput").value = "";
    spBgmVaultSelect.value = "";
    state.spUploadedBgmPath = "";
  });

  // Splicer Persistent Brand Logo Upload
  const spLogoFileInput = document.getElementById("spLogoFileInput");
  document.getElementById("spPickLogoBtn").addEventListener("click", () => spLogoFileInput.click());
  spLogoFileInput.addEventListener("change", async () => {
    const f = spLogoFileInput.files?.[0];
    if (!f) return;
    try {
      const fd = new FormData();
      fd.append("logo", f);
      const r = await fetch("/api/editor/upload-logo", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      state.spUploadedLogoPath = d.logo_path;
      document.getElementById("spLogoNameLbl").textContent = `✓ Đã gắn Logo: ${f.name}`;
      document.getElementById("spClearLogoBtn").classList.remove("hidden");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      spLogoFileInput.value = "";
    }
  });
  document.getElementById("spClearLogoBtn").addEventListener("click", () => {
    state.spUploadedLogoPath = "";
    document.getElementById("spLogoNameLbl").textContent = "";
    document.getElementById("spClearLogoBtn").classList.add("hidden");
  });
  document.getElementById("spLogoScaleRange").addEventListener("input", (e) => {
    document.getElementById("spLogoScaleLbl").textContent = `${e.target.value}%`;
  });

  // Start Multi-Clip Render & Merge Job
  document.getElementById("spCancelJobBtn").addEventListener("click", async () => {
    if (!state.activeSpJobId) return;
    await fetch(`/api/splicer/jobs/${state.activeSpJobId}/cancel`, { method: "POST" });
  });

  document.getElementById("spRunMergeBtn").addEventListener("click", async (e) => {
    if (!state.spClips.length) return showAppToast("Hãy thêm ít nhất 1 đoạn Video hoặc Ảnh vào Bàn Cắt Ghép trước!", true);
    const btn = e.currentTarget;
    btn.disabled = true;

    try {
      let bgmPath = spBgmVaultSelect.value || state.spUploadedBgmPath || "";
      const bgmFile = document.getElementById("spBgmFileInput").files?.[0];
      if (bgmFile) {
        const fdBgm = new FormData();
        fdBgm.append("file", bgmFile);
        const rBgm = await fetch("/api/splicer/upload-bgm", { method: "POST", body: fdBgm });
        const dBgm = await rBgm.json();
        if (!rBgm.ok) throw new Error(parseApiError(dBgm));
        bgmPath = dBgm.bgm_path;
        state.spUploadedBgmPath = bgmPath;
      }

      const payload = {
        title: document.getElementById("spTitleInput").value.trim() || "Video_CatGhep_HoanChinh",
        engine_mode: document.getElementById("spEngineModeSelect").value,
        aspect_ratio: document.getElementById("spAspectSelect").value,
        fit_mode: document.getElementById("spFitModeSelect").value,
        resolution: document.getElementById("spResSelect").value,
        transition: document.getElementById("spTransitionSelect").value,
        transition_dur: parseInt(document.getElementById("spTransDurRange").value, 10) / 100.0,
        bgm_path: bgmPath,
        bgm_volume: parseInt(document.getElementById("spBgmVolRange").value, 10) / 100.0,
        normalize_audio: document.getElementById("spLoudnormCheck").checked,
        logo_path: state.spUploadedLogoPath || "",
        logo_position: document.getElementById("spLogoPosSelect").value,
        logo_scale_pct: parseInt(document.getElementById("spLogoScaleRange").value || "15", 10),
        clips: state.spClips.map((c) => ({
          clip_id: c.id,
          path: c.path,
          label: c.name,
          start_time: c.start_sec,
          end_time: c.end_sec,
          image_duration: c.image_duration,
          speed: c.speed,
          volume: c.volume,
          muted: c.muted,
          mirror: c.mirror,
          vertical_flip: Boolean(c.vertical_flip),
          rotate_deg: c.rotate_deg || 0,
        })),
      };

      const r = await fetch("/api/splicer/render", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(parseApiError(j));

      state.activeSpJobId = j.job_id;
      const resCard = document.getElementById("spResultCard");
      resCard.classList.remove("hidden");
      document.getElementById("spDoneArea").classList.add("hidden");
      document.getElementById("spCancelJobBtn").classList.remove("hidden");
      document.getElementById("spStatusTitle").textContent = "⏳ Đang cắt & ghép nối video...";
      document.getElementById("spStatusMsg").textContent = j.message;
      document.getElementById("spProgressPct").textContent = `${j.progress}%`;
      document.getElementById("spProgressFill").style.width = `${j.progress}%`;
      resCard.scrollIntoView({ behavior: "smooth", block: "center" });

      if (state.spPollTimer) clearInterval(state.spPollTimer);
      state.spPollTimer = setInterval(async () => {
        const pr = await fetch(`/api/splicer/jobs/${j.job_id}`);
        if (!pr.ok) {
          clearInterval(state.spPollTimer);
          btn.disabled = false;
          return;
        }
        const st = await pr.json();
        document.getElementById("spStatusMsg").textContent = st.message;
        document.getElementById("spProgressPct").textContent = `${st.progress}%`;
        document.getElementById("spProgressFill").style.width = `${st.progress}%`;

        if (st.status === "completed") {
          clearInterval(state.spPollTimer);
          btn.disabled = false;
          document.getElementById("spCancelJobBtn").classList.add("hidden");
          document.getElementById("spStatusTitle").textContent = "✅ Xuất Video Cắt Ghép Thành Công!";
          document.getElementById("spDoneArea").classList.remove("hidden");

          const rv = document.getElementById("spResultVideo");
          rv.src = `${st.stream_url}&t=${Date.now()}`;
          document.getElementById("spDlMp4Btn").href = st.download_url;
          document.getElementById("spSaveMacBtn").onclick = (ev) => saveToMacDownloads(st.saved_path, ev.target);
          document.getElementById("spRevealFinderBtn").onclick = () => revealPathInFinder(st.saved_path);
          document.getElementById("spSendToEditorBtn").onclick = () =>
            sendVideoToEditor(st.saved_path, st.stream_url, st.title || "Video đã cắt ghép");
          document.getElementById("spSendToNarratorBtn").onclick = () =>
            sendVideoToNarrator(st.saved_path, st.title || "Video đã cắt ghép");
          refreshVaultData();
        } else if (st.status === "failed" || st.status === "cancelled") {
          clearInterval(state.spPollTimer);
          btn.disabled = false;
          document.getElementById("spCancelJobBtn").classList.add("hidden");
          document.getElementById("spStatusTitle").textContent =
            st.status === "cancelled" ? "⏹️ Đã dừng xuất" : "❌ Cắt ghép thất bại";
          document.getElementById("spStatusMsg").textContent = st.error || st.message;
        }
      }, 550);
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
      btn.disabled = false;
    }
  });


  // Batch Episode Splitter (Chia nhỏ 1 video dài thành nhiều tập đều nhau)
  const spSplitModeSelect = document.getElementById("spSplitModeSelect");
  spSplitModeSelect.addEventListener("change", () => {
    const byParts = spSplitModeSelect.value === "by_parts";
    document.getElementById("spSplitValLabel").textContent = byParts
      ? "Tổng số phần muốn chia đều (VD: 3 phần)"
      : "Số giây mỗi tập (VD: 60s)";
    document.getElementById("spSplitValInput").value = byParts ? "3" : "60";
  });

  document.getElementById("spRunBatchSplitBtn").addEventListener("click", async (e) => {
    const cl = getActiveSpClip();
    const targetPath = (cl && !cl.is_image ? cl.path : "") || spVaultSelect.value;
    if (!targetPath) return showAppToast("Hãy thêm hoặc chọn 1 đoạn Video trên Bàn Cắt Ghép trước để chia nhỏ thành nhiều tập!", true);

    const btn = e.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang chia nhỏ thành các tập .MP4...";
    const outBox = document.getElementById("spBatchSplitResult");
    outBox.classList.add("hidden");

    try {
      const mode = spSplitModeSelect.value;
      const val = Math.max(2, parseFloat(document.getElementById("spSplitValInput").value) || 60);
      const r = await fetch("/api/splicer/batch-split", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_path: targetPath,
          split_mode: mode,
          segment_seconds: mode === "by_seconds" ? Math.max(3, val) : 60,
          num_parts: mode === "by_parts" ? Math.round(val) : 3,
          fast_stream_copy: document.getElementById("spSplitFastCheck").checked,
          title_prefix: document.getElementById("spSplitPrefixInput").value.trim(),
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));

      outBox.innerHTML = `<div style="color:#6ee7b7;font-weight:700;font-size:12.5px;">✅ Đã chia xong thành ${d.count} tập lưu vào Kho Tệp:</div>`;
      (d.parts || []).forEach((pt) => {
        const row = document.createElement("div");
        row.className = "layer-row";
        row.innerHTML = `
          <span><strong>Tập ${pt.part}:</strong> ${pt.name} (${pt.duration}s)</span>
          <div class="layer-actions">
            <a class="btn-ghost-sm" href="${pt.download_url}" download>⬇️ Tải</a>
            <button type="button" class="btn-ghost-sm pt-find">📂 Thư mục</button>
            <button type="button" class="btn-ghost-sm pt-add">➕ Đưa lên Timeline</button>
          </div>
        `;
        row.querySelector(".pt-find").addEventListener("click", () => revealPathInFinder(pt.saved_path));
        row.querySelector(".pt-add").addEventListener("click", () => addPathToSplicer(pt.saved_path));
        outBox.appendChild(row);
      });
      outBox.classList.remove("hidden");
      refreshVaultData();
    } catch (err) {
      showAppToast(err.message || "Đã xảy ra lỗi xử lý.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  // ===========================================================================
  // BOOT & INITIALIZATION
  // ===========================================================================
  async function loadLatestBatchReadOnly() {
    try {
      const r = await fetch("/api/memory/batches");
      if (!r.ok) return;
      const batches = await r.json();
      if (!batches.length || state.aiScenes.length) return;
      const d = batches[0];
      state.activeProfileId = d.profile?.profile_id || d.profile_id || null;
      state.lastBatchClips = d.clips || [];
      state.aiScenes = d.scenes_for_render || (d.clips || []).map((cl, i) => ({
        scene_number: cl.clip_index || cl.clip_number || i + 1,
        title: cl.clip_title,
        speaker_role: cl.speaker_role || "narrator",
        narration: cl.narration,
        veo3_prompt: cl.veo3_prompt,
        muse_prompt: cl.muse_prompt,
        camera_motion: cl.camera_motion || "zoom_in",
        duration_hint: cl.duration_seconds || 5.2,
      }));
      const bible = d.profile ? [d.profile.immutable_character_dna, d.profile.immutable_outfit_dna].filter(Boolean).join(" · ") : d.character_dna;
      if (bible) document.getElementById("characterBibleInput").value = bible;
      renderSceneCardsFromClips(state.lastBatchClips);
    } catch (_) {}
  }

  async function boot() {
    const cfg = await checkedRequest("/api/config", { cache: "no-store" });
    if (cfg.app_version && cfg.app_version !== CLIENT_APP_VERSION && !window.location.search.includes(cfg.app_version)) {
      window.location.replace(`/?v=${encodeURIComponent(cfg.app_version)}`);
      return;
    }
    state.cfg = cfg;
    state.outputRoot = cfg.output_root || "";
    outputFolderLabel.textContent = `📂 ${state.outputRoot}`;

    const fillOpts = (sel, arr) => {
      sel.innerHTML = "";
      (arr || []).forEach((it, idx) => {
        const o = document.createElement("option");
        o.value = it.id;
        o.textContent = it.name;
        if (idx === 0) o.selected = true;
        sel.appendChild(o);
      });
    };

    fillOpts(dlQualitySelect, cfg.download_qualities);
    if (cfg.whisper_models && cfg.whisper_models.length) {
      fillOpts(document.getElementById("whisperModelSelect"), cfg.whisper_models);
    }
    fillOpts(sourceLangSelect, cfg.source_languages);
    fillOpts(targetLangSelect, cfg.target_languages);
    fillOpts(document.getElementById("resDubLangSelect"), cfg.target_languages);
    fillOpts(narLangSelect, cfg.target_languages);
    fillOpts(ttsLangSelect, cfg.target_languages);
    fillOpts(document.getElementById("hubAssistLangSelect"), cfg.target_languages);
    fillOpts(subThemeSelect, cfg.subtitle_themes);
    subThemeSelect.value = "classic_white";
    fillOpts(narSubThemeSelect, cfg.subtitle_themes);
    fillOpts(document.getElementById("edSubThemeSelect"), cfg.subtitle_themes);
    fillOpts(document.getElementById("storyVoiceSelect"), cfg.narration_voices);
    fillOpts(document.getElementById("mcVoiceSelect"), cfg.narration_voices);
    fillOpts(document.getElementById("cookVoiceSelect"), cfg.narration_voices);
    fillOpts(document.getElementById("storyColorGradeSelect"), cfg.color_grades);
    fillOpts(document.getElementById("dancerPresetSelect"), cfg.dancer_presets);
    updateRealHumanPresetPreview();
    fillOpts(document.getElementById("cookPresetSelect"), cfg.cooking_presets || []);
    syncCookingPresetUi("kim_anh_lunchbox");
    fillOpts(document.getElementById("mcPresetSelect"), cfg.mc_presets);
    fillOpts(document.getElementById("danceStyleSelect"), cfg.dance_styles);
    fillOpts(document.getElementById("builtinBeatSelect"), cfg.builtin_beats);
    refreshMotionCapBanners();

    populateVoicesInto(voiceSelect, "vi");
    populateVoicesInto(document.getElementById("resDubVoiceSelect"), "vi");
    populateVoicesInto(narVoiceSelect, "vi");
    populateVoicesInto(ttsVoiceSelect, "vi");
    initDramaHubStudio(cfg);
    renderExtraSubChips();

    const spBox = document.getElementById("storyPresetPills");
    spBox.innerHTML = "";
    (cfg.story_presets || []).forEach((p, idx) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "lang-chip";
      b.textContent = p.title;
      b.addEventListener("click", () => {
        document.getElementById("storyIdeaInput").value = p.idea;
        generateCreatorPrompts();
      });
      spBox.appendChild(b);
      if (idx === 0) document.getElementById("storyIdeaInput").value = p.idea;
    });

    async function loadPublisherAccounts() {
      const acc = await checkedRequest("/api/publisher/accounts");
      document.getElementById("accYtToken").value = acc.youtube_access_token || "";
      document.getElementById("accYtRefresh").value = acc.youtube_refresh_token || "";
      document.getElementById("accYtClientId").value = acc.youtube_client_id || "";
      document.getElementById("accYtClientSecret").value = acc.youtube_client_secret || "";
      document.getElementById("accFbPageId").value = acc.facebook_page_id || "";
      document.getElementById("accFbToken").value = acc.facebook_page_access_token || "";
      document.getElementById("accTtToken").value = acc.tiktok_access_token || "";
      document.getElementById("accWebhookUrl").value = acc.webhook_url || "";
    }

    // One unavailable service should not prevent the other rooms from starting.
    const startup = await Promise.allSettled([
      loadPublisherAccounts(), refreshVaultData(), loadDownloadsList(), loadTranslateHistory(),
      loadTtsHistory(), loadSavedLiveNicks(), loadLiveSessions(), loadPubHistory(),
      loadTelegramHub(), loadAiHubConfig(), loadCapcutHubStatus(), loadMemoryProfiles(),
      loadLatestBatchReadOnly(), loadAiCreatorHistory(),
    ]);
    const failed = startup.find(result => result.status === "rejected");
    if (failed) showAppToast(`Một số dữ liệu chưa tải được. ${failed.reason.message}`, true);
  }

  // ===========================================================================
  // GLOBAL AI HUB (GEMINI • CHATGPT • DEEPSEEK) & 2-WAY CAPCUT BRIDGE
  // ===========================================================================
  async function loadAiHubConfig() {
    try {
      const r = await fetch("/api/ai-hub/config");
      if (!r.ok) return;
      const d = await r.json();
      const cfg = d.config || {};
      const st = d.status || {};
      state.aiHubCfg = cfg;
      document.getElementById("hubPreferredProviderSelect").value = cfg.preferred_provider || "auto";
      document.getElementById("hubGeminiKeyInput").value = cfg.gemini_api_key || "";
      document.getElementById("hubGeminiModelInput").value = cfg.gemini_model || "gemini-2.5-flash";
      document.getElementById("hubOpenaiKeyInput").value = cfg.openai_api_key || "";
      document.getElementById("hubOpenaiModelInput").value = cfg.openai_model || "gpt-4o-mini";
      document.getElementById("hubOpenaiBaseInput").value = cfg.openai_base_url || "https://api.openai.com/v1";
      document.getElementById("hubDeepseekKeyInput").value = cfg.deepseek_api_key || "";
      document.getElementById("hubDeepseekModelInput").value = cfg.deepseek_model || "deepseek-chat";
      document.getElementById("hubDeepseekBaseInput").value = cfg.deepseek_base_url || "https://api.deepseek.com/v1";
      const groqKeyEl = document.getElementById("hubGroqKeyInput");
      const groqModEl = document.getElementById("hubGroqModelInput");
      if (groqKeyEl) groqKeyEl.value = cfg.groq_api_key || "";
      if (groqModEl) groqModEl.value = cfg.groq_model || "llama-3.3-70b-versatile";
      const hfEl = document.getElementById("danceHfTokenInput");
      const topHfEl = document.getElementById("topHfTokenQuickInput");
      const falEl = document.getElementById("danceFalKeyInput");
      if (hfEl) hfEl.value = cfg.hf_token || "";
      if (topHfEl) topHfEl.value = cfg.hf_token || "";
      if (falEl) falEl.value = cfg.fal_api_key || "";

      const anyOnline = Boolean(st.gemini_connected || st.openai_connected || st.deepseek_connected || st.groq_connected);
      document.getElementById("aiHubDot").classList.toggle("online", anyOnline);
    } catch (_) {}
  }

  document.getElementById("openAiHubBtn").addEventListener("click", async () => {
    await loadAiHubConfig();
    document.getElementById("aiHubModal").classList.remove("hidden");
  });
  document.getElementById("closeAiHubBtn").addEventListener("click", () => {
    document.getElementById("aiHubModal").classList.add("hidden");
  });
  document.getElementById("openGeminiKeyUrlBtn").addEventListener("click", async () => {
    await openExternalBrowserUrl("https://aistudio.google.com/apikey");
  });
  document.getElementById("openOpenaiKeyUrlBtn").addEventListener("click", async () => {
    await openExternalBrowserUrl("https://platform.openai.com/api-keys");
  });

  document.getElementById("saveAiHubBtn").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const payload = {
      preferred_provider: document.getElementById("hubPreferredProviderSelect").value,
      gemini_api_key: document.getElementById("hubGeminiKeyInput").value.trim(),
      gemini_model: document.getElementById("hubGeminiModelInput").value.trim() || "gemini-2.5-flash",
      openai_api_key: document.getElementById("hubOpenaiKeyInput").value.trim(),
      openai_model: document.getElementById("hubOpenaiModelInput").value.trim() || "gpt-4o-mini",
      openai_base_url: document.getElementById("hubOpenaiBaseInput").value.trim() || "https://api.openai.com/v1",
      deepseek_api_key: document.getElementById("hubDeepseekKeyInput").value.trim(),
      deepseek_model: document.getElementById("hubDeepseekModelInput").value.trim() || "deepseek-chat",
      deepseek_base_url: document.getElementById("hubDeepseekBaseInput").value.trim() || "https://api.deepseek.com/v1",
      groq_api_key: document.getElementById("hubGroqKeyInput")?.value.trim() || "",
      groq_model: document.getElementById("hubGroqModelInput")?.value.trim() || "llama-3.3-70b-versatile",
      hf_token: document.getElementById("danceHfTokenInput")?.value.trim() || state.aiHubCfg?.hf_token || "",
      fal_api_key: document.getElementById("danceFalKeyInput")?.value.trim() || state.aiHubCfg?.fal_api_key || "",
    };
    try {
      const r = await fetch("/api/ai-hub/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await loadAiHubConfig();
      document.dispatchEvent(new Event("novacut:providers"));
      document.getElementById("aiHubTestResult").textContent = "✓ Đã lưu cấu hình kết nối AI trên máy!";
      showAppToast("✓ Đã lưu cấu hình kết nối Gemini / ChatGPT / DeepSeek!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  async function runProviderConnectionTest(provider, apiKey, model, baseUrl, btnEl) {
    const resEl = document.getElementById("aiHubTestResult");
    const origTxt = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = "⏳ Đang kiểm tra...";
    resEl.style.color = "#93c5fd";
    resEl.textContent = `Đang gửi tín hiệu kiểm tra tới ${provider.toUpperCase()}...`;
    try {
      const r = await fetch("/api/ai-hub/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider, api_key: apiKey, model, base_url: baseUrl }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      resEl.style.color = "#6ee7b7";
      resEl.textContent = `✅ Kết nối thành công ${d.model} (${d.latency_ms}ms): "${d.reply}"`;
      showAppToast(`✓ Kết nối ${provider.toUpperCase()} thành công!`);
    } catch (err) {
      resEl.style.color = "#fda4af";
      resEl.textContent = `❌ ${err.message}`;
      showAppToast(err.message, true);
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = origTxt;
    }
  }

  document.getElementById("testGeminiHubBtn").addEventListener("click", (ev) =>
    runProviderConnectionTest(
      "gemini",
      document.getElementById("hubGeminiKeyInput").value.trim(),
      document.getElementById("hubGeminiModelInput").value.trim(),
      "",
      ev.currentTarget
    )
  );
  document.getElementById("testOpenaiHubBtn").addEventListener("click", (ev) =>
    runProviderConnectionTest(
      "openai",
      document.getElementById("hubOpenaiKeyInput").value.trim(),
      document.getElementById("hubOpenaiModelInput").value.trim(),
      document.getElementById("hubOpenaiBaseInput").value.trim(),
      ev.currentTarget
    )
  );
  document.getElementById("testDeepseekHubBtn").addEventListener("click", (ev) =>
    runProviderConnectionTest(
      "deepseek",
      document.getElementById("hubDeepseekKeyInput").value.trim(),
      document.getElementById("hubDeepseekModelInput").value.trim(),
      document.getElementById("hubDeepseekBaseInput").value.trim(),
      ev.currentTarget
    )
  );
  const openGroqBtn = document.getElementById("openGroqKeyUrlBtn");
  if (openGroqBtn) {
    openGroqBtn.addEventListener("click", () => openExternalBrowserUrl("https://console.groq.com/keys"));
  }
  const testGroqBtn = document.getElementById("testGroqHubBtn");
  if (testGroqBtn) {
    testGroqBtn.addEventListener("click", (ev) =>
      runProviderConnectionTest(
        "groq",
        document.getElementById("hubGroqKeyInput").value.trim(),
        document.getElementById("hubGroqModelInput").value.trim(),
        "https://api.groq.com/openai/v1",
        ev.currentTarget
      )
    );
  }

  document.getElementById("runHubAssistBtn").addEventListener("click", async (ev) => {
    const prompt = document.getElementById("hubAssistPromptInput").value.trim();
    if (!prompt) return showAppToast("Hãy nhập chủ đề hoặc nội dung cần AI xử lý!", true);
    const btn = ev.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ AI đang viết...";
    try {
      const r = await fetch("/api/ai-hub/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: document.getElementById("hubAssistModeSelect").value,
          prompt,
          target_lang: document.getElementById("hubAssistLangSelect").value || "vi",
          provider: document.getElementById("hubPreferredProviderSelect").value || "auto",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      document.getElementById("hubAssistOutput").value = d.output || "";
      showAppToast(`✓ Đã tạo xong bằng ${d.engine_used}!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("copyHubAssistBtn").addEventListener("click", () => {
    const txt = document.getElementById("hubAssistOutput").value.trim();
    if (!txt) return;
    navigator.clipboard.writeText(txt);
    showAppToast("✓ Đã copy nội dung AI!");
  });

  document.getElementById("sendHubAssistToTtsBtn").addEventListener("click", () => {
    const txt = document.getElementById("hubAssistOutput").value.trim();
    if (!txt) return showAppToast("Chưa có kịch bản đầu ra để chuyển sang Phòng 3.", true);
    const lg = document.getElementById("hubAssistLangSelect").value || "vi";
    document.getElementById("aiHubModal").classList.add("hidden");
    switchWorkspace("tts", true);
    switchTtsSubTab("video", false);
    narLangSelect.value = lg;
    populateVoicesInto(narVoiceSelect, lg);
    document.getElementById("narScriptInput").value = txt;
    showAppToast("✓ Đã nạp kịch bản sang Phòng 3 Đọc Vào Video!");
  });

  document.getElementById("narAiWriteScriptBtn").addEventListener("click", async () => {
    const topic = await openCustomPromptModal(
      "🤖 Nhờ AI Viết Kịch Bản Viral (26 Thứ Tiếng)",
      "",
      "Nhập chủ đề bạn muốn Gemini / ChatGPT viết kịch bản thuyết minh (ngôn ngữ tự theo ô Ngôn ngữ đọc bên dưới):"
    );
    if (!topic || !topic.trim()) return;
    showAppToast("⏳ AI đang biên soạn kịch bản lồng tiếng...");
    try {
      const r = await fetch("/api/ai-hub/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: "viral_script",
          prompt: topic.trim(),
          target_lang: narLangSelect.value || "vi",
          provider: "auto",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      document.getElementById("narScriptInput").value = d.output || "";
      showAppToast(`✓ Đã viết xong kịch bản (${d.engine_used})!`);
    } catch (err) {
      showAppToast(err.message, true);
    }
  });

  async function quickExportToCapcut(payload, btnEl = null) {
    const orig = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "⏳ Đang đẩy CapCut...";
    }
    try {
      const r = await fetch("/api/capcut/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      const result = d.indexed
        ? `Đã thêm “${d.draft_name}” vào CapCut và lưu ZIP trong Kho tệp.`
        : `Đã lưu “${d.draft_name}” dạng ZIP trong Kho tệp.`;
      showAppToast([result, d.notice].filter(Boolean).join(" "));
      const resBox = document.getElementById("capcutExportResult");
      if (resBox) {
        resBox.textContent = [result, `${d.width}×${d.height} • ${d.subtitle_count} phụ đề${d.has_dub_track ? " • có giọng đọc" : ""}.`, d.notice].filter(Boolean).join(" ");
      }
      await refreshVaultData();
      await loadCapcutHubStatus();
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = orig;
      }
    }
  }

  async function loadCapcutHubStatus() {
    try {
      const r = await fetch("/api/capcut/status");
      if (!r.ok) return;
      const d = await r.json();
      const badge = document.getElementById("capcutVerBadge");
      badge.textContent = d.capcut_version ? `v${d.capcut_version}` : d.platform || "";
      document.getElementById("capcutEnvSummary").textContent = d.capcut_installed
        ? `✅ Đã phát hiện CapCut Desktop tại ${d.capcut_app_path} • Thư mục dự án: ${d.draft_root}`
        : `ℹ️ Sẵn sàng đóng gói dự án CapCut (.ZIP + JSON) tại ${d.draft_root}`;

      // Populate source jobs & vault videos in CapCut modal
      const jobSel = document.getElementById("ccSourceJobSelect");
      const jr = await fetch("/api/jobs");
      if (jr.ok) {
        const jobs = (await jr.json()).filter((j) => j.status === "completed");
        jobSel.innerHTML = `<option value="">-- Chọn bản dịch (kèm Giọng AI + Sub rời) --</option>`;
        jobs.forEach((j) => {
          const o = document.createElement("option");
          o.value = j.job_id;
          o.textContent = `[${(j.options?.target_lang || "vi").toUpperCase()}] ${j.title}`;
          jobSel.appendChild(o);
        });
      }

      const vSel = document.getElementById("ccSourceVaultSelect");
      vSel.innerHTML = `<option value="">-- Chọn Video từ Kho Tệp --</option>`;
      (state.vaultFiles || [])
        .filter((f) => f.media_type === "video")
        .forEach((f) => {
          const o = document.createElement("option");
          o.value = f.abs_path;
          o.textContent = f.name;
          vSel.appendChild(o);
        });

      const listEl = document.getElementById("capcutDraftsList");
      const drafts = d.drafts || [];
      listEl.innerHTML = drafts.length
        ? ""
        : `<div class="small-note">Chưa có dự án nào trong CapCut Desktop — hãy bấm "✂️ Đẩy Vào CapCut Desktop Ngay" ở trên để tạo dự án đầu tiên!</div>`;
      drafts.forEach((dr) => {
        const row = document.createElement("div");
        row.className = "history-item";
        row.style.display = "flex";
        row.style.justifyContent = "space-between";
        row.style.alignItems = "center";
        row.style.gap = "8px";
        row.innerHTML = `
          <div>
            <strong style="font-size:13px;color:#f8fafc;"></strong>
            <div style="font-size:11.5px;color:#94a3b8;">⏱️ ${dr.duration_sec}s • 💬 ${dr.subtitle_count} khối chữ • 🎞️ ${dr.video_count} video</div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn-ghost-sm cc-ext-srt">📥 Tách Sub .SRT & Nạp Dịch</button>
          </div>
        `;
        row.querySelector("strong").textContent = dr.draft_name;
        row.querySelector(".cc-ext-srt").addEventListener("click", async (ev) => {
          const b = ev.currentTarget;
          b.disabled = true;
          try {
            const ir = await fetch("/api/capcut/import-draft", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ draft_name: dr.draft_name }),
            });
            const idata = await ir.json();
            if (!ir.ok) throw new Error(parseApiError(idata));
            showAppToast(`✅ Đã tách ${idata.extracted_subtitle_count} câu Sub .SRT từ CapCut vào Kho!`);
            await refreshVaultData();
            if (idata.primary_video_path) {
              document.getElementById("capcutHubModal").classList.add("hidden");
              sendVideoToTranslator(idata.primary_video_path, dr.draft_name);
            }
          } catch (err) {
            showAppToast(err.message, true);
          } finally {
            b.disabled = false;
          }
        });
        listEl.appendChild(row);
      });
    } catch (_) {}
  }

  document.getElementById("openCapcutHubBtn").addEventListener("click", async () => {
    await loadCapcutHubStatus();
    document.getElementById("capcutHubModal").classList.remove("hidden");
  });
  document.getElementById("closeCapcutHubBtn").addEventListener("click", () => {
    document.getElementById("capcutHubModal").classList.add("hidden");
  });
  document.getElementById("refreshCapcutDraftsBtn").addEventListener("click", loadCapcutHubStatus);
  document.getElementById("launchCapcutAppBtn").addEventListener("click", openCapcut);
  document.getElementById("runCapcutExportBtn").addEventListener("click", (ev) => {
    const jid = document.getElementById("ccSourceJobSelect").value;
    const vpath = document.getElementById("ccSourceVaultSelect").value;
    if (!jid && !vpath) return showAppToast("Hãy chọn 1 Tiến trình dịch hoặc 1 Video từ Kho Tệp!", true);
    quickExportToCapcut(
      {
        job_id: jid,
        video_path: jid ? "" : vpath,
        draft_title: document.getElementById("ccDraftTitleInput").value.trim(),
        use_clean_source_video: document.getElementById("ccCleanVideoCheck").checked,
        open_capcut_after: document.getElementById("ccOpenAfterCheck").checked,
      },
      ev.currentTarget
    );
  });

  // ===========================================================================
  // ROOM 9: DRAMAHUB PRO — SHORT-DRAMA EXPLORER, AUTO A->Z, 3D POSTER & SERIES DRIP
  // ===========================================================================
  let _dhActiveTopicId = "hot_full";
  let _dhQrPollTimer = null;
  let _dhJobPollTimer = null;

  function switchDramaHubTab(tabId) {
    document.querySelectorAll("[data-dhtab]").forEach((b) => b.classList.toggle("active", b.dataset.dhtab === tabId));
    document.querySelectorAll(".dhtab-pane").forEach((p) => p.classList.toggle("hidden", p.id !== tabId));
    if (tabId === "dh-autopost") loadDramaBatches();
    if (tabId === "dh-factory") loadDramaJobsHistory();
  }

  document.querySelectorAll("[data-dhtab]").forEach((btn) => {
    btn.addEventListener("click", () => switchDramaHubTab(btn.dataset.dhtab));
  });

  function fmtDurClock(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`;
  }

  function fmtViewsVi(n) {
    const v = Number(n) || 0;
    if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1).replace(".", ",")} triệu`;
    if (v >= 1_000) return `${Math.round(v / 1_000)} nghìn`;
    return v > 0 ? String(v) : "Mới";
  }

  async function refreshDramaCookieStatus() {
    try {
      const r = await fetch("/api/dramahub/cookies");
      if (!r.ok) return;
      const st = await r.json();
      const badge = document.getElementById("dhBiliCookieBadge");
      if (badge) {
        if (st.has_bilibili_cookie) {
          badge.style.color = "#6ee7b7";
          badge.textContent = `✅ Bilibili: ${st.bili_uname || "Đã kết nối"}${st.bili_vip ? " (VIP)" : ""}${st.has_douyin_cookie ? " • Douyin OK" : ""}`;
        } else {
          badge.style.color = "#cbd5e1";
          badge.textContent = st.has_douyin_cookie ? "Bilibili: Chưa quét • ✅ Douyin OK" : "Bilibili: Chưa quét QR (Vẫn tìm miễn phí)";
        }
      }
    } catch (_) {}
  }

  document.getElementById("dhToggleCookiePanelBtn").addEventListener("click", () => {
    document.getElementById("dhCookiePanel").classList.toggle("hidden");
  });

  document.getElementById("dhStartBiliQrBtn").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const statusEl = document.getElementById("dhQrStatusText");
    const svgBox = document.getElementById("dhQrSvgBox");
    if (_dhQrPollTimer) {
      clearInterval(_dhQrPollTimer);
      _dhQrPollTimer = null;
    }
    try {
      const r = await fetch("/api/dramahub/bili-qr/start", { method: "POST" });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      svgBox.innerHTML = d.svg;
      svgBox.classList.remove("hidden");
      statusEl.textContent = "📱 Mở App Bilibili trên điện thoại → Quét mã QR bên dưới...";

      _dhQrPollTimer = setInterval(async () => {
        try {
          const pr = await fetch(`/api/dramahub/bili-qr/poll?qrcode_key=${encodeURIComponent(d.qrcode_key)}`);
          const pd = await pr.json();
          statusEl.textContent = pd.message || "";
          if (pd.status === "ok") {
            clearInterval(_dhQrPollTimer);
            _dhQrPollTimer = null;
            svgBox.classList.add("hidden");
            await refreshDramaCookieStatus();
            showAppToast(pd.message || "✅ Đăng nhập QR Bilibili thành công!");
          } else if (pd.status === "expired" || pd.status === "error") {
            clearInterval(_dhQrPollTimer);
            _dhQrPollTimer = null;
          }
        } catch (_) {}
      }, 2200);
    } catch (err) {
      showAppToast(err.message || "Không tạo được mã QR Bilibili.", true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("dhSaveCookiesBtn").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const bili = document.getElementById("dhBiliCookieInput").value.trim();
      const dy = document.getElementById("dhDouyinCookieInput").value.trim();
      const payload = {};
      if (bili) payload.bilibili_cookie = bili;
      if (dy) payload.douyin_cookie = dy;
      const r = await fetch("/api/dramahub/cookies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      document.getElementById("dhBiliCookieInput").value = "";
      document.getElementById("dhDouyinCookieInput").value = "";
      await refreshDramaCookieStatus();
      showAppToast("✅ Đã lưu & đồng bộ Cookie Bilibili / Douyin cho toàn bộ công cụ!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  const dramaUrl = document.getElementById("dhAutoUrlInput");
  const dramaFile = document.getElementById("dhAutoVideoFileInput");
  const dramaVault = document.getElementById("dhAutoVaultSelect");
  function selectDramaUrl(url) {
    dramaFile.value = "";
    dramaVault.value = "";
    dramaUrl.value = url;
  }
  dramaUrl.addEventListener("input", () => {
    if (dramaUrl.value.trim()) {
      dramaVault.value = "";
      dramaFile.value = "";
    }
  });
  dramaFile.addEventListener("change", () => {
    if (dramaFile.files.length) {
      dramaVault.value = "";
      dramaUrl.value = "";
    }
  });
  dramaVault.addEventListener("change", () => {
    if (dramaVault.value) {
      dramaFile.value = "";
      dramaUrl.value = "";
    }
  });

  async function runDramaSearch(customQuery = null) {
    const grid = document.getElementById("dhSearchResultsGrid");
    const banner = document.getElementById("dhSearchMetaBanner");
    const q = customQuery !== null ? customQuery : document.getElementById("dhSearchInput").value.trim();
    const btn = document.getElementById("dhRunSearchBtn");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang săn phim...";
    banner.textContent = "🔎 Đang quét phim ngắn Trung Quốc đang hot, lọc bỏ video rác & dịch tên tiếng Việt hút view...";
    try {
      const r = await fetch("/api/dramahub/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: q,
          topic_id: _dhActiveTopicId,
          source: document.getElementById("dhSearchSourceSelect").value,
          duration_filter: document.getElementById("dhSearchDurSelect").value,
          order: document.getElementById("dhSearchOrderSelect").value,
          page: 1,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      const items = d.items || [];
      banner.textContent = `${d.warning ? `⚠️ ${d.warning} • ` : ""}🎯 Từ khoá gốc: «${d.query_used}» — Tìm thấy ${items.length} phim ngắn đạt chuẩn (bấm lại Chủ đề để xoay sang nhóm từ khoá mới!).`;

      if (!items.length) {
        grid.innerHTML = `<div class="small-note" style="color:#94a3b8;">Chưa thấy phim khớp bộ lọc này. Hãy bấm sang Chủ đề khác hoặc đổi Bộ lọc thời lượng sang «Mọi thời lượng»!</div>`;
        return;
      }

      grid.innerHTML = items
        .map((it, idx) => {
          const srcLabel = it.source === "bilibili" ? "📺 Bilibili" : it.source === "douyin" ? "🎵 Douyin" : "▶️ YouTube Drama";
          const orientBadge = it.orientation === "vertical" ? "📱 Dọc 9:16" : "🎬 Phim Ngắn";
          return `<div class="dl-card" data-idx="${idx}">
            <div class="dl-card-top">
              <span class="dl-plat-tag" style="color:#fde68a;">⭐ ${it.score}/10 • ${srcLabel} • ${orientBadge}</span>
              <span style="font-size:11.5px;color:#7dd3fc;font-weight:700;">⏱️ ${fmtDurClock(it.duration_sec)} • 👀 ${fmtViewsVi(it.views)}</span>
            </div>
            ${it.cover_url ? `<img src="${escapeHtml(it.cover_url)}" alt="Cover" loading="lazy" onerror="this.style.display='none'" style="width:100%;height:175px;object-fit:cover;border-radius:9px;background:#0f172a;" />` : ""}
            <strong style="font-size:13.8px;color:#f8fafc;line-height:1.38;">🎬 ${escapeHtml(it.title_vi)}</strong>
            <div class="small-note" style="color:#94a3b8;font-size:11.5px;">Gốc: ${escapeHtml(it.title_zh)} • Kênh: ${escapeHtml(it.author)}</div>
            <div class="small-note" style="color:#6ee7b7;font-size:11.8px;">💡 ${escapeHtml(it.why)}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
              <button type="button" class="btn-probe dh-card-auto-btn" style="flex:1;padding:6px 10px;font-size:12px;border-color:#f59e0b;color:#fef08a;">⚡ Làm Tự Động A→Z</button>
              <button type="button" class="btn-ghost-sm dh-card-eps-btn" style="border-color:#38bdf8;color:#bae6fd;">📑 Xem Đủ Tập</button>
              <button type="button" class="btn-ghost-sm dh-card-room2-btn">🌐 Đưa Sang Phòng 2</button>
            </div>
          </div>`;
        })
        .join("");

      grid.querySelectorAll(".dl-card").forEach((card) => {
        const it = items[Number(card.dataset.idx)];
        card.querySelector(".dh-card-auto-btn").addEventListener("click", () => {
          selectDramaUrl(it.url);
          document.getElementById("dhAutoTitleInput").value = it.title_vi;
          switchDramaHubTab("dh-factory");
          showAppToast(`🐉 Đã nạp «${it.title_vi.slice(0, 42)}» vào Xưởng Tự Động A→Z — bấm nút cam để chạy ngay!`);
        });
        card.querySelector(".dh-card-eps-btn").addEventListener("click", () => inspectDramaSeriesEpisodes(it.url, it.title_vi));
        card.querySelector(".dh-card-room2-btn").addEventListener("click", () => {
          switchWorkspace("translator", true);
          switchTranslatorTab("url", false);
          document.getElementById("biliUrlInput").value = it.url;
          sourceLangSelect.value = "zh";
          showAppToast("🌐 Đã chuyển link phim sang Phòng 2 (Dịch & Gắn Sub chi tiết)!");
        });
      });
    } catch (err) {
      banner.textContent = `❌ ${err.message}`;
      showAppToast(err.message || "Không tìm được phim.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  }

  async function inspectDramaSeriesEpisodes(urlOrBvid, fallbackTitleVi = "") {
    const panel = document.getElementById("dhSeriesEpisodesPanel");
    const listEl = document.getElementById("dhSeriesEpisodesList");
    const titleEl = document.getElementById("dhSeriesPanelTitle");
    panel.classList.remove("hidden");
    titleEl.textContent = "⏳ Đang quét toàn bộ danh sách tập của bộ phim...";
    listEl.innerHTML = "";
    try {
      const r = await fetch("/api/dramahub/series-detail", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url_or_bvid: urlOrBvid }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      const eps = d.episodes || [];
      titleEl.textContent = `📑 ${d.title_vi || fallbackTitleVi} — Có ${eps.length} phần/tập (${d.orientation === "vertical" ? "📱 Dọc 9:16" : "🖥️ Ngang 16:9"})${d.paid_exclusive ? " • ⚠️ Video giới hạn hội viên UP" : ""}`;
      eps.forEach((ep) => {
        const row = document.createElement("div");
        row.className = "layer-row";
        row.innerHTML = `
          <span><strong>Tập ${ep.ep_num}:</strong> ${escapeHtml(ep.title_vi || ep.title_zh)} <small style="color:#94a3b8;">(${fmtDurClock(ep.duration_sec)})</small></span>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn-ghost-sm ep-do-auto" style="border-color:#f59e0b;color:#fef08a;">⚡ Làm Tập Này A→Z</button>
            <button type="button" class="btn-ghost-sm ep-do-dl">⬇️ Chỉ Tải</button>
          </div>
        `;
        row.querySelector(".ep-do-auto").addEventListener("click", () => {
          selectDramaUrl(ep.url);
          document.getElementById("dhAutoTitleInput").value = eps.length > 1 ? `${d.title_vi} – Tập ${ep.ep_num}` : d.title_vi;
          switchDramaHubTab("dh-factory");
        });
        row.querySelector(".ep-do-dl").addEventListener("click", () => {
          switchWorkspace("downloader", true);
          document.getElementById("dlUrlsInput").value = ep.url;
          showAppToast("⬇️ Đã nạp link tập phim sang Phòng 1 Tải Video!");
        });
        listEl.appendChild(row);
      });
    } catch (err) {
      titleEl.textContent = `❌ ${err.message}`;
      showAppToast(err.message, true);
    }
  }

  document.getElementById("dhCloseSeriesPanelBtn").addEventListener("click", () => {
    document.getElementById("dhSeriesEpisodesPanel").classList.add("hidden");
  });
  document.getElementById("dhRunSearchBtn").addEventListener("click", () => runDramaSearch(null));
  document.getElementById("dhSearchInput").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      runDramaSearch(null);
    }
  });

  // Sliders & Auto Mask Preview in Tab 9.2
  document.getElementById("dhEpMinRange").addEventListener("input", (e) => {
    document.getElementById("dhEpMinLbl").textContent = `${e.target.value} phút`;
  });
  document.getElementById("dhFontScaleRange").addEventListener("input", (e) => {
    document.getElementById("dhFontScaleLbl").textContent = `${e.target.value}%`;
  });
  document.getElementById("dhBgmVolRange").addEventListener("input", (e) => {
    document.getElementById("dhBgmVolLbl").textContent = `${e.target.value}%`;
  });

  document.getElementById("dhTestDetectMaskBtn").addEventListener("click", async (ev) => {
    const vpath = document.getElementById("dhAutoVaultSelect").value;
    if (!vpath) {
      return showAppToast("Hãy chọn 1 Video từ Kho Tệp ở mục 1 để xem thử vùng tự dò Phụ đề & Chữ chìm Bilibili (với link online hệ thống sẽ tự dò ngay khi tải xong)!", true);
    }
    const btn = ev.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang quét 14 khung hình...";
    try {
      const r = await fetch("/api/dramahub/detect-masks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: vpath }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      const box = document.getElementById("dhDetectPreviewBox");
      box.classList.remove("hidden");
      box.innerHTML = `
        <div class="small-note" style="color:#6ee7b7;margin-bottom:5px;">
          ✅ Dải làm mờ Sub gốc (khung xanh): y=${Math.round(d.sub_y * 100)}%, cao=${Math.round(d.sub_h * 100)}% •
          Chữ chìm góc (khung hồng): ${d.watermark_found ? `Phát hiện tại ${d.wm_corner}` : "Không có chữ chìm sáng"}
        </div>
        ${d.preview_url ? `<img src="${d.preview_url}?t=${Date.now()}" style="max-height:220px;border-radius:9px;border:1px solid rgba(52,211,153,0.45);" />` : ""}
      `;
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  function renderCompletedDramaJob(j) {
    const card = document.getElementById("dhActiveJobCard");
    card.classList.remove("hidden");
    document.getElementById("dhJobTitle").textContent = `🎬 ${j.title_vi || j.title_zh}`;
    document.getElementById("dhJobMsg").textContent = j.message;
    document.getElementById("dhJobPct").textContent = `${j.progress}%`;
    document.getElementById("dhJobFill").style.width = `${j.progress}%`;
    document.getElementById("dhJobSummaryBadges").textContent = [j.cast_summary, j.detect_summary].filter(Boolean).join("  |  ");

    const doneBox = document.getElementById("dhJobCompletedBox");
    if (j.status !== "completed") {
      doneBox.classList.add("hidden");
      return;
    }
    doneBox.classList.remove("hidden");
    const pImg = document.getElementById("dhResPosterImg");
    if (j.poster_url) {
      pImg.src = `${j.poster_url}?t=${Date.now()}`;
      pImg.style.display = "block";
    } else {
      pImg.style.display = "none";
    }
    if (j.master_video_url) {
      document.getElementById("dhResMasterVideo").src = j.master_video_url;
    }
    document.getElementById("dhRevealMasterBtn").onclick = () => revealPathInFinder(j.saved_master_path);
    document.getElementById("dhQueueAllEpsBtn").onclick = async () => {
      switchDramaHubTab("dh-autopost");
      await loadDramaJobsHistory();
      const sel = document.getElementById("dhBatchDramaJobSelect");
      if (sel) {
        sel.value = j.drama_id;
        batchFiles.selectedIndex = -1;
      }
      document.getElementById("dhBatchSeriesTitleInput").value = j.title_vi || "";
      showAppToast(`🚀 Đã chọn trọn bộ ${(j.episodes || []).length} tập — bấm Xếp Hàng Đăng để tự đăng lần lượt!`);
    };

    const epBox = document.getElementById("dhEpisodesOutputList");
    epBox.innerHTML = (j.episodes || [])
      .map(
        (ep, idx) => `<div class="dl-card" data-epidx="${idx}">
          <div class="dl-card-top">
            <span class="dl-plat-tag" style="color:#fde68a;">${escapeHtml(ep.ep_label)} • ⏱️ ${ep.duration_sec}s</span>
            <a class="btn-ghost-sm" href="${escapeHtml(ep.video_url)}?download=true" download style="text-decoration:none;">⬇️ Tải Tập ${ep.ep_num} (.MP4)</a>
          </div>
          <strong style="font-size:13.3px;color:#f8fafc;">${escapeHtml(ep.title)}</strong>
          <video data-lazy-vid="1" preload="none" controls playsinline src="${escapeHtml(ep.video_url)}" style="width:100%;max-height:240px;border-radius:9px;background:#000;"></video>
          <textarea rows="3" readonly style="font-size:11.8px;line-height:1.4;">${escapeHtml(ep.viral_caption)}</textarea>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn-ghost-sm dh-ep-copy-cap" style="border-color:#34d399;color:#6ee7b7;">📋 Copy Caption Reels</button>
            <button type="button" class="btn-ghost-sm dh-ep-finder">📂 Thư mục</button>
            <button type="button" class="btn-ghost-sm dh-ep-capcut">✂️ Đẩy CapCut</button>
          </div>
        </div>`
      )
      .join("");
    observeLazyVideos(epBox);

    epBox.querySelectorAll(".dl-card").forEach((c) => {
      const ep = j.episodes[Number(c.dataset.epidx)];
      c.querySelector(".dh-ep-copy-cap").addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(ep.viral_caption);
          showAppToast(`📋 Đã copy Caption Reels cho ${ep.ep_label}!`);
        } catch (_) {}
      });
      c.querySelector(".dh-ep-finder").addEventListener("click", () => revealPathInFinder(ep.saved_video_path));
      c.querySelector(".dh-ep-capcut").addEventListener("click", (ev) =>
        quickExportToCapcut({ video_path: ep.saved_video_path, draft_title: ep.title.slice(0, 50), open_capcut_after: true }, ev.currentTarget)
      );
    });
  }

  function watchDramaAutoJob(dramaId) {
    if (_dhJobPollTimer) {
      clearInterval(_dhJobPollTimer);
      _dhJobPollTimer = null;
    }
    const card = document.getElementById("dhActiveJobCard");
    card.classList.remove("hidden");
    document.getElementById("dhJobCompletedBox").classList.add("hidden");
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    const t0 = performance.now();

    _dhJobPollTimer = setInterval(async () => {
      try {
        const r = await fetch(`/api/dramahub/jobs/${encodeURIComponent(dramaId)}`, { cache: "no-store" });
        if (!r.ok) return;
        const j = await r.json();
        const sec = ((performance.now() - t0) / 1000).toFixed(1);
        document.getElementById("dhJobTitle").textContent = `🎬 ${j.title_vi || j.title_zh || "Đang dựng phim ngắn..."}`;
        document.getElementById("dhJobMsg").textContent = `${j.message} • ⏱️ ${sec}s`;
        document.getElementById("dhJobPct").textContent = `${j.progress}%`;
        document.getElementById("dhJobFill").style.width = `${j.progress}%`;
        document.getElementById("dhJobSummaryBadges").textContent = [j.cast_summary, j.detect_summary].filter(Boolean).join("  |  ");

        if (j.status === "completed") {
          clearInterval(_dhJobPollTimer);
          _dhJobPollTimer = null;
          renderCompletedDramaJob(j);
          refreshVaultData();
          loadDramaJobsHistory();
          showAppToast(`🎉 Hoàn tất trọn bộ phim ngắn (${(j.episodes || []).length} tập)!`);
        } else if (j.status === "failed") {
          clearInterval(_dhJobPollTimer);
          _dhJobPollTimer = null;
          document.getElementById("dhJobMsg").textContent = `❌ ${j.error || j.message}`;
          loadDramaJobsHistory();
          showAppToast(j.error || "Lỗi xử lý phim ngắn.", true);
        }
      } catch (_) {}
    }, 1000);
  }

  document.getElementById("dhStartAutoDramaBtn").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const autoPub = document.getElementById("dhAutoQueuePubCheck").checked;
      const reqObj = {
        title: document.getElementById("dhAutoTitleInput").value.trim(),
        source_url: document.getElementById("dhAutoUrlInput").value.trim(),
        local_video_path: document.getElementById("dhAutoVaultSelect").value,
        source_lang: "zh",
        target_lang: "vi",
        male_voice_id: document.getElementById("dhMaleVoiceSelect").value || "vi-VN-BinhBossMale",
        female_voice_id: document.getElementById("dhFemaleVoiceSelect").value || "vi-VN-CapCutSweetGirl",
        child_voice_id: document.getElementById("dhChildVoiceSelect").value || "vi-VN-CapCutTeenGirl",
        auto_pitch_cast: document.getElementById("dhAutoPitchCastCheck").checked,
        review_pronouns: document.getElementById("dhReviewPronounCheck").checked,
        glossary_notes: document.getElementById("dhGlossaryInput").value.trim(),
        bgm_duck_volume: parseInt(document.getElementById("dhBgmVolRange").value || "22", 10) / 100.0,
        target_aspect: document.getElementById("dhAspectSelect").value,
        auto_blur_Chinese_sub: document.getElementById("dhAutoBlurSubCheck").checked,
        auto_cover_bili_watermark: document.getElementById("dhAutoCoverWmCheck").checked,
        subtitle_theme: document.getElementById("dhSubThemeSelect").value || "tiktok_karaoke_gold",
        subtitle_font_scale: parseInt(document.getElementById("dhFontScaleRange").value || "100", 10) / 100.0,
        show_top_title_bar: document.getElementById("dhShowTitleBarCheck").checked,
        channel_marquee_text: document.getElementById("dhMarqueeInput").value.trim(),
        poster_style: document.getElementById("dhFactoryPosterStyleSelect").value || "co_trang",
        auto_generate_poster: document.getElementById("dhAutoPosterCheck").checked,
        cold_open_climax_3s: document.getElementById("dhColdOpen3sCheck").checked,
        split_episodes: document.getElementById("dhSplitEpsCheck").checked,
        episode_minutes: parseFloat(document.getElementById("dhEpMinRange").value || "3.5"),
        threads_reels_safe_4m50: document.getElementById("dhThreadsSafeCheck").checked,
        stamp_episode_badge: document.getElementById("dhStampEpBadgeCheck").checked,
        auto_queue_publish: autoPub,
        publish_platforms: autoPub ? ["facebook", "telegram"] : [],
        publish_gap_minutes: 30,
      };
      const fd = new FormData();
      fd.append("request_json", JSON.stringify(reqObj));
      const vf = document.getElementById("dhAutoVideoFileInput").files?.[0];
      if (vf) fd.append("video", vf);
      const lf = document.getElementById("dhLogoFileInput").files?.[0];
      if (lf) fd.append("logo", lf);

      const r = await fetch("/api/dramahub/jobs", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      showAppToast("🐉 Đang chạy dây chuyền Phim Ngắn Tự Động DramaHub 6 Bước!");
      watchDramaAutoJob(d.drama_id);
    } catch (err) {
      showAppToast(err.message || "Không thể khởi chạy xưởng phim ngắn.", true);
    } finally {
      btn.disabled = false;
    }
  });

  async function loadDramaJobsHistory() {
    try {
      const r = await fetch("/api/dramahub/jobs");
      if (!r.ok) return;
      const jobs = await r.json();
      const box = document.getElementById("dhHistoryJobsList");
      const batchSel = document.getElementById("dhBatchDramaJobSelect");
      if (batchSel) {
        const prev = batchSel.value;
        batchSel.innerHTML = `<option value="">-- Chọn bộ phim ngắn đã làm --</option>`;
        jobs
          .filter((j) => j.status === "completed")
          .forEach((j) => {
            const o = document.createElement("option");
            o.value = j.drama_id;
            o.textContent = `${j.title_vi} (${(j.episodes || []).length} tập)`;
            if (j.drama_id === prev) o.selected = true;
            batchSel.appendChild(o);
          });
      }
      if (!box) return;
      if (!jobs.length) {
        box.innerHTML = `<div class="small-note" style="color:#94a3b8;">Chưa có bộ phim ngắn nào. Hãy chọn 1 phim ở tab «1. Săn Phim Ngắn Hot» hoặc dán link ở trên để làm bộ đầu tiên!</div>`;
        return;
      }
      box.innerHTML = jobs
        .map(
          (j) => `<div class="dl-card" data-did="${escapeHtml(j.drama_id)}">
            <div class="dl-card-top">
              <span class="dl-plat-tag" style="color:#fde68a;">🐉 ${(j.episodes || []).length || 1} tập</span>
              <span style="font-size:11.5px;font-weight:700;color:${j.status === "completed" ? "#34d399" : j.status === "failed" ? "#f87171" : "#38bdf8"};">${j.status === "completed" ? "✅ Hoàn tất" : j.status === "failed" ? "❌ Lỗi" : `⏳ ${j.progress}%`}</span>
            </div>
            <strong style="font-size:13.5px;color:#f8fafc;">${escapeHtml(j.title_vi || j.title_zh)}</strong>
            <div class="small-note" style="color:#94a3b8;">${escapeHtml(j.cast_summary || j.message || "")}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${j.status === "completed" ? `<button type="button" class="btn-ghost-sm dh-hist-open" style="border-color:#38bdf8;color:#7dd3fc;">▶️ Mở Xem &amp; Các Tập</button>` : ""}
              <button type="button" class="btn-ghost-sm dh-hist-del" style="color:#fca5a5;">🗑️ Xoá</button>
            </div>
          </div>`
        )
        .join("");

      const jMap = new Map(jobs.map((x) => [x.drama_id, x]));
      box.querySelectorAll(".dh-hist-open").forEach((b) => {
        const card = b.closest(".dl-card");
        b.addEventListener("click", () => {
          const item = jMap.get(card.dataset.did);
          if (item) {
            renderCompletedDramaJob(item);
            document.getElementById("dhActiveJobCard").scrollIntoView({ behavior: "smooth", block: "center" });
          }
        });
      });
      box.querySelectorAll(".dh-hist-del").forEach((b) => {
        const card = b.closest(".dl-card");
        b.addEventListener("click", async () => {
          await removeHistoryItem(`/api/dramahub/jobs/${encodeURIComponent(card.dataset.did)}`, b, loadDramaJobsHistory);
        });
      });
    } catch (_) {}
  }
  document.getElementById("dhRefreshJobsBtn").addEventListener("click", loadDramaJobsHistory);

  // Tab 9.3: Standalone 3D Crown Poster Designer
  document.getElementById("dhComposePosterCopyBtn").addEventListener("click", async (ev) => {
    const idea = document.getElementById("dhPosterIdeaInput").value.trim();
    if (!idea) return showAppToast("Hãy nhập tên phim hoặc cốt truyện trước!", true);
    const btn = ev.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang đặt chữ 3 dòng...";
    try {
      const r = await fetch("/api/dramahub/poster/compose-copy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title_vi: idea,
          style_id: document.getElementById("dhPosterStyleSelect").value || "co_trang",
          badge_text: document.getElementById("dhPosterBadgeInput").value.trim() || "TRỌN BỘ",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      document.getElementById("dhPosterLine1Input").value = d.line1 || "";
      document.getElementById("dhPosterLine2Input").value = d.line2 || "";
      document.getElementById("dhPosterLine3Input").value = d.line3 || "";
      showAppToast("✨ Đã đặt bộ chữ bìa 3 dòng liền mạch chuẩn kênh phim ngắn!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("dhRenderPosterBtn").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Đang kết xuất Poster 3D...";
    try {
      const fd = new FormData();
      fd.append("line1_ribbon", document.getElementById("dhPosterLine1Input").value.trim());
      fd.append("line2_bridge", document.getElementById("dhPosterLine2Input").value.trim());
      fd.append("line3_hero", document.getElementById("dhPosterLine3Input").value.trim());
      fd.append("style_id", document.getElementById("dhPosterStyleSelect").value || "co_trang");
      fd.append("badge_bottom", document.getElementById("dhPosterBadgeInput").value.trim());
      fd.append("episode_corner_label", document.getElementById("dhPosterEpCornerInput").value.trim());
      fd.append("orientation", document.getElementById("dhPosterOrientSelect").value);
      fd.append("source_video_path", document.getElementById("dhPosterVaultVideoSelect").value);
      const bgF = document.getElementById("dhPosterBgFileInput").files?.[0];
      if (bgF) fd.append("bg_image", bgF);

      const r = await fetch("/api/dramahub/poster/render", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));

      const img = document.getElementById("dhStandalonePosterImg");
      img.src = `${d.poster_url}?t=${Date.now()}`;
      img.classList.remove("hidden");
      document.getElementById("dhStandalonePosterEmpty").classList.add("hidden");
      document.getElementById("dhStandalonePosterActions").classList.remove("hidden");
      document.getElementById("dhDownloadPosterLink").href = `${d.poster_url}?download=true`;
      document.getElementById("dhRevealPosterBtn").onclick = () => revealPathInFinder(d.saved_path);
      refreshVaultData();
      showAppToast("👑 Đã xuất Ảnh Bìa Poster 3D Vương Miện & lưu vào Kho Tệp!");
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  // Tab 9.4: Batch Series Drip-Publisher & Daily Golden-Hour Scheduler
  const batchDrama = document.getElementById("dhBatchDramaJobSelect");
  const batchFiles = document.getElementById("dhBatchVaultMultiSelect");
  batchDrama.addEventListener("change", () => {
    if (batchDrama.value) batchFiles.selectedIndex = -1;
  });
  batchFiles.addEventListener("change", () => {
    if (batchFiles.selectedOptions.length) batchDrama.value = "";
  });

  function collectDramaPubPlatforms() {
    const plats = [];
    if (document.getElementById("dhPlatFbCheck").checked) plats.push("facebook");
    if (document.getElementById("dhPlatYtCheck").checked) plats.push("youtube");
    if (document.getElementById("dhPlatTtCheck").checked) plats.push("tiktok");
    if (document.getElementById("dhPlatTgCheck").checked) plats.push("telegram");
    return plats;
  }

  const dailyPlatforms = document.querySelectorAll("#dhDailyPlatforms input");
  const dailyEnabled = document.getElementById("dhDailyEnableCheck");
  const dailyTimes = document.getElementById("dhDailyTimesInput");
  let dailyEdits = false;
  for (const input of [dailyEnabled, dailyTimes, ...dailyPlatforms]) {
    input.addEventListener("input", () => { dailyEdits = true; });
  }

  async function loadDramaBatches() {
    try {
      const r = await fetch("/api/dramahub/batches");
      if (!r.ok) return;
      const d = await r.json();
      document.getElementById("dh24hCountBadge").textContent = `24h qua: ${d.posts_last_24h || 0} bài đã đăng`;
      const dc = d.daily_config || {};
      if (!dailyEdits) {
        if (dc.daily_times?.length) dailyTimes.value = dc.daily_times.join(", ");
        dailyEnabled.checked = Boolean(dc.enabled);
        dailyPlatforms.forEach(input => { input.checked = (dc.platforms || []).includes(input.value); });
      }

      const box = document.getElementById("dhBatchesList");
      const list = d.batches || [];
      if (!list.length) {
        box.innerHTML = `<div class="small-note" style="color:#94a3b8;">Chưa có loạt tập phim nào đang xếp hàng đăng. Hãy chọn 1 bộ phim ở trên rồi bấm «🚀 Xếp Hàng Đăng Lần Lượt Tất Cả Các Tập»!</div>`;
        return;
      }
      box.innerHTML = list
        .map((b) => {
          const doneCnt = (b.items || []).filter((x) => x.status === "done").length;
          const waitCnt = (b.items || []).filter((x) => x.status === "waiting").length;
          return `<div class="dl-card" data-bid="${escapeHtml(b.batch_id)}">
            <div class="dl-card-top">
              <span class="dl-plat-tag" style="color:#a7f3d0;">${b.status.toUpperCase()} • ${doneCnt}/${(b.items || []).length} tập đã đăng</span>
              <span style="font-size:11.5px;color:#93c5fd;">Cách ${b.gap_minutes} phút/tập • Tối đa ${b.daily_cap}/24h</span>
            </div>
            <strong style="font-size:13.5px;color:#f8fafc;">🎬 ${escapeHtml(b.series_title)} → ${(b.platforms || []).join(" + ").toUpperCase()}</strong>
            <div class="small-note" style="color:#cbd5e1;">Còn ${waitCnt} tập chờ lên sóng</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${b.status === "running" && waitCnt > 0 && !(b.items || []).some(x => x.status === "posting") ? `<button type="button" class="btn-ghost-sm dh-b-act" data-act="post_next_now" style="border-color:#34d399;color:#6ee7b7;">⚡ Đăng Tập Kế Tiếp Ngay</button>` : ""}
              ${b.status === "running" ? `<button type="button" class="btn-ghost-sm dh-b-act" data-act="pause">⏸️ Tạm dừng</button>` : ""}
              ${b.status === "paused" ? `<button type="button" class="btn-ghost-sm dh-b-act" data-act="resume">▶️ Tiếp tục</button>` : ""}
              ${b.status !== "cancelled" && b.status !== "completed" ? `<button type="button" class="btn-ghost-sm dh-b-act" data-act="cancel" style="color:#fca5a5;">✖ Huỷ loạt</button>` : ""}
            </div>
          </div>`;
        })
        .join("");

      box.querySelectorAll(".dh-b-act").forEach((btn) => {
        const bid = btn.closest(".dl-card").dataset.bid;
        btn.addEventListener("click", async () => {
          const controls = btn.closest(".dl-card").querySelectorAll(".dh-b-act");
          controls.forEach(b => b.disabled = true);
          try {
            await checkedRequest(`/api/dramahub/batches/${encodeURIComponent(bid)}/control`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ action: btn.dataset.act }),
            });
            showAppToast("✓ Đã cập nhật trạng thái loạt đăng!");
          } catch (err) {
            showAppToast(err.message, true);
          } finally {
            await loadDramaBatches();
            controls.forEach(b => b.disabled = false);
          }
        });
      });
    } catch (_) {}
  }

  document.getElementById("dhRefreshBatchesBtn").addEventListener("click", loadDramaBatches);
  document.getElementById("dhCreateBatchBtn").addEventListener("click", async (ev) => {
    const plats = collectDramaPubPlatforms();
    if (!plats.length) return showAppToast("Hãy tích chọn ít nhất 1 nền tảng đăng!", true);
    const dramaId = document.getElementById("dhBatchDramaJobSelect").value;
    const multiPaths = Array.from(document.getElementById("dhBatchVaultMultiSelect").selectedOptions).map((o) => o.value);
    if (!dramaId && !multiPaths.length) {
      return showAppToast("Hãy chọn 1 Bộ phim đã làm hoặc chọn các tập Video từ Kho Tệp!", true);
    }
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const r = await fetch("/api/dramahub/batches", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          series_title: document.getElementById("dhBatchSeriesTitleInput").value.trim(),
          drama_id: dramaId,
          video_paths: dramaId ? [] : multiPaths,
          platforms: plats,
          gap_minutes: Math.max(10, parseInt(document.getElementById("dhBatchGapMinInput").value || "30", 10)),
          daily_cap: Math.max(1, Math.min(28, parseInt(document.getElementById("dhBatchDailyCapInput").value || "25", 10))),
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(parseApiError(d));
      await loadDramaBatches();
      showAppToast(`🚀 Đã xếp hàng đăng tự động ${(d.items || []).length} tập phim!`);
    } catch (err) {
      showAppToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("dhSaveDailyAutopostBtn").addEventListener("click", async () => {
    const times = dailyTimes.value.split(",").map(s => s.trim()).filter(Boolean);
    const plats = Array.from(dailyPlatforms).filter(input => input.checked).map(input => input.value);
    const enabled = dailyEnabled.checked;
    if (enabled && !plats.length) return showAppToast("Chọn ít nhất một nền tảng trước khi bật lịch đăng.", true);
    if (enabled && (!times.length || times.some(t => !/^([01]\d|2[0-3]):[0-5]\d$/.test(t)))) {
      return showAppToast("Kiểm tra giờ đăng. Mỗi giờ phải có dạng HH:MM, ví dụ 09:30.", true);
    }
    try {
      await checkedRequest("/api/dramahub/daily-autopost", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled, daily_times: times, platforms: plats }),
      });
      dailyEdits = false;
      await loadDramaBatches();
      showAppToast("⏰ Đã lưu Lịch Giờ Vàng tự động đăng hàng ngày!");
    } catch (err) {
      showAppToast(err.message, true);
    }
  });

  function initDramaHubStudio(cfg) {
    // 1. Topic chips
    const chipsBox = document.getElementById("dhTopicChips");
    if (chipsBox) {
      chipsBox.innerHTML = "";
      (cfg.dramahub_topics || []).forEach((tp, idx) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `lang-chip ${idx === 0 ? "active" : ""}`;
        b.textContent = tp.name;
        b.addEventListener("click", () => {
          _dhActiveTopicId = tp.id;
          chipsBox.querySelectorAll(".lang-chip").forEach((c) => c.classList.toggle("active", c === b));
          document.getElementById("dhSearchInput").value = "";
          runDramaSearch("");
        });
        chipsBox.appendChild(b);
      });
    }

    // 2. Poster styles & Subtitle themes
    const pStyles = cfg.dramahub_poster_styles || [];
    ["dhFactoryPosterStyleSelect", "dhPosterStyleSelect"].forEach((sid) => {
      const sel = document.getElementById(sid);
      if (sel) {
        sel.innerHTML = "";
        pStyles.forEach((st) => {
          const o = document.createElement("option");
          o.value = st.id;
          o.textContent = st.name;
          sel.appendChild(o);
        });
      }
    });
    const dhSubSel = document.getElementById("dhSubThemeSelect");
    if (dhSubSel) {
      dhSubSel.innerHTML = "";
      (cfg.subtitle_themes || []).forEach((th) => {
        const o = document.createElement("option");
        o.value = th.id;
        o.textContent = th.name;
        dhSubSel.appendChild(o);
      });
      dhSubSel.value = "tiktok_karaoke_gold";
    }

    // 3. Vietnamese Male / Female / Child CapCut & Drama voice selectors
    const viVoices = (cfg.voices || []).filter((v) => v.lang === "vi");
    const fillVoice = (id, preferId) => {
      const sel = document.getElementById(id);
      if (!sel) return;
      sel.innerHTML = "";
      viVoices.forEach((v) => {
        const o = document.createElement("option");
        o.value = v.id;
        o.textContent = v.name;
        if (v.id === preferId) o.selected = true;
        sel.appendChild(o);
      });
    };
    fillVoice("dhMaleVoiceSelect", "vi-VN-BinhBossMale");
    fillVoice("dhFemaleVoiceSelect", "vi-VN-CapCutSweetGirl");
    fillVoice("dhChildVoiceSelect", "vi-VN-CapCutTeenGirl");

    refreshDramaCookieStatus();
    loadDramaJobsHistory();
    loadDramaBatches();
  }

  boot().catch(err => showAppToast(`Không thể khởi động NovaCut. ${err.message}`, true));
})();
