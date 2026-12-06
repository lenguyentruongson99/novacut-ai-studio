(() => {
  const state = {
    cfg: {},
    outputRoot: "",
    vaultFiles: [],
    vaultFilter: "",
    selectedFile: null,
    activeJob: null,
    pollTimer: null,
    dlPollTimer: null,
    livePollTimer: null,
    extraSubLangs: new Set(["en", "th", "es"]),
    eraseRegions: [],
    drawing: false,
    drawStart: null,
    aiScenes: [],
  };

  // ===========================================================================
  // TOP OUTPUT FOLDER BAR & WORKSPACE NAVIGATION
  // ===========================================================================
  const outputFolderLabel = document.getElementById("outputFolderLabel");
  const chooseFolderBtn = document.getElementById("chooseFolderBtn");
  const openFolderBtn = document.getElementById("openFolderBtn");

  function switchWorkspace(ws) {
    document.querySelectorAll(".super-nav .ws-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.ws === ws);
    });
    document.querySelectorAll(".ws-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `ws-${ws}`);
    });
    if (ws === "vault" || ws === "editor" || ws === "livepub" || ws === "translator") {
      refreshVaultData();
    }
    if (ws === "livepub") {
      loadLiveSessions();
      loadPubHistory();
    }
  }

  document.querySelectorAll(".super-nav .ws-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchWorkspace(btn.dataset.ws));
  });

  async function revealPathInFinder(pathStr = null) {
    await fetch("/api/storage/reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: pathStr }),
    });
  }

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

  async function saveToMacDownloads(pathStr, btnEl = null) {
    if (!pathStr) return alert("Chưa có đường dẫn tệp để lưu.");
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
      alert(err.message);
    }
  }

  function sendVideoToTranslator(absPath, titleLabel) {
    switchWorkspace("translator");
    ["Url", "Batch", "File"].forEach((k) => {
      document.getElementById(`tab${k}Btn`).classList.toggle("active", k === "File");
      document.getElementById(`panel${k}`).classList.toggle("active", k === "File");
    });
    state.trInputTab = "file";
    state.selectedFile = null;
    setTimeout(() => {
      if (absPath) trVaultVideoSelect.value = absPath;
      const banner = document.getElementById("trSelectedBanner");
      if (banner) {
        banner.textContent = `✅ Đã nạp video: "${titleLabel}" — Hãy chọn Ngôn ngữ muốn dịch/sub ở mục (2) bên dưới rồi bấm "🚀 Bắt đầu Dịch, Lồng tiếng & Tự Lưu Vào Tệp"!`;
        banner.classList.remove("hidden");
      }
      document.getElementById("ws-translator").scrollIntoView({ behavior: "smooth", block: "start" });
    }, 120);
  }

  chooseFolderBtn.addEventListener("click", async () => {
    chooseFolderBtn.disabled = true;
    try {
      const r = await fetch("/api/storage/choose-folder", { method: "POST" });
      const d = await r.json();
      if (d.output_root) {
        state.outputRoot = d.output_root;
        outputFolderLabel.textContent = `📂 ${d.output_root}`;
        refreshVaultData();
      }
    } catch (_) {
      const manual = prompt("Nhập đường dẫn thư mục lưu tệp trên máy Mac:", state.outputRoot);
      if (manual && manual.trim()) {
        const r2 = await fetch("/api/storage/set-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: manual.trim() }),
        });
        const d2 = await r2.json();
        if (r2.ok) {
          state.outputRoot = d2.output_root;
          outputFolderLabel.textContent = `📂 ${d2.output_root}`;
          refreshVaultData();
        }
      }
    } finally {
      chooseFolderBtn.disabled = false;
    }
  });

  openFolderBtn.addEventListener("click", () => revealPathInFinder(null));

  // ===========================================================================
  // VAULT DATA SYNC (POPULATES ALL DROPDOWNS ACROSS ROOMS!)
  // ===========================================================================
  const vaultGrid = document.getElementById("vaultGrid");
  const trVaultVideoSelect = document.getElementById("trVaultVideoSelect");
  const edVaultVideoSelect = document.getElementById("edVaultVideoSelect");
  const liveVideosSelect = document.getElementById("liveVideosSelect");
  const pubVideoSelect = document.getElementById("pubVideoSelect");

  async function refreshVaultData() {
    try {
      const q = state.vaultFilter ? `?category=${state.vaultFilter}` : "";
      const r = await fetch(`/api/storage/info${q}`);
      if (!r.ok) return;
      const d = await r.json();
      state.outputRoot = d.output_root;
      outputFolderLabel.textContent = `📂 ${d.output_root}`;
      state.vaultFiles = d.files || [];

      const allVideos = state.vaultFiles.filter((f) => f.media_type === "video");

      // Populate selects in Translator, Editor, Live 24/7, and Auto-Publisher
      const fillVideoSelect = (sel, placeholder) => {
        const prev = sel.value;
        sel.innerHTML = placeholder ? `<option value="">${placeholder}</option>` : "";
        allVideos.forEach((v) => {
          const opt = document.createElement("option");
          opt.value = v.abs_path;
          opt.dataset.stream = v.stream_url;
          opt.textContent = `[${v.subfolder.slice(3)}] ${v.name} (${v.size_mb} MB)`;
          if (v.abs_path === prev) opt.selected = true;
          sel.appendChild(opt);
        });
      };

      fillVideoSelect(trVaultVideoSelect, "-- Chọn Video từ Kho Tệp Đã Lưu --");
      fillVideoSelect(edVaultVideoSelect, "-- Chọn Video từ Kho Tệp Đã Lưu --");
      fillVideoSelect(pubVideoSelect, "-- Chọn Video cần Đăng Tự Động --");

      const prevMulti = new Set(Array.from(liveVideosSelect.selectedOptions).map((o) => o.value));
      liveVideosSelect.innerHTML = "";
      allVideos.forEach((v, idx) => {
        const opt = document.createElement("option");
        opt.value = v.abs_path;
        opt.textContent = `${v.name} (${v.size_mb} MB)`;
        if (prevMulti.has(v.abs_path) || (!prevMulti.size && idx === 0)) opt.selected = true;
        liveVideosSelect.appendChild(opt);
      });

      renderVaultGrid();
    } catch (_) {}
  }

  function renderVaultGrid() {
    if (!state.vaultFiles.length) {
      vaultGrid.innerHTML = `<p class="empty-text">Chưa có tệp nào trong ngăn này. Hãy tải video về hoặc bấm Tải Tệp Từ Máy Vào Kho!</p>`;
      return;
    }
    vaultGrid.innerHTML = "";
    state.vaultFiles.forEach((f) => {
      const card = document.createElement("div");
      card.className = "dl-card";
      let mediaHtml = "";
      if (f.media_type === "video") {
        mediaHtml = `<video controls preload="metadata" playsinline src="${f.stream_url}"></video>`;
      } else if (f.media_type === "image") {
        mediaHtml = `<img src="${f.stream_url}" style="width:100%;max-height:200px;object-fit:contain;border-radius:9px;background:#000;" />`;
      } else if (f.media_type === "audio") {
        mediaHtml = `<audio controls preload="metadata" src="${f.stream_url}" style="width:100%;"></audio>`;
      }

      card.innerHTML = `
        <div class="dl-card-top">
          <span class="dl-plat-tag">${f.subfolder}</span>
          <span class="dl-res-tag">${f.size_mb} MB</span>
        </div>
        <div class="dl-title"></div>
        <div class="dl-preview-media">${mediaHtml}</div>
        <div class="dl-btn-row">
          <button type="button" class="btn-ghost-sm v-reveal">📂 Finder</button>
          <button type="button" class="btn-save-dl v-mac-dl">💾 Lưu Downloads</button>
          ${
            f.media_type === "video"
              ? `<button type="button" class="btn-send-tr v-tr">🎙️ Dịch / Sub</button>
                 <button type="button" class="btn-send-tr v-edit">✂️ Edit/Xoá Logo</button>
                 <button type="button" class="btn-send-tr v-live">📡 Phát Live</button>`
              : `<a class="btn-ghost-sm" href="${f.download_url}" download>⬇️ Tải</a>`
          }
        </div>
      `;
      card.querySelector(".dl-title").textContent = f.name;
      card.querySelector(".v-reveal").addEventListener("click", () => revealPathInFinder(f.abs_path));
      card.querySelector(".v-mac-dl").addEventListener("click", (ev) => saveToMacDownloads(f.abs_path, ev.target));
      if (f.media_type === "video") {
        card.querySelector(".v-tr").addEventListener("click", () => sendVideoToTranslator(f.abs_path, f.name));
        card.querySelector(".v-edit").addEventListener("click", () => {
          switchWorkspace("editor");
          setTimeout(() => {
            edVaultVideoSelect.value = f.abs_path;
            loadEditorPreviewFromStream(f.stream_url);
          }, 150);
        });
        card.querySelector(".v-live").addEventListener("click", () => {
          switchWorkspace("livepub");
          setTimeout(() => {
            Array.from(liveVideosSelect.options).forEach((o) => {
              o.selected = o.value === f.abs_path;
            });
            pubVideoSelect.value = f.abs_path;
          }, 150);
        });
      }
      vaultGrid.appendChild(card);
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

  const vaultUploadTriggerBtn = document.getElementById("vaultUploadTriggerBtn");
  const vaultFilesInput = document.getElementById("vaultFilesInput");
  vaultUploadTriggerBtn.addEventListener("click", () => vaultFilesInput.click());
  vaultFilesInput.addEventListener("change", async () => {
    if (!vaultFilesInput.files || !vaultFilesInput.files.length) return;
    const fd = new FormData();
    Array.from(vaultFilesInput.files).forEach((f) => fd.append("files", f));
    vaultUploadTriggerBtn.textContent = "⏳ Đang lưu tệp vào kho...";
    await fetch("/api/storage/upload", { method: "POST", body: fd });
    vaultUploadTriggerBtn.textContent = "➕ Tải Video / Ảnh / Logo / Nhạc Từ Máy Vào Kho";
    refreshVaultData();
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
    if (!firstUrl) return alert("Hãy dán link vào ô trước!");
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
      alert(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔍 Kiểm tra Độ phân giải";
    }
  });

  document.getElementById("startDownloadBtn").addEventListener("click", async (e) => {
    const urls = dlUrlsInput.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!urls.length) return alert("Hãy dán ít nhất 1 đường dẫn!");
    e.target.disabled = true;
    try {
      const r = await fetch("/api/downloader/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          urls,
          quality: dlQualitySelect.value,
          cookies_browser: dlCookieSelect.value,
          clip_start: dlClipStartInput.value.trim(),
          clip_end: dlClipEndInput.value.trim(),
        }),
      });
      if (!r.ok) throw new Error(parseApiError(await r.json(), "Lỗi tải."));
      dlUrlsInput.value = "";
      document.getElementById("probePreviewCard").classList.add("hidden");
      await loadDownloadsList();
      if (!state.dlPollTimer) {
        state.dlPollTimer = setInterval(async () => {
          const active = await loadDownloadsList();
          if (!active) {
            clearInterval(state.dlPollTimer);
            state.dlPollTimer = null;
            refreshVaultData();
          }
        }, 1300);
      }
    } catch (err) {
      alert(err.message);
    } finally {
      e.target.disabled = false;
    }
  });

  async function loadDownloadsList() {
    const r = await fetch("/api/downloader/list");
    if (!r.ok) return false;
    const items = await r.json();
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
            ? `<div class="progress-bar-track"><div class="progress-bar-fill" style="width:${it.progress}%"></div></div><div class="small-note"></div>`
            : `<div class="dl-preview-media">${
                it.is_audio_only
                  ? `<audio controls preload="metadata" src="${it.stream_url}"></audio>`
                  : `<video controls preload="metadata" playsinline src="${it.stream_url}"></video>`
              }</div>
              <div class="dl-btn-row">
                <button type="button" class="btn-save-dl dl-mac-save">💾 Lưu Về Downloads</button>
                <a class="btn-ghost-sm" href="${it.download_url}" download>⬇️ Tải Trình Duyệt</a>
                <button type="button" class="btn-ghost-sm dl-finder">📂 Finder</button>
                ${
                  !it.is_audio_only
                    ? `<button type="button" class="btn-send-tr dl-to-edit">✂️ Xoá Logo</button>
                       <button type="button" class="btn-send-tr dl-to-tr">🎙️ Dịch / Gắn Sub</button>`
                    : ""
                }
              </div>`
        }
      `;
      card.querySelector(".dl-title").textContent = it.title || it.url;
      if (!isDone) {
        card.querySelector(".small-note").textContent = it.error || it.message;
      } else {
        card.querySelector(".dl-mac-save").addEventListener("click", (ev) => saveToMacDownloads(it.saved_disk_path, ev.target));
        card.querySelector(".dl-finder").addEventListener("click", () => revealPathInFinder(it.saved_disk_path));
        if (!it.is_audio_only) {
          card.querySelector(".dl-to-edit").addEventListener("click", async () => {
            await refreshVaultData();
            switchWorkspace("editor");
            if (it.saved_disk_path) edVaultVideoSelect.value = it.saved_disk_path;
            loadEditorPreviewFromStream(it.stream_url);
          });
          card.querySelector(".dl-to-tr").addEventListener("click", async () => {
            await refreshVaultData();
            sendVideoToTranslator(it.saved_disk_path, it.title || "Video đã tải");
          });
        }
      }
      dlItemsList.appendChild(card);
    });
    return anyActive;
  }
  document.getElementById("refreshDownloadsBtn").addEventListener("click", loadDownloadsList);

  // ===========================================================================
  // ROOM 2: MULTI-LANGUAGE TRANSLATOR & DUBBER
  // ===========================================================================
  const sourceLangSelect = document.getElementById("sourceLangSelect");
  const targetLangSelect = document.getElementById("targetLangSelect");
  const voiceSelect = document.getElementById("voiceSelect");
  const subThemeSelect = document.getElementById("subThemeSelect");
  const extraSubChips = document.getElementById("extraSubChips");

  ["Url", "Batch", "File"].forEach((t) => {
    document.getElementById(`tab${t}Btn`).addEventListener("click", () => {
      ["Url", "Batch", "File"].forEach((k) => {
        document.getElementById(`tab${k}Btn`).classList.toggle("active", k === t);
        document.getElementById(`panel${k}`).classList.toggle("active", k === t);
      });
      state.trInputTab = t.toLowerCase();
    });
  });
  state.trInputTab = "url";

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
  dropzone.addEventListener("dragleave", () => {
    dropzone.style.borderColor = "";
  });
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
      c.querySelector("input").checked = true;
    });
  });

  function populateVoicesForLang(lg, pref = null) {
    voiceSelect.innerHTML = "";
    (state.cfg.voices || []).filter((v) => v.lang === lg).forEach((v, idx) => {
      const o = document.createElement("option");
      o.value = v.id;
      o.textContent = v.name;
      if (pref ? v.id === pref : idx === 0) o.selected = true;
      voiceSelect.appendChild(o);
    });
  }

  function renderExtraSubChips() {
    const cur = targetLangSelect.value || "vi";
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
    populateVoicesForLang(targetLangSelect.value);
    renderExtraSubChips();
  });
  document.getElementById("presetGlobalSubsBtn").addEventListener("click", () => {
    ["vi", "en", "th", "es"].forEach((x) => state.extraSubLangs.add(x));
    renderExtraSubChips();
  });

  document.getElementById("translationEngineSelect").addEventListener("change", (e) => {
    document.getElementById("apiConfigBox").classList.toggle("hidden", e.target.value === "free");
    document.getElementById("apiBaseUrlGroup").classList.toggle("hidden", e.target.value !== "openai");
  });

  function collectTranslateOptions() {
    const checkedMode = document.querySelector("input[name='outputMode']:checked");
    const tgt = targetLangSelect.value || "vi";
    return {
      output_mode: checkedMode ? checkedMode.value : "dub_and_sub",
      source_lang: sourceLangSelect.value || "auto",
      target_lang: tgt,
      extra_sub_langs: Array.from(state.extraSubLangs).filter((x) => x !== tgt),
      whisper_model: document.getElementById("whisperModelSelect").value,
      prefer_bilibili_cc: document.getElementById("preferCcCheck").checked,
      translation_engine: document.getElementById("translationEngineSelect").value,
      api_key: document.getElementById("apiKeyInput").value.trim() || null,
      api_model: document.getElementById("apiModelInput").value.trim() || null,
      api_base_url: document.getElementById("apiBaseUrlInput").value.trim() || null,
      voice_id: voiceSelect.value,
      voice_mode: document.getElementById("voiceModeSelect").value,
      vocal_isolation: document.getElementById("vocalIsolationCheck").checked,
      base_speech_rate: parseInt(document.getElementById("speechRateRange").value, 10),
      orig_duck_volume: parseInt(document.getElementById("duckVolRange").value, 10) / 100.0,
      bilingual_sub: document.getElementById("bilingualCheck").checked,
      sub_theme: subThemeSelect.value,
      sub_font_size: parseInt(document.getElementById("fontSizeRange").value, 10),
      blur_original_sub: document.getElementById("blurOrigSubCheck").checked,
      target_aspect: document.getElementById("targetAspectSelect").value,
      watermark_text: document.getElementById("watermarkInput").value.trim(),
      mirror_flip: document.getElementById("mirrorFlipCheck").checked,
      color_boost: document.getElementById("colorBoostCheck").checked,
    };
  }

  document.getElementById("startBtn").addEventListener("click", async (e) => {
    const options = collectTranslateOptions();
    e.target.disabled = true;
    document.getElementById("errorBanner").classList.add("hidden");
    try {
      if (state.trInputTab === "batch") {
        const urls = document.getElementById("batchUrlsInput").value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        if (!urls.length) throw new Error("Hãy dán ít nhất 1 link!");
        const r = await fetch("/api/jobs/batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ urls, options }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(parseApiError(d));
        if (d.jobs && d.jobs[0]) watchTranslateJob(d.jobs[0].job_id);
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
      alert(err.message);
      e.target.disabled = false;
    }
  });

  function watchTranslateJob(jobId) {
    if (state.pollTimer) clearInterval(state.pollTimer);
    document.getElementById("resultWorkspace").classList.add("hidden");
    document.getElementById("progressCard").classList.remove("hidden");

    const poll = async () => {
      const r = await fetch(`/api/jobs/${jobId}`);
      if (!r.ok) return;
      const job = await r.json();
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

      if (job.status === "completed") {
        clearInterval(state.pollTimer);
        document.getElementById("startBtn").disabled = false;
        document.getElementById("rerenderBtn").disabled = false;
        showCompletedTranslate(job);
        loadTranslateHistory();
        refreshVaultData();
      } else if (job.status === "failed") {
        clearInterval(state.pollTimer);
        document.getElementById("startBtn").disabled = false;
        document.getElementById("rerenderBtn").disabled = false;
        const eb = document.getElementById("errorBanner");
        eb.textContent = job.error || job.message;
        eb.classList.remove("hidden");
      }
    };
    poll();
    state.pollTimer = setInterval(poll, 1200);
  }

  function showCompletedTranslate(job) {
    document.getElementById("resultWorkspace").classList.remove("hidden");
    document.getElementById("resultVideoTitle").textContent = job.title;
    const detBadge = document.getElementById("detectedLangBadge");
    if (detBadge) {
      const srcLg = (job.detected_language || "auto").toUpperCase();
      const tgtLg = (job.options?.target_lang || "vi").toUpperCase();
      detBadge.textContent = `✓ Đã lưu tệp • Gốc: ${srcLg} → Dịch: ${tgtLg} (${(job.segments || []).length} câu)`;
    }

    const player = document.getElementById("resultVideoPlayer");
    player.innerHTML = "";
    const hasHardSub = job.options?.output_mode !== "dub_only";

    (job.subtitle_tracks || []).forEach((tr, idx) => {
      const tk = document.createElement("track");
      tk.kind = "subtitles";
      tk.label = tr.label;
      tk.srclang = tr.lang === "orig" ? "und" : tr.lang;
      tk.src = tr.vtt_url;
      if (!hasHardSub && idx === 0) tk.default = true;
      player.appendChild(tk);
    });
    player.src = job.output_video_url;
    document.getElementById("viewTranslatedBtn").classList.add("active");
    document.getElementById("viewOriginalBtn").classList.remove("active");

    // Live 1-click subtitle language switcher pills right under the video player!
    const subBar = document.getElementById("liveSubTrackBar");
    if (subBar) {
      subBar.innerHTML = `<span class="small-note" style="align-self:center;margin-right:4px;">💬 Bật/Đổi Sub mềm trên trình phát:</span>`;
      const offBtn = document.createElement("button");
      offBtn.type = "button";
      offBtn.className = `lang-chip ${hasHardSub ? "active" : ""}`;
      offBtn.textContent = hasHardSub ? "🔒 Sub cứng mặc định" : "🚫 Tắt Sub";
      offBtn.addEventListener("click", () => {
        Array.from(player.textTracks).forEach((t) => (t.mode = "disabled"));
        subBar.querySelectorAll(".lang-chip").forEach((b) => b.classList.remove("active"));
        offBtn.classList.add("active");
      });
      subBar.appendChild(offBtn);

      (job.subtitle_tracks || []).forEach((tr, idx) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `lang-chip ${!hasHardSub && idx === 0 ? "active" : ""}`;
        b.textContent = tr.label;
        b.addEventListener("click", () => {
          Array.from(player.textTracks).forEach((t, ti) => {
            t.mode = ti === idx ? "showing" : "disabled";
          });
          subBar.querySelectorAll(".lang-chip").forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
        });
        subBar.appendChild(b);
      });
    }

    const base = `/api/jobs/${job.job_id}/media`;
    document.getElementById("downloadVideoLink").href = `${base}/output.mp4?download=true`;
    document.getElementById("downloadBiSrtLink").href = `${base}/subtitles_bilingual.srt?download=true`;

    const srtGrid = document.getElementById("multiSrtLinks");
    srtGrid.innerHTML = "";
    (job.subtitle_tracks || []).forEach((tr) => {
      const a = document.createElement("a");
      a.className = "srt-pill-link";
      a.href = `${tr.srt_url}${tr.srt_url.includes("?") ? "&" : "?"}download=true`;
      a.textContent = `⬇️ ${tr.label} (.SRT)`;
      srtGrid.appendChild(a);
    });

    if (job.social_pack) {
      document.getElementById("socialKitBox").classList.remove("hidden");
      document.getElementById("socialTitlesList").innerHTML = (job.social_pack.titles || []).map((t) => `<div>${t}</div>`).join("");
      document.getElementById("socialSummaryText").textContent = job.social_pack.summary || "";
      document.getElementById("socialHashtagsText").textContent = job.social_pack.hashtags || "";
    }

    const segList = document.getElementById("segmentsList");
    document.getElementById("segmentCountSpan").textContent = (job.segments || []).length;
    segList.innerHTML = "";
    (job.segments || []).forEach((seg, idx) => {
      const g = seg.speaker_gender || "female";
      const d = document.createElement("div");
      d.className = "seg-item";
      d.innerHTML = `
        <div class="seg-meta">
          <button type="button" class="seg-time-btn">#${idx + 1} • ${(seg.dub_start ?? seg.start).toFixed(1)}s</button>
          <button type="button" class="gender-pill-btn ${g}" data-gender="${g}" data-gidx="${idx}">${g === "male" ? "👨 Nam" : "👩 Nữ"}</button>
        </div>
        <div class="seg-orig"></div>
        <textarea class="seg-vi-input" rows="2" data-idx="${idx}"></textarea>
      `;
      d.querySelector(".seg-orig").textContent = seg.orig_text;
      d.querySelector(".seg-vi-input").value = seg.vi_text || "";
      d.querySelector(".seg-time-btn").addEventListener("click", () => {
        player.currentTime = seg.dub_start ?? seg.start;
        player.play();
      });
      const gb = d.querySelector(".gender-pill-btn");
      gb.addEventListener("click", () => {
        const ng = gb.dataset.gender === "male" ? "female" : "male";
        gb.dataset.gender = ng;
        gb.className = `gender-pill-btn ${ng}`;
        gb.textContent = ng === "male" ? "👨 Nam" : "👩 Nữ";
      });
      segList.appendChild(d);
    });
  }

  document.getElementById("revealTranslatedBtn").addEventListener("click", () => {
    revealPathInFinder(state.activeJob?.saved_disk_path || null);
  });
  document.getElementById("saveTranslatedMacBtn").addEventListener("click", (ev) => {
    saveToMacDownloads(state.activeJob?.saved_disk_path || null, ev.target);
  });
  document.getElementById("viewTranslatedBtn").addEventListener("click", () => {
    if (!state.activeJob?.output_video_url) return;
    const player = document.getElementById("resultVideoPlayer");
    const t = player.currentTime || 0;
    player.src = state.activeJob.output_video_url;
    player.currentTime = t;
    player.play().catch(() => {});
    document.getElementById("viewTranslatedBtn").classList.add("active");
    document.getElementById("viewOriginalBtn").classList.remove("active");
  });
  document.getElementById("viewOriginalBtn").addEventListener("click", () => {
    if (!state.activeJob?.orig_video_url) return;
    const player = document.getElementById("resultVideoPlayer");
    const t = player.currentTime || 0;
    player.src = state.activeJob.orig_video_url;
    player.currentTime = t;
    player.play().catch(() => {});
    document.getElementById("viewOriginalBtn").classList.add("active");
    document.getElementById("viewTranslatedBtn").classList.remove("active");
  });
  document.getElementById("copySocialBtn").addEventListener("click", async (ev) => {
    const sp = state.activeJob?.social_pack;
    if (!sp) return;
    const txt = [...(sp.titles || []), "", sp.summary || "", "", sp.hashtags || ""].join("\n");
    await navigator.clipboard.writeText(txt);
    ev.target.textContent = "✓ Đã Copy!";
    setTimeout(() => (ev.target.textContent = "📋 Copy"), 1400);
  });

  document.getElementById("rerenderBtn").addEventListener("click", async (e) => {
    if (!state.activeJob) return;
    e.target.disabled = true;
    const segList = document.getElementById("segmentsList");
    const updatedSegments = (state.activeJob.segments || []).map((seg, idx) => ({
      ...seg,
      vi_text: segList.querySelector(`textarea[data-idx='${idx}']`)?.value.trim() || seg.vi_text,
      speaker_gender: segList.querySelector(`.gender-pill-btn[data-gidx='${idx}']`)?.dataset.gender || seg.speaker_gender,
    }));
    const r = await fetch(`/api/jobs/${state.activeJob.job_id}/rerender`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ segments: updatedSegments, options: collectTranslateOptions() }),
    });
    if (r.ok) watchTranslateJob(state.activeJob.job_id);
    else e.target.disabled = false;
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
      d.innerHTML = `<div class="history-title"></div><div class="history-sub">${job.status === "completed" ? "✅ Đã lưu tệp" : job.status} • ${(job.options?.target_lang || "vi").toUpperCase()}</div>`;
      d.firstElementChild.textContent = job.title;
      d.addEventListener("click", () => {
        state.activeJob = job;
        if (job.status === "completed") showCompletedTranslate(job);
        else watchTranslateJob(job.job_id);
      });
      hl.appendChild(d);
    });
  }
  document.getElementById("refreshHistoryBtn").addEventListener("click", loadTranslateHistory);

  // ===========================================================================
  // ROOM 3: INTERACTIVE VIDEO EDITOR, WATERMARK DELOGO & LOGO REPLACER
  // ===========================================================================
  const edPreviewVideo = document.getElementById("edPreviewVideo");
  const edOverlayCanvas = document.getElementById("edOverlayCanvas");
  const edVideoFileInput = document.getElementById("edVideoFileInput");
  const edRegionsSummary = document.getElementById("edRegionsSummary");

  function loadEditorPreviewFromStream(url) {
    edPreviewVideo.src = url;
    state.eraseRegions = [];
    drawRegionsCanvas();
  }

  edVideoFileInput.addEventListener("change", () => {
    if (edVideoFileInput.files[0]) {
      edVaultVideoSelect.value = "";
      loadEditorPreviewFromStream(URL.createObjectURL(edVideoFileInput.files[0]));
    }
  });

  edVaultVideoSelect.addEventListener("change", () => {
    const opt = edVaultVideoSelect.selectedOptions[0];
    if (opt && opt.dataset.stream) {
      edVideoFileInput.value = "";
      loadEditorPreviewFromStream(opt.dataset.stream);
    }
  });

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
    edOverlayCanvas.style.left = `${offsetLeft}px`;
    edOverlayCanvas.style.top = `${offsetTop}px`;
    edOverlayCanvas.style.width = `${dispW}px`;
    edOverlayCanvas.style.height = `${Math.max(16, dispH - 40)}px`;
    edOverlayCanvas.width = dispW;
    edOverlayCanvas.height = Math.max(16, dispH - 40);
    drawRegionsCanvas();
  }
  window.addEventListener("resize", syncCanvasSize);
  edPreviewVideo.addEventListener("loadedmetadata", syncCanvasSize);

  function _normVideoPoint(clientX, clientY) {
    const rect = edOverlayCanvas.getBoundingClientRect();
    const fullVideoH = Math.max(1, rect.height + 40);
    return {
      x: Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width))),
      y: Math.max(0, Math.min(0.98, (clientY - rect.top) / fullVideoH)),
    };
  }

  function drawRegionsCanvas(tempRect = null) {
    const ctx = edOverlayCanvas.getContext("2d");
    const w = edOverlayCanvas.width;
    const h = edOverlayCanvas.height;
    const fullH = h + 40;
    ctx.clearRect(0, 0, w, h);

    state.eraseRegions.forEach((r, idx) => {
      const rx = r.x * w;
      const ry = r.y * fullH;
      const rw = r.w * w;
      const rh = r.h * fullH;
      ctx.fillStyle = r.mode === "delogo" ? "rgba(251, 114, 153, 0.30)" : r.mode === "blur" ? "rgba(56, 189, 248, 0.30)" : "rgba(15, 23, 42, 0.85)";
      ctx.strokeStyle = "#fb7299";
      ctx.lineWidth = 2;
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeRect(rx, ry, rw, rh);
      ctx.fillStyle = "#fff";
      ctx.font = "bold 12px sans-serif";
      ctx.fillText(`#${idx + 1} ${r.mode.toUpperCase()}`, rx + 5, Math.min(h - 4, ry + 15));
    });

    if (tempRect) {
      ctx.strokeStyle = "#00aeec";
      ctx.lineWidth = 2;
      ctx.strokeRect(tempRect.x * w, tempRect.y * fullH, tempRect.w * w, tempRect.h * fullH);
    }

    edRegionsSummary.textContent = state.eraseRegions.length
      ? `Đã đánh dấu ${state.eraseRegions.length} vùng xoá/che nguồn.`
      : "Chưa khoanh vùng xoá nào — Kéo chuột trên mặt video để vẽ khung xoá logo!";
  }

  edOverlayCanvas.addEventListener("mousedown", (e) => {
    syncCanvasSize();
    state.drawing = true;
    state.drawStart = _normVideoPoint(e.clientX, e.clientY);
  });

  edOverlayCanvas.addEventListener("mousemove", (e) => {
    if (!state.drawing || !state.drawStart) return;
    const pt = _normVideoPoint(e.clientX, e.clientY);
    drawRegionsCanvas({
      x: Math.min(state.drawStart.x, pt.x),
      y: Math.min(state.drawStart.y, pt.y),
      w: Math.abs(pt.x - state.drawStart.x),
      h: Math.abs(pt.y - state.drawStart.y),
    });
  });

  window.addEventListener("mouseup", (e) => {
    if (!state.drawing || !state.drawStart) return;
    state.drawing = false;
    const pt = _normVideoPoint(e.clientX, e.clientY);
    const w = Math.abs(pt.x - state.drawStart.x);
    const h = Math.abs(pt.y - state.drawStart.y);
    if (w >= 0.02 && h >= 0.02 && state.eraseRegions.length < 6) {
      state.eraseRegions.push({
        x: Math.min(state.drawStart.x, pt.x),
        y: Math.min(state.drawStart.y, pt.y),
        w,
        h,
        mode: document.getElementById("edDrawModeSelect").value,
      });
    }
    state.drawStart = null;
    drawRegionsCanvas();
  });

  const addPresetRegion = (x, y, w, h) => {
    syncCanvasSize();
    if (state.eraseRegions.length < 6) {
      state.eraseRegions.push({ x, y, w, h, mode: document.getElementById("edDrawModeSelect").value });
      drawRegionsCanvas();
    }
  };
  document.getElementById("edPresetTopRightBtn").addEventListener("click", () => addPresetRegion(0.76, 0.03, 0.21, 0.11));
  document.getElementById("edPresetTopLeftBtn").addEventListener("click", () => addPresetRegion(0.03, 0.03, 0.21, 0.11));
  document.getElementById("edPresetBotRightBtn").addEventListener("click", () => addPresetRegion(0.74, 0.84, 0.23, 0.12));
  document.getElementById("edPresetBotSubBtn").addEventListener("click", () => addPresetRegion(0.06, 0.82, 0.88, 0.14));
  document.getElementById("edClearRegionsBtn").addEventListener("click", () => {
    state.eraseRegions = [];
    drawRegionsCanvas();
  });

  document.getElementById("edLogoScaleRange").addEventListener("input", (e) => {
    document.getElementById("edLogoScaleLabel").textContent = `${e.target.value}%`;
  });
  document.getElementById("edSpeedRange").addEventListener("input", (e) => {
    document.getElementById("edSpeedLabel").textContent = `${(parseInt(e.target.value, 10) / 100).toFixed(2)}x`;
  });
  document.getElementById("edOrigVolRange").addEventListener("input", (e) => {
    document.getElementById("edOrigVolLbl").textContent = `${e.target.value}%`;
  });

  document.getElementById("runEditBtn").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true;
    const opts = {
      title: document.getElementById("edBrandTextInput").value.trim() || "Video_Da_Edit_Xoa_Logo",
      trim_start: document.getElementById("edTrimStart").value.trim(),
      trim_end: document.getElementById("edTrimEnd").value.trim(),
      speed: parseInt(document.getElementById("edSpeedRange").value, 10) / 100.0,
      crop_top_pct: parseInt(document.getElementById("edCropTop").value || "0", 10),
      crop_bottom_pct: parseInt(document.getElementById("edCropBot").value || "0", 10),
      rotate: parseInt(document.getElementById("edRotateSelect").value, 10),
      mirror_flip: document.getElementById("edMirrorCheck").checked,
      aspect_mode: document.getElementById("edAspectSelect").value,
      color_preset: document.getElementById("edColorSelect").value,
      erase_regions: state.eraseRegions,
      logo_position: document.getElementById("edLogoPosSelect").value,
      logo_scale_pct: parseInt(document.getElementById("edLogoScaleRange").value, 10),
      brand_text: document.getElementById("edBrandTextInput").value.trim(),
      top_hook_banner: document.getElementById("edTopHookInput").value.trim(),
      bottom_ticker_text: document.getElementById("edBotBannerInput").value.trim(),
      orig_audio_vol: parseInt(document.getElementById("edOrigVolRange").value, 10) / 100.0,
    };

    const fd = new FormData();
    fd.append("options_json", JSON.stringify(opts));
    if (edVideoFileInput.files[0]) fd.append("video_file", edVideoFileInput.files[0]);
    fd.append("vault_video_path", edVaultVideoSelect.value);
    const logoF = document.getElementById("edLogoFileInput").files[0];
    if (logoF) fd.append("logo_file", logoF);
    const bgmF = document.getElementById("edBgmFileInput").files[0];
    if (bgmF) fd.append("bgm_file", bgmF);

    try {
      const r = await fetch("/api/editor/run", { method: "POST", body: fd });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || "Lỗi chỉnh sửa.");

      const resBox = document.getElementById("edResultBox");
      resBox.classList.remove("hidden");
      document.getElementById("edStatusMsg").textContent = j.message;

      const tmr = setInterval(async () => {
        const pr = await fetch(`/api/editor/${j.edit_id}`);
        if (!pr.ok) {
          clearInterval(tmr);
          btn.disabled = false;
          document.getElementById("edStatusMsg").textContent = "Không tìm thấy tiến trình chỉnh sửa.";
          return;
        }
        const st = await pr.json();
        document.getElementById("edStatusMsg").textContent = st.message;
        if (st.status === "completed") {
          clearInterval(tmr);
          btn.disabled = false;
          const rv = document.getElementById("edResultVideo");
          rv.src = st.output_url;
          rv.classList.remove("hidden");
          const dl = document.getElementById("edDownloadBtn");
          dl.href = st.download_url;
          dl.classList.remove("hidden");
          const sm = document.getElementById("edSaveMacBtn");
          sm.classList.remove("hidden");
          sm.onclick = (ev) => saveToMacDownloads(st.saved_disk_path, ev.target);
          const rev = document.getElementById("edRevealBtn");
          rev.classList.remove("hidden");
          rev.onclick = () => revealPathInFinder(st.saved_disk_path);
          refreshVaultData();
        } else if (st.status === "failed") {
          clearInterval(tmr);
          btn.disabled = false;
          document.getElementById("edStatusMsg").textContent = `❌ ${st.error || st.message}`;
        }
      }, 1200);
    } catch (err) {
      alert(err.message);
      btn.disabled = false;
    }
  });

  // ===========================================================================
  // ROOM 4: AI CREATOR HUB (STORY, VEO 3, MUSE, KLING, DANCER, MC, PROMPT FORM)
  // ===========================================================================
  document.querySelectorAll("[data-ctab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-ctab]").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".ctab-pane").forEach((p) => p.classList.add("hidden"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.ctab).classList.remove("hidden");
    });
  });

  document.getElementById("storyVideoEngineSelect").addEventListener("change", (e) => {
    document.getElementById("storyCloudPanel").classList.toggle("hidden", e.target.value === "free_cinema");
  });

  document.getElementById("danceDurRange").addEventListener("input", (e) => {
    document.getElementById("danceDurLabel").textContent = `${e.target.value}s`;
  });

  const sceneCountRange = document.getElementById("sceneCountSelect");
  const batchClipCountLbl = document.getElementById("batchClipCountLbl");
  sceneCountRange.addEventListener("input", () => {
    batchClipCountLbl.textContent = `${sceneCountRange.value} video/cảnh`;
  });

  state.activeProfileId = null;
  state.lastBatchClips = [];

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
      const epTitles = (p.episodes || []).slice(-3).map((ep) => `• Tập ${ep.episode_num}: ${ep.title} (${ep.clip_count} cảnh)`).join("<br/>");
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
        </div>
      `;
      card.querySelector(".dl-title").textContent = p.name;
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
        ideaEl.placeholder = `Nhập chủ đề hoàn toàn mới cho nhân vật của '${p.name}' (giữ nguyên 100% khuôn mặt & giọng nói)...`;
        ideaEl.focus();
      });
      grid.appendChild(card);
    });
  }

  document.getElementById("refreshMemoryBtn").addEventListener("click", loadMemoryProfiles);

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
      if (!r.ok) throw new Error(d.detail || "Lỗi tạo hàng loạt prompt.");

      state.activeProfileId = d.profile.profile_id;
      state.lastBatchClips = d.clips || [];
      state.aiScenes = d.scenes_for_render || [];

      document.getElementById("characterBibleInput").value =
        `${d.profile.immutable_character_dna} | ${d.profile.immutable_outfit_dna} | Seed:${d.profile.face_seed}`;

      const banner = document.getElementById("memoryMatchBanner");
      banner.textContent = `🧠 ${d.match_reason}`;
      banner.classList.remove("hidden");

      const box = document.getElementById("scenesContainer");
      box.innerHTML = "";
      state.lastBatchClips.forEach((cl, idx) => {
        const card = document.createElement("div");
        card.className = "dl-card";
        card.innerHTML = `
          <div class="dl-card-top">
            <span class="dl-plat-tag">${cl.clip_title}</span>
            <button type="button" class="btn-ghost-sm cp-one">📋 Copy Prompt</button>
          </div>
          <div class="small-note" style="color:#38bdf8;">🔗 Khớp đầu cảnh: ${cl.entry_bridge.slice(0, 68)}...</div>
          <label class="small-note">Lời dẫn / Thoại (${cl.speaker_role}):</label>
          <textarea rows="2" class="ai-sc-narr" data-idx="${idx}"></textarea>
          <label class="small-note">Prompt Khóa DNA Liền Mạch (Veo 3 / Muse / Kling):</label>
          <textarea rows="3" class="ai-sc-veo" data-idx="${idx}"></textarea>
          <div class="small-note" style="color:#34d399;">➡️ Khớp sang cảnh sau: ${cl.exit_bridge.slice(0, 68)}...</div>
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

      await loadMemoryProfiles();
    } catch (err) {
      alert(err.message);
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
    setTimeout(() => (e.target.textContent = "📋 Copy Tất Cả Prompt"), 1500);
  });

  document.getElementById("downloadBatchTxtBtn").addEventListener("click", () => {
    const lines = [
      `=== BỘ PROMPT HÀNG LOẠT LIỀN MẠCH KHÔNG LỆCH ===`,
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
      lines.push(`Muse Prompt    : ${cl.muse_prompt}`);
      lines.push(`Kling Prompt   : ${cl.kling_prompt}`);
      lines.push(``);
    });
    const blob = new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "bo-prompt-hang-loat-lien-mach.txt";
    a.click();
  });

  function watchAiJob(jobId) {
    const panel = document.getElementById("aiCreatorResultCard");
    panel.classList.remove("hidden");
    document.getElementById("aiCompletedArea").classList.add("hidden");
    panel.scrollIntoView({ behavior: "smooth", block: "center" });

    const tmr = setInterval(async () => {
      const r = await fetch(`/api/creator/jobs/${jobId}`);
      if (!r.ok) return;
      const j = await r.json();
      document.getElementById("aiJobTitle").textContent = j.title;
      document.getElementById("aiJobMsg").textContent = j.message;
      document.getElementById("aiJobPct").textContent = `${j.progress}%`;
      document.getElementById("aiJobFill").style.width = `${j.progress}%`;

      if (j.status === "completed") {
        clearInterval(tmr);
        document.getElementById("aiCompletedArea").classList.remove("hidden");
        document.getElementById("aiResVideo").src = j.output_video_url;
        document.getElementById("aiDlMp4").href = `/api/creator/jobs/${j.job_id}/media/output.mp4?download=true`;
        const thBtn = document.getElementById("aiDlThumb");
        if (j.thumbnail_url) {
          thBtn.href = `/api/creator/jobs/${j.job_id}/media/thumbnail.jpg?download=true`;
          thBtn.classList.remove("hidden");
        } else {
          thBtn.classList.add("hidden");
        }
        document.getElementById("aiRevealBtn").onclick = () => revealPathInFinder(j.saved_disk_path);
        document.getElementById("aiSaveMacBtn").onclick = (ev) => saveToMacDownloads(j.saved_disk_path, ev.target);
        const gal = document.getElementById("aiGallery");
        gal.innerHTML = (j.preview_images || [])
          .map((u) => `<img src="${u}" style="width:100%;border-radius:10px;" />`)
          .join("");
        refreshVaultData();
      } else if (j.status === "failed") {
        clearInterval(tmr);
        document.getElementById("aiJobMsg").textContent = `❌ ${j.error || j.message}`;
      }
    }, 1300);
  }

  document.getElementById("createStoryMovieBtn").addEventListener("click", async () => {
    if (!state.aiScenes.length) await generateCreatorPrompts();
    const box = document.getElementById("scenesContainer");
    const scenes = state.aiScenes.map((sc, idx) => ({
      ...sc,
      narration: box.querySelector(`.ai-sc-narr[data-idx='${idx}']`)?.value.trim() || sc.narration,
      veo3_prompt: box.querySelector(`.ai-sc-veo[data-idx='${idx}']`)?.value.trim() || sc.veo3_prompt,
    }));
    const eng = document.getElementById("storyVideoEngineSelect").value;
    const key = document.getElementById("creatorCloudKeyInput").value.trim();
    const ep = document.getElementById("creatorEndpointInput").value.trim();
    const r = await fetch("/api/creator/story", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        story_title: (document.getElementById("storyIdeaInput").value.trim() || "Phim AI").slice(0, 50),
        profile_id: state.activeProfileId,
        character_bible: document.getElementById("characterBibleInput").value.trim(),
        scenes,
        video_engine: eng,
        aspect_ratio: document.getElementById("storyAspectSelect").value,
        voice_id: document.getElementById("storyVoiceSelect").value,
        narration_lang: document.getElementById("storyLangSelect").value,
        color_grade: document.getElementById("storyColorGradeSelect").value,
        transition: document.getElementById("storyTransitionSelect").value,
        gemini_api_key: key || null,
        veo_model: ep || "veo-3.0-generate-preview",
        muse_api_key: key || null,
        muse_model_endpoint: eng === "veo3" ? null : ep || null,
      }),
    });
    const j = await r.json();
    if (r.ok) watchAiJob(j.job_id);
    else alert(j.detail);
  });

  document.getElementById("createDanceBtn").addEventListener("click", async () => {
    const fd = new FormData();
    fd.append(
      "request_json",
      JSON.stringify({
        title: "MV Nhân Vật Nữ Nhảy Theo Nhạc",
        preset_id: document.getElementById("dancerPresetSelect").value,
        custom_character_prompt: document.getElementById("customDancerInput").value.trim(),
        dance_style_id: document.getElementById("danceStyleSelect").value,
        motion_mode: document.getElementById("danceMotionModeSelect").value,
        camera_cut_mode: document.getElementById("danceCamCutSelect").value,
        stage_particles: document.getElementById("stageParticlesSelect").value,
        builtin_beat_id: document.getElementById("builtinBeatSelect").value,
        music_url: document.getElementById("danceMusicUrlInput").value.trim(),
        duration_seconds: parseFloat(document.getElementById("danceDurRange").value),
        aspect_ratio: "9:16",
      })
    );
    const pf = document.getElementById("dancerPhotoInput").files[0];
    if (pf) fd.append("photo", pf);
    const mf = document.getElementById("danceMusicInput").files[0];
    if (mf) fd.append("music", mf);
    const r = await fetch("/api/creator/dance", { method: "POST", body: fd });
    const j = await r.json();
    if (r.ok) watchAiJob(j.job_id);
    else alert(j.detail);
  });

  document.getElementById("createMcBtn").addEventListener("click", async () => {
    const fd = new FormData();
    fd.append(
      "request_json",
      JSON.stringify({
        title: "Nữ MC AI Thuyết Minh",
        preset_id: document.getElementById("mcPresetSelect").value,
        custom_avatar_prompt: document.getElementById("mcCustomPromptInput").value.trim(),
        script_text: document.getElementById("mcScriptInput").value.trim(),
        voice_id: document.getElementById("mcVoiceSelect").value,
        aspect_ratio: "9:16",
      })
    );
    const pf = document.getElementById("mcPhotoInput").files[0];
    if (pf) fd.append("photo", pf);
    const r = await fetch("/api/creator/talking", { method: "POST", body: fd });
    const j = await r.json();
    if (r.ok) watchAiJob(j.job_id);
    else alert(j.detail);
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
    if (!files.length) return alert("Hãy chọn các tệp video cần nối!");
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
  // ROOM 5: 24/7 LIVESTREAMING & MULTI-PLATFORM AUTO-PUBLISHER
  // ===========================================================================
  document.getElementById("startLiveBtn").addEventListener("click", async () => {
    const videoPaths = Array.from(liveVideosSelect.selectedOptions).map((o) => o.value);
    if (!videoPaths.length) return alert("Hãy chọn ít nhất 1 video từ danh sách trên để phát trực tiếp!");

    const dests = [];
    if (document.getElementById("liveYtCheck").checked) {
      dests.push({ platform: "youtube", server_url: "", stream_key: document.getElementById("liveYtKey").value.trim(), enabled: true });
    }
    if (document.getElementById("liveFbCheck").checked) {
      dests.push({ platform: "facebook", server_url: "", stream_key: document.getElementById("liveFbKey").value.trim(), enabled: true });
    }
    if (document.getElementById("liveTtCheck").checked) {
      dests.push({ platform: "tiktok", server_url: document.getElementById("liveTtServer").value.trim(), stream_key: document.getElementById("liveTtKey").value.trim(), enabled: true });
    }
    if (document.getElementById("liveCustomCheck").checked) {
      dests.push({ platform: "custom", server_url: document.getElementById("liveCustomServer").value.trim(), stream_key: document.getElementById("liveCustomKey").value.trim(), enabled: true });
    }

    const r = await fetch("/api/live/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: `Live 24/7 (${videoPaths.length} video)`,
        video_paths: videoPaths,
        destinations: dests,
        loop_forever: document.getElementById("liveLoopCheck").checked,
        auto_reconnect: document.getElementById("liveReconnectCheck").checked,
        resolution: document.getElementById("liveResSelect").value,
        bitrate_kbps: parseInt(document.getElementById("liveBitrateInput").value || "3200", 10),
      }),
    });
    const d = await r.json();
    if (!r.ok) return alert(d.detail);
    loadLiveSessions();
    if (!state.livePollTimer) state.livePollTimer = setInterval(loadLiveSessions, 2000);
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
      const isLive = s.status === "live" || s.status === "starting" || s.status === "reconnecting";
      div.innerHTML = `
        <div class="dl-card-top">
          <strong>${isLive ? "🔴 ĐANG PHÁT LIVE" : "⏹️ ĐÃ DỪNG"} • ${s.active_platforms.join(" + ")}</strong>
          <span>⏱️ ${s.uptime_seconds}s • ${s.current_fps || ""} ${s.current_bitrate || ""}</span>
        </div>
        <div class="small-note" style="margin-top:4px;color:#cbd5e1;">${(s.recent_logs || []).slice(-2).join(" | ") || s.error || ""}</div>
        ${isLive ? `<button type="button" class="btn-ghost-sm" style="margin-top:8px;color:#fca5a5;">⏹️ Dừng Phát Trực Tiếp</button>` : ""}
      `;
      if (isLive) {
        div.querySelector("button").addEventListener("click", async () => {
          await fetch(`/api/live/${s.stream_id}/stop`, { method: "POST" });
          loadLiveSessions();
        });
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
    if (r.ok) alert("✓ Đã lưu cấu hình tài khoản API đăng tự động!");
  });

  document.getElementById("submitPublishBtn").addEventListener("click", async () => {
    const platforms = [];
    if (document.getElementById("pubYtCheck").checked) platforms.push("youtube");
    if (document.getElementById("pubTtCheck").checked) platforms.push("tiktok");
    if (document.getElementById("pubFbCheck").checked) platforms.push("facebook");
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
    if (!r.ok) return alert(d.detail);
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
  // INITIALIZE ALL CONFIGS
  // ===========================================================================
  async function loadLatestBatchReadOnly() {
    try {
      const r = await fetch("/api/memory/batches");
      if (!r.ok) return;
      const batches = await r.json();
      if (!batches.length) return;
      const d = batches[0];
      state.activeProfileId = d.profile_id || null;
      state.lastBatchClips = d.clips || [];
      state.aiScenes = (d.clips || []).map((cl) => ({
        scene_number: cl.clip_number,
        title: cl.clip_title,
        speaker_role: cl.speaker_role || "narrator",
        narration: cl.narration,
        veo3_prompt: cl.veo3_prompt,
        muse_prompt: cl.muse_prompt,
        camera_motion: cl.camera_motion || "zoom_in",
        duration_hint: cl.duration_seconds || 5.2,
      }));
      if (d.character_dna) {
        document.getElementById("characterBibleInput").value = d.character_dna;
      }
      const box = document.getElementById("scenesContainer");
      box.innerHTML = "";
      state.lastBatchClips.forEach((cl, idx) => {
        const card = document.createElement("div");
        card.className = "dl-card";
        card.innerHTML = `
          <div class="dl-card-top">
            <span class="dl-plat-tag">${cl.clip_title}</span>
            <button type="button" class="btn-ghost-sm cp-one">📋 Copy Prompt</button>
          </div>
          <div class="small-note" style="color:#38bdf8;">🔗 Khớp đầu cảnh: ${(cl.entry_bridge || "").slice(0, 68)}...</div>
          <label class="small-note">Lời dẫn / Thoại (${cl.speaker_role}):</label>
          <textarea rows="2" class="ai-sc-narr" data-idx="${idx}"></textarea>
          <label class="small-note">Prompt Khóa DNA Liền Mạch (Veo 3 / Muse / Kling):</label>
          <textarea rows="3" class="ai-sc-veo" data-idx="${idx}"></textarea>
          <div class="small-note" style="color:#34d399;">➡️ Khớp sang cảnh sau: ${(cl.exit_bridge || "").slice(0, 68)}...</div>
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
    } catch (_) {}
  }
  async function boot() {
    const r = await fetch("/api/config");
    const cfg = await r.json();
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
    fillOpts(sourceLangSelect, cfg.source_languages);
    fillOpts(targetLangSelect, cfg.target_languages);
    fillOpts(subThemeSelect, cfg.subtitle_themes);
    fillOpts(document.getElementById("storyVoiceSelect"), cfg.narration_voices);
    fillOpts(document.getElementById("mcVoiceSelect"), cfg.narration_voices);
    fillOpts(document.getElementById("storyColorGradeSelect"), cfg.color_grades);
    fillOpts(document.getElementById("dancerPresetSelect"), cfg.dancer_presets);
    fillOpts(document.getElementById("mcPresetSelect"), cfg.mc_presets);
    fillOpts(document.getElementById("danceStyleSelect"), cfg.dance_styles);
    fillOpts(document.getElementById("builtinBeatSelect"), cfg.builtin_beats);

    populateVoicesForLang("vi");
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

    const accR = await fetch("/api/publisher/accounts");
    if (accR.ok) {
      const acc = await accR.json();
      document.getElementById("accYtToken").value = acc.youtube_access_token || "";
      document.getElementById("accYtRefresh").value = acc.youtube_refresh_token || "";
      document.getElementById("accYtClientId").value = acc.youtube_client_id || "";
      document.getElementById("accYtClientSecret").value = acc.youtube_client_secret || "";
      document.getElementById("accFbPageId").value = acc.facebook_page_id || "";
      document.getElementById("accFbToken").value = acc.facebook_page_access_token || "";
      document.getElementById("accTtToken").value = acc.tiktok_access_token || "";
      document.getElementById("accWebhookUrl").value = acc.webhook_url || "";
    }

    await refreshVaultData();
    await loadDownloadsList();
    await loadTranslateHistory();
    await loadMemoryProfiles();
    await loadLatestBatchReadOnly();
  }

  boot();
})();
