(() => {
  "use strict";
  const $ = suffix => document.getElementById("plan" + suffix);
  const api = "/api/creator/plans";
  const movieAPI = "/api/creator/muse/auto";
  const pool = document.getElementById("c-muse");
  const movieLabels = {
    checking: "Đang kiểm tra", planning: "Viết prompt", rendering: "Tạo video",
    assembling: "Ghép phim", pausing: "Đang dừng", paused: "Đã tạm dừng",
    failed: "Cần kiểm tra", completed: "Hoàn tất",
  };
  let film, pending = false, offline = false, timer, filmToken = 0;
  const working = () => ["checking", "planning", "rendering", "assembling", "pausing"].includes(film?.status);
  const providers = { local: "Viết trên máy", ollama: "Ollama · Trên máy", gemini: "Gemini", openai: "OpenAI", deepseek: "DeepSeek", groq: "Groq" };
  const intro = $("Intro").textContent;
  const ideaHint = $("Idea").placeholder;
  const defaultVoice = "vi-VN-HoaiMyNeural";
  const germanVoice = "de-dialogue";
  const germanSpeech = "Cần Internet. NovaCut gửi lời thoại tiếng Đức đến Microsoft Edge để tạo giọng Katja và Conrad.";
  const speakerName = shot => shot.speaker === "male" ? "Conrad · Nam" : "Katja · Nữ";
  const filmLabel = data => data.status !== "checking" ? movieLabels[data.status] :
    data.renderer === "local" ? "Kiểm tra công cụ" : data.renderer === "veo3" ? "Kiểm tra Veo 3.1" : movieLabels.checking;
  const chosenRenderer = () => $("GermanLevel").value ? $("Renderer").value : $("VideoRenderer").value;
  const isWeb = renderer => renderer === "flow_web" || renderer === "muse_web";
  const webService = renderer => renderer === "flow_web" ? "Google Flow" : "Muse";
  const targetSeconds = () => [30, 60, 120, 180].includes(Number($("Target").value)) ? Number($("Target").value) : 0;
  const clipSeconds = (renderer, duration, target) => target && renderer === "veo3" ? 6 : duration;
  let customTiming;
  let transferEngine = "muse";
  const voices = {
    [defaultVoice]: "Hoài My · Nữ",
    "vi-VN-NamMinhNeural": "Nam Minh · Nam",
    system: "Linh · macOS",
    vieneu: "VieNeu · Trên máy",
    piper: "Piper · Trên máy",
    none: "Giữ tiếng gốc",
  };
  let localVoices = [];
  function setVoices(control, selected) {
    const options = Object.entries(voices).flatMap(([id, label]) => {
      const unavailable = ["system", "vieneu", "piper"].includes(id) && !localVoices.includes(id);
      if (unavailable && id !== selected) return [];
      return [new Option(label + (unavailable ? " · Chưa sẵn sàng" : ""), id)];
    });
    control.replaceChildren(...options);
    control.value = selected;
  }
  function voiceInfo(control, veo) {
    const voice = control.value;
    const none = Array.from(control.options).find(option => option.value === "none");
    if (none) none.textContent = veo ? "Không âm thanh" : voices.none;
    if (voice === "none" && veo) return "Phim Veo sẽ không có âm thanh. Chọn giọng đọc để lồng tiếng.";
    if (voice === "none") return "Phim giữ âm thanh gốc của các cảnh.";
    if (voice.startsWith("vi-VN-")) return "Khi tạo phim, NovaCut gửi lời dẫn đến Microsoft Edge để đọc bằng tiếng Việt.";
    if (!localVoices.includes(voice)) return "Giọng này chưa sẵn sàng. Hãy kiểm tra cài đặt hoặc chọn giọng khác.";
    return voice === "vieneu" ? "VieNeu đọc lời dẫn trên máy. Lần đầu sử dụng có thể cần tải mô hình." : "Lời dẫn được đọc trên máy.";
  }
  setVoices($("Voice"), defaultVoice);
  const pageSize = 10;
  let draft, parent, busy = false, dirty = false, pause = false, selected = 0, historyToken = 0, chunk = 8;
  const germanDraft = () => !!draft?.brief.german_level;
  const fields = ["Action", "Camera", "Narration", "End", "Translation"];
  const editFields = () => fields.filter(name => name !== "Translation" || germanDraft());
  const fmt = n => n.toLocaleString("vi-VN");
  const pad = n => String(n).padStart(2, "0");
  function clock(seconds, full = false) {
    const h = Math.floor(seconds / 3600);
    return (h || full ? pad(h) + ":" : "") + pad(Math.floor(seconds / 60) % 60) + ":" + pad(seconds % 60);
  }
  const timeLabel = seconds => seconds < 60 ? seconds + " giây" :
    [Math.floor(seconds / 60) + " phút", seconds % 60 ? seconds % 60 + " giây" : ""].filter(Boolean).join(" ");
  const promptText = plan => plan.shots.map(s => s.prompt.replace(/[\r\n]+/g, " ").trim()).join("\n");
  const dialogueText = plan => plan.shots.map(s =>
    `${s.index}. ${speakerName(s)}\n${s.narration}\n${s.translation}`).join("\n\n");
  function subtitles(plan) {
    const duration = plan.brief.duration;
    let n = 0;
    return plan.shots.filter(s => s.narration.trim()).map(s => {
      const start = (s.index - 1) * duration;
      const line = plan.brief.german_level ? s.narration + "\n" + s.translation : s.narration;
      return `${++n}\n${clock(start, true)},000 --> ${clock(start + duration, true)},000\n${line}\n`;
    }).join("\n");
  }

  async function request(path = "", method = "GET", body) {
    const response = await fetch(api + path, {
      method, cache: "no-store",
      ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok || !result) {
      throw new Error(typeof result?.detail === "string" ? result.detail : "Chưa lưu được kịch bản. Kiểm tra nội dung và kết nối với NovaCut.");
    }
    return result;
  }

  function tell(text = "", error = false) {
    $("Status").textContent = text;
    $("Status").dataset.error = String(error);
  }

  function showNotes(prefix, data) {
    const notes = $(prefix + "Notes");
    const lines = [["Người xem", data.audience], ["Mục đích", data.purpose], ["Mở đầu", data.hook]]
      .filter(([, text]) => text);
    const captions = (data.captions || []).filter(text => text?.trim()).slice(0, 3);
    notes.hidden = !lines.length && !captions.length;
    if (notes.dataset.id !== data.id) notes.open = false;
    notes.dataset.id = data.id;
    $(prefix + "NotesTitle").textContent = [
      lines.length ? "Người xem, mục đích và mở đầu" : "",
      captions.length ? `${captions.length} caption cho Facebook và TikTok` : "",
    ].filter(Boolean).join(" · ");
    $(prefix + "Brief").replaceChildren(...lines.flatMap(([label, text]) => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = text;
      return [dt, dd];
    }));
    $(prefix + "Captions").replaceChildren(...captions.map((caption, i) => {
      const row = document.createElement("li"), text = document.createElement("span"), btn = document.createElement("button");
      text.textContent = caption;
      btn.type = "button";
      btn.className = "fp-link";
      btn.textContent = "Sao chép";
      btn.setAttribute("aria-label", "Sao chép caption " + (i + 1));
      btn.setAttribute("aria-live", "polite");
      btn.onclick = async () => {
        try { await navigator.clipboard.writeText(caption); btn.textContent = "Đã chép"; }
        catch { btn.textContent = "Hãy chọn chữ để chép"; }
      };
      row.append(text, btn);
      return row;
    }));
  }

  function updateNotes(data) {
    for (const key of ["audience", "purpose", "hook", "captions"]) {
      if (key in data) draft[key] = data[key];
    }
    showNotes("Draft", draft);
  }

  function renderCost(renderer, count, duration, target) {
    if (isWeb(renderer)) {
      return `Bạn tự tạo video trên ${webService(renderer)}, rồi nhập một video dài hoặc mỗi cảnh một clip vào NovaCut. ` +
        "Không cần API video. Trang web có thể trừ hạn mức của tài khoản.";
    }
    if (renderer === "veo3") {
      pool.prepareVeo();
      const billable = clipSeconds(renderer, duration, target);
      return `${pool.veoSummary(!!target)}. Google Cloud tính phí cho ${fmt(count)} video × ${billable} giây (${fmt(count * billable)} giây). ` +
        (target ? "Mỗi cảnh 6 giây sẽ được co về 5 giây khi ghép phim. " : "Chọn 4, 6 hoặc 8 giây mỗi cảnh. ") +
        "Veo tạo video 720p không có âm thanh gốc. NovaCut dịch prompt tiếng Việt bằng Google Translate trước khi gửi đến Google Cloud.";
    }
    return renderer === "local" ? "Dựng 2D trên máy với hai nhân vật cố định và bối cảnh vẽ sẵn. Không cần tài khoản Muse." :
      `Tạo phim sẽ dùng hạn mức Muse cho ${fmt(count)} video × ${duration} giây.`;
  }

  function timingInfo(renderer, target) {
    if (!target) return "";
    const length = `${target / 5} cảnh × 5 giây = ${timeLabel(target)}. `;
    if (renderer === "local") return length + "Mỗi cảnh có một lượt thoại.";
    if (isWeb(renderer)) return length + "Bạn có thể dùng khung cuối cảnh trước để bắt đầu cảnh tiếp theo.";
    return length + "Tạo lần lượt từng cảnh, dùng khung cuối cảnh trước để nối cảnh sau.";
  }

  function draftTracks() {
    return germanDraft() ? {voice: germanVoice, subtitles: true} :
      {voice: $("DraftVoice").value, subtitles: $("DraftSubtitles").checked};
  }

  function closeWeb() {
    if (!$("WebFilm").hidden) window.NovaWebFilm?.close();
    $("WebFilm").hidden = true;
  }

  function openWeb(scroll = true) {
    const renderer = $("DraftRenderer").value;
    if (!isWeb(renderer) || !draft || dirty || draft.shots.length !== draft.brief.count) return;
    if (!window.NovaWebFilm?.open) return tell("Chưa tải được công cụ làm phim trên web. Hãy tải lại NovaCut.", true);
    $("WebFilm").hidden = false;
    window.NovaWebFilm.open(draft, renderer, draftTracks());
    if (scroll) $("WebFilm").scrollIntoView({block: "nearest"});
  }

  function describeDraftFilm() {
    const {count, duration, ratio, target_seconds: target} = draft.brief;
    const renderer = $("DraftRenderer").value;
    const web = isWeb(renderer), german = germanDraft();
    const error = renderer === "veo3" && pool.veoFormatError(clipSeconds(renderer, duration, target), ratio);
    $("DraftFilm").hidden = !german && !target && !web;
    $("DraftVoiceFields").hidden = german || $("DraftFilm").hidden;
    $("DraftVoiceInfo").textContent = voiceInfo($("DraftVoice"), renderer === "veo3");
    $("UseWeb").hidden = web;
    $("Muse").hidden = german || !!target || web;
    $("DraftAuto").textContent = web ? "Dùng tài khoản web" : "Tạo phim từ kịch bản này";
    $("DraftVeo").hidden = renderer !== "veo3";
    $("DraftCost").textContent = error ? error + " Chọn Sửa ý tưởng để điều chỉnh." :
      [timingInfo(renderer, target), renderCost(renderer, count, duration, target), german && germanSpeech].filter(Boolean).join(" ");
  }
  $("DraftRenderer").onchange = () => {
    transferEngine = $("DraftRenderer").value;
    if (!isWeb(transferEngine)) closeWeb();
    describeDraftFilm();
    controls();
    if (isWeb(transferEngine)) openWeb();
  };
  $("UseWeb").onclick = () => {
    if ($("UseWeb").disabled || !draft) return;
    $("DraftRenderer").value = transferEngine === "veo3" ? "flow_web" : "muse_web";
    $("DraftRenderer").onchange();
  };
  $("DraftVoice").onchange = $("DraftSubtitles").onchange = () => {
    describeDraftFilm();
    if (!$("WebFilm").hidden) openWeb(false);
  };
  document.addEventListener("novacut:veo", () => {
    describe();
    if (draft) describeDraftFilm();
  });

  function labelAuto() {
    const level = $("GermanLevel").value;
    const web = isWeb(chosenRenderer());
    $("Auto").disabled = pending || working() || busy || (!web && (!film || offline));
    $("Auto").textContent = working() ? filmLabel(film) + "…" : pending ? "Đang xử lý…" :
      web ? "Viết kịch bản cho " + webService(chosenRenderer()) :
      level ? "Tạo hoạt hình tiếng Đức " + level : "Tạo phim tự động";
  }

  function writingInfo(provider, level, valid, count) {
    if (provider === "ollama") return "Ollama viết kịch bản trên máy.";
    if (provider !== "local") {
      const usage = valid ? "Dự kiến " + fmt(Math.ceil(count / chunk)) + " lượt gọi AI. " : "";
      return `Gửi ý tưởng và chi tiết cảnh đến ${providers[provider]}. ${usage}Có thể tính phí.`;
    }
    if (level) return "Viết trên máy có 9 chủ đề mẫu" + (targetSeconds() ? "." : ", mỗi chủ đề từ 2 đến 6 cảnh.") +
      " Với ý tưởng khác, hãy chọn AI ở mục Cách viết.";
    return count > 20 ? "Với phim dài, hãy viết các mốc truyện trên từng dòng hoặc dùng AI để tránh lặp cảnh." :
      "Chia cảnh theo mẫu trên máy. Chọn AI để phát triển thêm cốt truyện.";
  }

  function describe() {
    const target = targetSeconds();
    if (target) {
      customTiming ??= {count: $("Count").value, duration: $("Duration").value};
      $("Count").value = String(target / 5);
      $("Duration").value = "5";
    } else if (customTiming) {
      $("Count").value = customTiming.count;
      $("Duration").value = customTiming.duration;
      customTiming = null;
    }
    $("Count").disabled = $("Duration").disabled = !!target;
    const count = Number($("Count").value), duration = Number($("Duration").value);
    const provider = $("Provider").value;
    const level = $("GermanLevel").value;
    const renderer = chosenRenderer(), veo = renderer === "veo3", web = isWeb(renderer);
    const minCount = level ? 2 : 1, maxCount = level && provider === "local" && !target ? 6 : 1000;
    const minDuration = level || veo ? 4 : 1;
    $("Count").min = minCount;
    $("Count").max = maxCount;
    $("Duration").min = minDuration;
    $("Duration").max = veo ? 8 : 60;
    $("Duration").step = veo && !target ? 2 : 1;
    for (const opt of $("Ratio").options) opt.disabled = veo && !["9:16", "16:9"].includes(opt.value);
    const formatError = veo && pool.veoFormatError(clipSeconds(renderer, duration, target), $("Ratio").value);
    const valid = count >= minCount && count <= maxCount && duration >= minDuration && duration <= 60
      && Number.isInteger(count) && Number.isInteger(duration);
    const voice = $("Voice").value;
    $("RendererField").hidden = $("Topic").hidden = !level;
    $("VideoField").hidden = $("VoiceFields").hidden = !!level;
    $("Example").hidden = !!level || !!parent;
    $("Setup").hidden = renderer === "local" || web;
    $("Setup").textContent = veo ? "Cài đặt Veo 3.1" : "Cài đặt Muse";
    $("Idea").placeholder = level ? "Ví dụ, hai người bạn mua vé tàu đi Berlin." : ideaHint;
    $("GermanTip").textContent = level ? `Hội thoại ${level}, mỗi cảnh một lượt thoại. ` +
      (web ? `Tạo hình ảnh trên ${webService(renderer)}, lồng tiếng và ghép phim trong NovaCut.` :
        renderer === "local" ? (target ? "Hoạt hình 2D trên máy." : "Thời lượng mỗi cảnh tự rút ngắn theo câu thoại.") :
        `${veo ? "Veo 3.1" : "Muse"} tạo hình ảnh riêng theo kịch bản.`) :
      "Chọn trình độ A1 đến C1 để tạo hoạt hình có hội thoại nam nữ và phụ đề Đức – Việt.";
    $("SettingsTitle").textContent = level ? "Tuỳ chỉnh nội dung và hình ảnh" : "Tuỳ chỉnh nội dung, hình ảnh và giọng đọc";
    const voiceLabel = veo && voice === "none" ? "Không âm thanh" : voices[voice];
    $("Format").textContent = level ? "Katja và Conrad · Phụ đề Đức – Việt" :
      `${voiceLabel} · ${$("Subtitles").checked ? "Có phụ đề" : "Không phụ đề"}`;
    $("VoiceInfo").textContent = level ? germanSpeech : voiceInfo($("Voice"), veo);
    $("Timing").hidden = !target;
    $("Timing").textContent = timingInfo(renderer, target);
    $("Length").textContent = formatError || (valid ? `${fmt(count)} cảnh · ${target ? "" : renderer === "local" ? "tối đa " : "khoảng "}${timeLabel(count * duration)}` :
      `${minCount}–${fmt(maxCount)} cảnh, ${veo ? "4, 6 hoặc 8" : minDuration + "–60"} giây mỗi cảnh`);
    $("Generate").hidden = web;
    $("Generate").textContent = level || target ? "Viết kịch bản trước" : valid ? `Chỉ tạo ${fmt(count)} prompt` : "Chỉ tạo prompt";
    labelAuto();
    $("Cost").textContent = valid && !formatError ? renderCost(renderer, count, duration, target) : "";
    $("Mode").textContent = writingInfo(provider, level, valid, count);
    $("Connect").hidden = provider !== "local" || $("Provider").options.length > 1;
    if (!draft && !parent) $("Intro").textContent = web ?
      `NovaCut viết kịch bản. Bạn tạo clip trên ${webService(renderer)} rồi nhập về đây để ghép và xuất phim.` : level ?
      "Nhập ý tưởng hoặc chọn chủ đề mẫu. NovaCut viết hội thoại, dựng hoạt hình, lồng tiếng và xuất MP4." : intro;
  }
  $("Target").onchange = describe;

  // Keep writer choices separate. Entering German mode may prefer an available
  // local model, but must never silently pick a paid provider from the list.
  let defaultProvider = "local", germanWriter = "", regularWriter = "", inGerman = false;
  const hasProvider = name => Array.from($("Provider").options).some(o => o.value === name);
  function chooseWriter(name) {
    $("Provider").value = hasProvider(name) ? name : "local";
  }
  $("Provider").onchange = () => {
    if ($("GermanLevel").value) germanWriter = $("Provider").value;
    describe();
  };
  $("GermanLevel").onchange = () => {
    const enabled = !!$("GermanLevel").value;
    if (enabled && !inGerman) {
      regularWriter = $("Provider").value;
      chooseWriter(germanWriter || "ollama");
    } else if (!enabled && inGerman) {
      chooseWriter(regularWriter || defaultProvider);
    }
    inGerman = enabled;
    describe();
  };
  async function history(preferred) {
    const token = ++historyToken;
    try {
      const data = await request();
      if (token !== historyToken) return;
      chunk = data.chunk;
      $("History").replaceChildren(new Option(`Kịch bản đã lưu (${data.plans.length})`, ""),
        ...data.plans.map(p => new Option(`${p.title} · ${p.ready}/${p.count} · ${new Date(p.updated * 1000).toLocaleDateString("vi-VN")}`, p.id)));
      $("History").hidden = !data.plans.length;
      const names = ["local", ...data.providers];
      if (preferred === "ollama" && names.includes(preferred)) defaultProvider = preferred;
      const selected = preferred || (inGerman && !germanWriter && $("Provider").value === "local" ? "ollama" : $("Provider").value);
      $("Provider").replaceChildren(...names.map(name => new Option(providers[name], name)));
      $("Provider").value = names.includes(selected) ? selected : "local";
      describe();
    } catch {
      if (!busy && !draft) tell("Chưa đọc được kịch bản đã lưu. Hãy kiểm tra NovaCut và tải lại trang.", true);
    }
  }

  function controls() {
    const incomplete = !!draft && draft.shots.length < draft.brief.count;
    const running = pending || working();
    const locked = busy || !!(running && draft && draft.id === film?.plan_id);
    $("Fields").disabled = busy || running;
    $("New").disabled = $("History").disabled = busy || running;
    labelAuto();
    $("DraftAuto").disabled = running || busy || dirty || incomplete ||
      (!isWeb($("DraftRenderer").value) && (!film || offline));
    $("UseWeb").disabled = running || busy || dirty || incomplete;
    $("WebFilm").inert = busy || dirty || incomplete;
    $("DraftVoice").disabled = $("DraftSubtitles").disabled = busy || running;
    $("DraftRenderer").disabled = busy || running;
    $("Films").disabled = running || busy || offline;
    $("Rejoin").disabled = running || busy || dirty || offline;
    for (const key of ["FilmPause", "FilmResume", "FilmRetry", "FilmPlan"]) {
      $(key).disabled = pending || busy || offline;
    }
    if (dirty) $("FilmResume").disabled = $("FilmRetry").disabled = true;
    $("Pause").hidden = !busy || !incomplete;
    $("Resume").hidden = locked || !incomplete;
    $("Progress").hidden = !incomplete;
    $("Changes").hidden = !dirty;
    // Avoid switching shots while a request is saving a local edit.
    $("Shots").inert = busy && dirty;
    $("Pages").inert = busy && dirty;
    $("Preview").hidden = dirty;
    $("Undo").disabled = $("Save").disabled = locked;
    for (const name of fields) $(name).disabled = locked;
    for (const name of ["Copy", "CopyAll", "Txt", "Dialogue", "Srt", "Continue", "Revise", "Story", "Delete", "Muse"]) {
      $(name).disabled = locked || dirty || (incomplete && ["Continue", "Story", "Muse"].includes(name));
    }
    $("Muse").textContent = draft ? `Chuyển ${fmt(draft.shots.length)} cảnh sang ${transferEngine === "veo3" ? "Veo 3.1" : "Muse"} →` : "Chuyển sang Muse →";
  }

  async function run(fn) {
    if (busy) return;
    busy = true;
    tell();
    controls();
    try { await fn(); }
    catch (err) { tell(err.message || "Không thể hoàn tất. Hãy thử lại.", true); }
    finally { busy = false; controls(); }
  }

  function canLeave() {
    return !dirty || confirm("Bỏ các thay đổi chưa lưu ở cảnh đang sửa?");
  }

  function compose(mode = "new") {
    if (busy || !canLeave()) return;
    const source = draft;
    closeWeb();
    if (source && !germanDraft() && !$("DraftVoiceFields").hidden) {
      setVoices($("Voice"), $("DraftVoice").value);
      $("Subtitles").checked = $("DraftSubtitles").checked;
    }
    parent = mode === "continue" ? source : null;
    draft = null;
    dirty = false;
    $("Form").hidden = false;
    $("Result").hidden = true;
    $("New").hidden = mode === "new";
    $("Heading").textContent = parent ? "Kể tiếp câu chuyện" : "Bạn muốn làm phim gì?";
    $("Intro").textContent = parent ?
      `Nối từ “${parent.title}”. Giữ nhân vật, bối cảnh, phong cách và tỉ lệ. Khung đầu sẽ là ${parent.shots.at(-1).end}` :
      intro;
    $("Identity").hidden = $("Ratio").disabled = $("GermanLevel").disabled = !!parent;
    $("GermanLevel").value = mode === "new" ? "" : source.brief.german_level || "";
    inGerman = !!$("GermanLevel").value;
    $("Renderer").value = inGerman ? $("DraftRenderer").value : "local";
    $("VideoRenderer").value = mode === "new" || inGerman ? "muse" : transferEngine;
    $("Target").value = mode === "new" ? "" : String(source.brief.target_seconds || "");
    customTiming = targetSeconds() ? {count: "6", duration: "8"} : null;
    $("Locks").open = mode === "revise";
    $("Idea").value = mode === "revise" ? source.brief.idea : "";
    for (const name of ["Audience", "Purpose", "Character", "Style", "Setting", "Count", "Duration", "Ratio"]) {
      const key = name.toLowerCase();
      $(name).value = mode === "new" ? ({ count: 6, duration: 8, ratio: "9:16" }[key] ?? "") : source.brief[key] ?? "";
    }
    chooseWriter(mode === "new" ? defaultProvider : source.provider);
    regularWriter = defaultProvider;
    if (inGerman) germanWriter = $("Provider").value;
    $("History").value = "";
    tell();
    describe();
    controls();
    $("Idea").focus();
  }

  function renderList() {
    const size = draft.shots.length, d = draft.brief.duration;
    const page = Math.floor(selected / pageSize), pages = Math.ceil(size / pageSize);
    $("Pages").hidden = pages <= 1;
    $("Page").textContent = `${page + 1} / ${pages}`;
    $("Prev").disabled = page === 0;
    $("Next").disabled = page + 1 >= pages;
    $("Size").textContent = fmt(size) + " cảnh";
    const buttons = draft.shots.slice(page * pageSize, (page + 1) * pageSize).map(s => {
      const index = s.index - 1;
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-current", String(index === selected));
      button.title = s.title;
      const number = document.createElement("b"), name = document.createElement("span"), when = document.createElement("small");
      number.textContent = pad(s.index);
      name.textContent = s.title;
      when.textContent = germanDraft() ? speakerName(s) : clock(index * d) + " – " + clock((index + 1) * d);
      button.append(number, name, when);
      button.onclick = () => choose(index);
      return button;
    });
    $("Shots").replaceChildren(...buttons);
    const item = buttons[selected % pageSize];
    const strip = $("Shots");
    if (item && (item.offsetLeft < strip.scrollLeft || item.offsetLeft + item.offsetWidth > strip.clientWidth + strip.scrollLeft)) {
      strip.scrollLeft = item.offsetLeft;
    }
    if (item && (item.offsetTop < strip.scrollTop || item.offsetTop + item.offsetHeight > strip.clientHeight + strip.scrollTop)) {
      strip.scrollTop = item.offsetTop;
    }
  }

  function choose(index, force = false) {
    if (!force && ((busy && dirty) || index === selected || !canLeave())) return;
    selected = Math.max(0, Math.min(index, draft.shots.length - 1));
    const shot = draft.shots[selected];
    dirty = false;
    $("SceneTitle").textContent = `Cảnh ${shot.index} · ${shot.title}`;
    $("JoinLabel").textContent = selected ? `Nối từ cuối cảnh ${selected}` : draft.continue_from ? "Nối từ tập trước" : "Khung hình đầu";
    $("Start").textContent = shot.start;
    $("Prompt").textContent = shot.prompt;
    $("NarrationTitle").textContent = germanDraft() ? "Lời thoại tiếng Đức · " + speakerName(shot) : "Lời dẫn";
    $("Narration").lang = germanDraft() ? "de" : "vi";
    $("Narration").maxLength = germanDraft() ? 160 : 360;
    fields.forEach(name => { $(name).value = shot[name.toLowerCase()] ?? ""; });
    renderList();
    controls();
  }

  function show(plan, renderer = "local") {
    closeWeb();
    draft = plan;
    transferEngine = renderer === "local" && !germanDraft() ? "muse" : renderer;
    parent = null;
    $("Form").hidden = true;
    $("Result").hidden = $("New").hidden = false;
    const b = draft.brief;
    $("Heading").textContent = draft.title;
    const german = germanDraft();
    $("Intro").textContent = (german ? "Hoạt hình tiếng Đức " + b.german_level + " · " : "") +
      `${fmt(b.count)} cảnh × ${b.duration} giây · ${timeLabel(b.count * b.duration)} dự kiến · ${b.ratio} · ${providers[draft.provider]}`;
    $("Story").hidden = german || !["9:16","16:9"].includes(b.ratio) || b.count > 20 || b.count < 2;
    $("TranslationField").hidden = $("Dialogue").hidden = !german;
    $("Srt").textContent = german ? "Tải SRT Đức – Việt dự kiến" : "Tải SRT dự kiến";
    for (const option of $("DraftRenderer").options) {
      option.disabled = option.hidden = !german && (option.value === "local" || (!b.target_seconds && !isWeb(option.value)));
    }
    $("DraftRenderer").value = transferEngine;
    setVoices($("DraftVoice"), $("Voice").value);
    $("DraftSubtitles").checked = $("Subtitles").checked;
    describeDraftFilm();
    $("Original").textContent = b.idea;
    $("Anchors").textContent = [b.character, b.setting, b.style].filter(Boolean).join(" · ");
    showNotes("Draft", draft);
    $("Meter").max = b.count;
    $("Meter").value = draft.shots.length;
    $("History").value = "";
    choose(0, true);
  }

  async function generateRest() {
    pause = false;
    $("Pause").disabled = false;
    try {
      while (draft.shots.length < draft.brief.count && !pause) {
        const n = draft.shots.length;
        tell(`Đã lưu ${n}/${draft.brief.count} cảnh. Đang viết cảnh ${n + 1}–${Math.min(n + chunk, draft.brief.count)}…`);
        const part = await request("/" + draft.id + "/next", "POST", { revision: draft.revision });
        draft.revision = part.revision;
        draft.shots.push(...part.shots);
        updateNotes(part);
        $("Meter").value = draft.shots.length;
        renderList();
      }
      tell(draft.shots.length < draft.brief.count ? "Đã tạm dừng. Mở lại kịch bản đã lưu để viết tiếp bất cứ lúc nào." :
        "Đã lưu trên máy. Kiểm tra các cảnh trước khi tạo video.");
      if (isWeb(transferEngine)) openWeb();
    } finally {
      history();
    }
  }

  $("Form").oninput = event => {
    if (event?.target?.tagName !== "TEXTAREA") describe();
  };
  $("Topic").onchange = () => {
    const topic = $("Topic").value;
    $("Topic").value = "";
    if (!topic || ($("Idea").value.trim() && !confirm("Thay ý tưởng đang nhập bằng chủ đề mẫu?"))) return;
    $("Idea").value = topic;
    $("Idea").focus();
  };
  $("Example").onclick = () => {
    if ($("Idea").value.trim() && !confirm("Thay ý tưởng đang nhập bằng ví dụ?")) return;
    $("Idea").value = "Một chú mèo vàng đeo khăn đỏ đi tìm chiếc chuông bạc trong khu chợ đêm Hội An.";
    $("Idea").focus();
  };
  $("New").onclick = () => compose();
  $("Revise").onclick = () => compose("revise");
  $("Continue").onclick = () => compose("continue");
  $("Connect").onclick = () => document.getElementById("openAiHubBtn").click();
  document.addEventListener("novacut:providers", event => history(event.detail?.provider));
  document.addEventListener("novacut:voices", async event => {
    const requested = event.detail?.voice;
    try {
      const response = await fetch(movieAPI, {cache: "no-store"});
      if (!response.ok) throw new Error();
      const data = await response.json();
      localVoices = data.local_voices || [];
      if (requested && !localVoices.includes(requested)) throw new Error();
      setVoices($("Voice"), requested || $("Voice").value);
      if (draft && !germanDraft()) {
        setVoices($("DraftVoice"), requested || $("DraftVoice").value);
        $("DraftVoice").onchange();
      }
      if (!$("Rejoin").hidden) {
        setVoices($("RejoinVoice"), $("RejoinVoice").value);
        describeRejoin();
      }
      describe();
      if (requested && $("GermanLevel").value) {
        tell("Hoạt hình tiếng Đức luôn dùng Katja và Conrad. Giọng vừa chọn sẽ dùng cho phim thường.");
      } else if (requested) {
        $("Locks").open = true;
        if (!$("Form").hidden) $("Voice").focus();
        tell("Đã chọn " + voices[requested] + " cho lần tạo phim mới.");
      }
    } catch {
      if (requested) tell("Chưa dùng được giọng này. Hãy kiểm tra lại trong Công cụ GitHub.", true);
    }
  });
  function planRequest() {
    const target = targetSeconds();
    const brief = {
      idea: $("Idea").value.trim(),
      ...(target ? {target_seconds: target, count: target / 5, duration: 5} :
        {count: Number($("Count").value), duration: Number($("Duration").value)}),
      ratio: $("Ratio").value, style: $("Style").value.trim(), character: $("Character").value.trim(),
      setting: $("Setting").value.trim(),
      audience: $("Audience").value.trim(), purpose: $("Purpose").value.trim(),
      ...($("GermanLevel").value ? {german_level: $("GermanLevel").value} : {}),
    };
    return {brief, provider: $("Provider").value, ...(parent ? {continue_from: parent.id, source_revision: parent.revision} : {})};
  }
  $("Form").onsubmit = event => {
    event.preventDefault();
    if ($("Fields").disabled) return;
    return writePlan(planRequest(), chosenRenderer());
  };
  function writePlan(body, renderer) {
    const {brief, provider} = body;
    if (!brief.idea) return tell("Hãy nhập ý tưởng trước khi tạo prompt.", true);
    if (!["local", "ollama"].includes(provider) && brief.count > chunk &&
        !confirm(`Dùng ${providers[provider]} để viết ${brief.count} cảnh với khoảng ${Math.ceil(brief.count / chunk)} lượt gọi AI? Có thể phát sinh chi phí.`)) return;
    return run(async () => {
      tell(provider === "local" ? "Đang chia cảnh trên máy…" : "Đang viết nhóm cảnh đầu tiên…");
      const plan = await request("", "POST", body);
      show(plan, renderer);
      await generateRest();
    });
  }
  $("Pause").onclick = () => { pause = true; $("Pause").disabled = true; tell("Đang hoàn tất nhóm hiện tại…"); };
  $("Resume").onclick = () => run(generateRest);
  function openPlan(id, renderer) {
    $("History").value = "";
    if (!id || !canLeave()) return;
    if (!draft && $("Idea").value.trim() && !confirm("Mở kịch bản đã lưu và bỏ nội dung đang nhập?")) return;
    run(async () => show(await request("/" + encodeURIComponent(id)), renderer));
  }
  $("History").onchange = () => openPlan($("History").value);
  $("Prev").onclick = () => choose((Math.floor(selected / pageSize) - 1) * pageSize);
  $("Next").onclick = () => choose((Math.floor(selected / pageSize) + 1) * pageSize);
  for (const name of fields) $(name).oninput = () => {
    dirty = editFields().some(key => $(key).value !== draft.shots[selected][key.toLowerCase()]);
    controls();
  };
  $("Undo").onclick = () => choose(selected, true);
  $("Save").onclick = () => {
    if (["Action", "Camera", "End"].some(key => !$(key).value.trim())) return tell("Hành động, góc máy và khung cuối cần có nội dung.", true);
    if (germanDraft() && (!$("Narration").value.trim() || !$("Translation").value.trim())) {
      return tell("Hãy nhập cả lời thoại tiếng Đức và phụ đề tiếng Việt.", true);
    }
    run(async () => {
      const body = { revision: draft.revision, index: selected + 1 };
      editFields().forEach(name => { body[name.toLowerCase()] = $(name).value.trim(); });
      const data = await request("/" + draft.id, "PATCH", body);
      draft.revision = data.revision;
      draft.shots.splice(body.index - 1, data.shots.length, ...data.shots);
      updateNotes(data);
      choose(body.index - 1, true);
      if (!$("WebFilm").hidden) openWeb(false);
      tell(data.shots.length === 2 ? "Đã lưu và cập nhật khung mở đầu cảnh kế tiếp." : "Đã lưu cảnh.");
    });
  };
  $("Delete").onclick = () => {
    if (!confirm(`Xóa kịch bản “${draft.title}” đã lưu trên máy? Các video và lô đã tạo vẫn được giữ.`)) return;
    run(async () => {
      await request(`/${draft.id}?revision=${draft.revision}`, "DELETE");
      await history();
      busy = false;
      compose();
    });
  };
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); tell("Đã sao chép prompt."); }
    catch { tell("Trình duyệt không cho sao chép. Hãy tải tệp TXT.", true); }
  }
  function download(text, ext) {
    if (!text) return tell("Kịch bản này chưa có lời dẫn.", true);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    a.download = (draft.title.replace(/[\\/:*?"<>|]/g, "-").slice(0, 48) || "novacut") + "." + ext;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  }
  $("Copy").onclick = () => copy(draft.shots[selected].prompt);
  $("CopyAll").onclick = () => copy(promptText(draft));
  $("Txt").onclick = () => download(promptText(draft), "txt");
  $("Dialogue").onclick = () => download(dialogueText(draft), "de-vi.txt");
  $("Srt").onclick = () => download(subtitles(draft), "srt");
  $("Muse").onclick = () => {
    if (isWeb(transferEngine) || draft.brief.target_seconds || germanDraft()) return;
    const target = document.getElementById("musePrompts");
    const prompts = promptText(draft);
    if (target.value.trim() && target.value.trim() !== prompts && !confirm("Thay danh sách prompt đang nhập ở Muse & Veo 3.1? Các lô đã tạo vẫn được giữ.")) return;
    pool.selectRenderer(transferEngine);
    target.value = prompts;
    document.getElementById("museRatio").value = draft.brief.ratio;
    document.getElementById("museCopies").value = "1";
    document.getElementById("museDuration").value = draft.brief.duration;
    target.dispatchEvent(new Event("input", {bubbles:true}));
    const notice = document.getElementById("musePlanInfo");
    notice.textContent = `${draft.title} · ${fmt(draft.shots.length)} cảnh theo thứ tự. Giữ 1 video mỗi prompt để ghép phim khi lô hoàn tất.`;
    notice.hidden = false;
    document.querySelector('[data-ctab="c-muse"]').click();
    document.getElementById("museTitle").scrollIntoView({ block: "center" });
  };
  $("Story").onclick = () => {
    if (document.querySelector("#scenesContainer .ai-sc-veo") && !confirm("Thay các cảnh đang mở trong trình dựng phim bằng kịch bản này?")) return;
    document.dispatchEvent(new CustomEvent("novacut:storyboard", {detail: draft}));
  };

  function describeRejoin() {
    $("RejoinInfo").textContent = voiceInfo($("RejoinVoice"), film?.renderer === "veo3");
  }
  $("RejoinVoice").onchange = describeRejoin;

  function showFilm(data) {
    const refreshPlans = data.plan_id && (data.plan_id !== film?.plan_id || data.status !== film?.status);
    if (Array.isArray(data.local_voices) && data.local_voices.join() !== localVoices.join()) {
      localVoices = data.local_voices;
      setVoices($("Voice"), $("Voice").value);
      describe();
    }
    const german = data.voice === germanVoice;
    const local = data.renderer === "local";
    const veo = data.renderer === "veo3";
    const rejoin = !german && data.can_resume && data.total && data.succeeded === data.total && data.can_change_tracks !== false;
    const reset = $("Rejoin").hidden || film?.id !== data.id;
    film = data;
    $("Rejoin").hidden = !rejoin;
    if (rejoin) {
      // A previous export may have used a voice that is no longer installed.
      // Never switch its narration to an online service implicitly.
      setVoices($("RejoinVoice"), reset ? data.voice || "none" : $("RejoinVoice").value);
      if (reset) $("RejoinSubtitles").checked = !!data.subtitles;
      describeRejoin();
    }
    $("Film").hidden = data.status === "idle";
    $("FilmError").textContent = "";
    if ($("Film").hidden) return;
    if (refreshPlans) history();
    // A paused storyboard may be open when its remaining prompts are
    // generated on the server. Do not leave a stale "Viết tiếp" action.
    if (!working() && !dirty && draft && draft.id === data.plan_id && draft.shots.length < data.planned) {
      run(async () => show(await request("/" + encodeURIComponent(data.plan_id)), data.renderer));
    }
    $("Film").dataset.status = data.status;
    $("FilmTitle").textContent = [filmLabel(data), veo && "Veo 3.1", german && "Đức – Việt",
      data.target_seconds && timeLabel(data.target_seconds), data.title].filter(Boolean).join(" · ");
    $("FilmMuse").hidden = local;
    $("FilmMuse").textContent = veo ? "Mở hàng đợi Veo" : "Mở Muse Pool";
    $("FilmVeo").hidden = !veo;
    if (veo) pool.prepareVeo();
    const recent = data.recent || [];
    $("Films").hidden = recent.length < 2;
    if (!$("Films").hidden) {
      $("Films").replaceChildren(...recent.map(f => new Option(`${filmLabel(f)} · ${f.title}`, f.id)));
      $("Films").value = data.id;
    }
    $("Stages").hidden = false;
    for (const [key, name, count] of [["Written", german ? "Kịch bản" : "Prompt", data.planned], ["Rendered", local ? "Cảnh 2D" : "Video", data.succeeded]]) {
      $(key).textContent = `${name} · ${fmt(count)}/${fmt(data.total)}`;
      $(key + "Bar").max = data.total;
      $(key + "Bar").value = count;
    }
    const percent = data.status === "completed" ? 100 : data.assembly?.progress || 0;
    $("Joined").textContent = `Ghép phim · ${percent}%`;
    $("JoinedBar").value = percent;
    $("FilmMessage").textContent = (data.status === "assembling" && data.assembly?.message) || data.message || "";
    if (!german && data.status === "failed" && !data.batch_id && !data.planned && /giọng|VieNeu|Linh/i.test(data.message)) {
      $("FilmMessage").textContent += " Bạn có thể chọn giọng khác trong Tuỳ chỉnh rồi bấm Tạo phim tự động.";
      $("Locks").open = true;
    }
    $("FilmPause").hidden = !data.can_pause;
    $("FilmResume").hidden = !data.can_resume;
    $("FilmResume").textContent = data.succeeded === data.total ? "Ghép lại phim" : "Tiếp tục";
    $("FilmRetry").hidden = !data.can_retry;
    $("FilmRetry").textContent = `Thử lại ${fmt(data.failed)} cảnh lỗi`;
    $("FilmPlan").hidden = working() || !data.plan_id;
    const url = data.assembly?.url;
    $("Watch").hidden = $("Download").hidden = data.status !== "completed" || !url?.startsWith("/api/creator/muse/batches/");
    if (!$("Watch").hidden) {
      $("Watch").href = url;
      $("Download").href = url + "?download=true";
    }
    const srt = data.assembly?.srt_url;
    $("FilmSrt").textContent = german ? "Tải phụ đề Đức – Việt .srt" : "Tải phụ đề .srt";
    $("FilmSrt").hidden = $("Watch").hidden || !srt?.startsWith("/api/creator/muse/batches/");
    if (!$("FilmSrt").hidden) $("FilmSrt").href = srt + "?download=true";
    if (data.status === "completed") showNotes("Film", data);
    else $("FilmNotes").hidden = true;
  }

  function filmError(message) {
    $("Film").hidden = false;
    $("FilmError").textContent = message;
  }

  // The server owns the workflow. If the response is lost, only read
  // progress by the same id. Never replay a paid POST from this poller.
  async function syncFilm(id = "", action = "", body) {
    if (pending) return;
    clearTimeout(timer);
    const token = ++filmToken;
    const creating = action === "create";
    const route = !id || creating ? "" : "/" + encodeURIComponent(id) + (action ? "/" + action : "");
    pending = !!body || (!!id && id !== film?.id);
    controls();
    try {
      const response = await fetch(movieAPI + route, {
        method: body ? "POST" : "GET", cache: "no-store", signal: globalThis.AbortSignal?.timeout?.(30000),
        ...(body ? {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {}),
      });
      const data = await response.json().catch(() => null);
      if (token !== filmToken) return;
      if ((response.status >= 400 && response.status < 500) || (response.status === 507 && data?.detail)) {
        offline = false;
        if (!body && id && response.status === 404) {
          offline = true;
          filmError("Chưa tìm thấy phim này. Đang kiểm tra lại lịch sử…");
          timer = setTimeout(() => syncFilm(), 1500);
        } else {
          filmError(typeof data?.detail === "string" ? data.detail : "Hãy kiểm tra thông tin phim và cài đặt tạo video.");
          if (response.status === 409 || working()) timer = setTimeout(() => syncFilm(), 2000);
        }
        return;
      }
      if (!response.ok || !data?.status) throw new Error();
      offline = false;
      showFilm(data);
      if (working()) timer = setTimeout(() => syncFilm(data.id), 2500);
    } catch {
      if (token !== filmToken) return;
      offline = true;
      filmError("Mất kết nối với NovaCut. Đang kiểm tra tiến độ, không gửi lại yêu cầu tạo phim.");
      timer = setTimeout(() => syncFilm(id), 4000);
    } finally {
      if (token === filmToken) {
        pending = false;
        controls();
        if (action) $("Film").scrollIntoView({block: "nearest"});
      }
    }
  }

  function startFilm(plan, renderer, saved) {
    tell();
    if (isWeb(renderer)) return saved ? openWeb() : writePlan(plan, renderer);
    try {
      const german = !!plan.brief.german_level;
      const {duration, target_seconds: target} = plan.brief;
      const options = renderer === "local" ? {} : renderer === "veo3"
        ? pool.veoOptions({...plan.brief, duration: clipSeconds(renderer, duration, target)})
        : pool.filmOptions(null, !!target);
      if (!options) return;
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
      return syncFilm(id, "create", {
        request_id: id, plan,
        ...(saved ? {plan_id: saved.id, revision: saved.revision} : {}),
        ...options,
        ...(german ? {renderer, voice: germanVoice, subtitles: true} : saved ? draftTracks() :
          {voice: $("Voice").value, subtitles: $("Subtitles").checked}),
      });
    } catch (err) { filmError(err.message); }
  }
  // Keep the paid action separate from the form's implicit Enter submit.
  $("Auto").onclick = () => {
    if ($("Auto").disabled || !$("Form").reportValidity()) return;
    const plan = planRequest();
    if (!plan.brief.idea) return tell("Hãy nhập ý tưởng trước khi tạo phim.", true);
    return startFilm(plan, chosenRenderer());
  };
  $("DraftAuto").onclick = () => {
    if ($("DraftAuto").disabled || !draft || $("DraftFilm").hidden) return;
    const {target_seconds, ...custom} = draft.brief;
    return startFilm({brief: target_seconds ? draft.brief : custom, provider: draft.provider}, $("DraftRenderer").value, draft);
  };
  function continueFilm(action) {
    const local = film.renderer === "local";
    const veo = film.renderer === "veo3";
    if (action === "retry" && !local && !veo && !confirm(`Tạo lại ${fmt(film.failed)} cảnh lỗi hoặc thiếu thời lượng? Có thể dùng thêm hạn mức Muse.`)) return;
    try {
      const rejoin = film.succeeded === film.total;
      const body = rejoin || local ? {} : veo ? pool.resumeVeo(film, action) : pool.filmOptions(film);
      if (!body) return;
      if (rejoin && !$("Rejoin").hidden) {
        if ($("RejoinVoice").value !== (film.voice || "none")) body.voice = $("RejoinVoice").value;
        if ($("RejoinSubtitles").checked !== !!film.subtitles) body.subtitles = $("RejoinSubtitles").checked;
      }
      return syncFilm(film.id, action, body);
    } catch (err) { filmError(err.message); }
  }
  $("FilmPause").onclick = () => syncFilm(film.id, "pause", {});
  $("FilmResume").onclick = () => continueFilm("resume");
  $("FilmRetry").onclick = () => continueFilm("retry");
  $("Films").onchange = () => syncFilm($("Films").value);
  $("FilmPlan").onclick = () => openPlan(film.plan_id, film.renderer);
  function openQueue(renderer, batchId) {
    pool.selectRenderer(renderer);
    if (batchId) pool.selectFilmBatch(batchId);
    document.querySelector('[data-ctab="c-muse"]').click();
    document.getElementById("museTitle").scrollIntoView({block: "center"});
  }
  $("Setup").onclick = () => {
    if (chosenRenderer() === "veo3") pool.configureVeo();
    else if (chosenRenderer() === "muse") openQueue("muse");
  };
  $("FilmVeo").onclick = $("DraftVeo").onclick = () => pool.configureVeo();
  $("FilmMuse").onclick = () => openQueue(film.renderer || "muse", film.batch_id);

  // A paused film can also be resumed from the Muse Pool tab.
  const pane = document.getElementById("c-plan");
  function onReturn() {
    if (!document.hidden && !pane.classList.contains("hidden") && !busy && !offline && !working()) {
      syncFilm(!$("Rejoin").hidden ? film.id : "");
    }
  }
  new MutationObserver(onReturn).observe(pane, {attributes: true, attributeFilter: ["class"]});
  document.addEventListener("visibilitychange", onReturn);

  describe();
  history();
  syncFilm();
})();
