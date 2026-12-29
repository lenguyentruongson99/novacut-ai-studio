// One editable episode feeds either or both language queues.
(() => {
  "use strict";
  const panel = document.getElementById("c-listening");
  if (!panel) return;
  const $ = id => document.getElementById("listen" + id);
  const base = "/api/listening";
  const languages = {de: "Đức", vi: "Việt", en: "Anh", fr: "Pháp", es: "Tây Ban Nha", it: "Ý",
    pt: "Bồ Đào Nha", ja: "Nhật", ko: "Hàn", zh: "Trung"};
  const codes = Object.keys(languages);
  const sample = {idea: "Chuyến tàu cuối", lang: "de", second: "vi", level: "B1", seconds: 630, provider: "local"};
  const kinds = {draft: "Kịch bản", covers: "Ảnh bìa", render: "Podcast"};
  const states = {running: "Đang chạy", done: "Hoàn tất", failed: "Có lỗi", cancelled: "Đã dừng"};
  const sampleLengths = [30, 60, 120, 180, 300, 600, 630];
  const presets = [...sampleLengths, 900, 1200, 1800, 2700, 3600, 5400];
  const chapterNames = {de: "Kapitel 1", vi: "Chương 1", en: "Chapter 1", fr: "Chapitre 1", es: "Capítulo 1",
    it: "Capitolo 1", pt: "Capítulo 1", ja: "第1章", ko: "제1장", zh: "第一章"};
  const checks = {covers: {}, render: {}}, titles = {};
  let draft, pages = [], page = 0, dirty = false, images = [], selectedImage = 0, hasFiles = false;
  let current, timer, busy = false, historyToken = 0, initialized = false;
  const locked = () => busy || !!current;
  const visible = () => !document.hidden && !panel.classList.contains("hidden") &&
    document.getElementById("ws-creator").classList.contains("active");
  const clock = seconds => Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  const mediaURL = url => typeof url === "string" && url.startsWith(base + "/") && !url.includes("..");
  const node = (tag, text) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  function button(text, handler) {
    const el = node("button", text);
    el.type = "button";
    el.onclick = handler;
    return el;
  }
  function message(text = "", error = false) {
    for (const id of ["Status", "OutputStatus"]) {
      $(id).textContent = text;
      $(id).dataset.error = String(error);
    }
  }
  async function api(path, body, file = false) {
    const opts = body === undefined ? {cache: "no-store"} : {
      method: "POST", body: file ? body : JSON.stringify(body),
      headers: {"Content-Type": file ? body.type || "application/octet-stream" : "application/json"},
    };
    const response = await fetch(base + path, opts);
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) throw new Error(typeof data?.detail === "string" ? data.detail :
      "Không đọc được phản hồi từ NovaCut. Bấm Cập nhật để kiểm tra lịch sử trước khi gửi lại.");
    return data;
  }
  function controls() {
    $("Setup").disabled = $("Sample").disabled = $("History").disabled = locked();
    $("UseIdea").disabled = locked() || !filteredIdeas.length;
    $("Workspace").inert = locked();
    $("Refresh").disabled = busy;
    $("Activity").hidden = !current;
    $("Cancel").disabled = busy || !current;
  }
  function config() {
    return {idea: $("Idea").value.trim(), lang: $("Lang").value, second: $("Second").value,
      level: $("Level").value, seconds: Number($("Duration").value === "custom" ? $("Seconds").value : $("Duration").value),
      provider: $("Provider").value === "manual" ? "local" : $("Provider").value};
  }
  function restore(c, manual = false) {
    $("Idea").value = c.idea;
    $("Lang").value = c.lang;
    $("Second").value = c.second;
    $("Level").value = c.level;
    $("Duration").value = presets.includes(c.seconds) ? String(c.seconds) : "custom";
    $("Seconds").value = String(c.seconds);
    $("Provider").value = manual ? "manual" : c.provider;
    describe();
  }
  function localSample(c) {
    return /^(chuyến tàu cuối|der letzte zug)$/iu.test(c.idea) && c.level === "B1" && sampleLengths.includes(c.seconds);
  }

  // Keep the optional catalog out of the startup path and separate from jobs.
  let ideas = [], filteredIdeas = [], ideaIndex = 0, loadingIdeas = false, lastSuggestion = "";
  const fold = s => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d");
  function previewIdea(index) {
    const count = filteredIdeas.length;
    ideaIndex = count ? (index + count) % count : 0;
    const item = filteredIdeas[ideaIndex];
    $("IdeaMeta").textContent = item ? [item.level, item.topic, clock(item.seconds)].join(" · ") : "Không có gợi ý phù hợp";
    $("IdeaText").textContent = item?.idea || "Thử đổi từ khóa, trình độ hoặc chủ đề.";
    $("IdeaIndex").textContent = (count ? ideaIndex + 1 : 0) + " / " + count;
    $("IdeaNext").disabled = $("IdeaPrev").disabled = count < 2;
    $("UseIdea").disabled = !item || locked();
  }
  function filterIdeas() {
    const terms = fold($("IdeaSearch").value.trim()).split(/\s+/);
    const level = $("IdeaLevel").value, topic = $("IdeaTopic").value;
    filteredIdeas = ideas.filter(x => (!level || x.level === level) && (!topic || x.topic === topic) &&
      terms.every(term => x.search.includes(term)));
    previewIdea(0);
  }
  async function loadIdeas() {
    if (!$("Ideas").open || ideas.length || loadingIdeas) return;
    loadingIdeas = true;
    $("IdeasStatus").textContent = "Đang tải gợi ý…";
    $("IdeasRetry").hidden = true;
    try {
      const response = await fetch("/listening_ideas.json");
      if (!response.ok) throw Error();
      const rows = await response.json();
      const usable = rows.filter(x => x && /^(A1|A2|B1|B2|C1)$/.test(x.level) &&
        Number.isInteger(x.seconds) && x.seconds >= 30 && x.seconds <= 5400 &&
        typeof x.topic === "string" && x.topic.trim() && typeof x.idea === "string" &&
        x.idea.trim() && x.idea.length <= 20000);
      if (!usable.length) throw Error();
      for (const [key, id, title] of [["level", "IdeaLevel", "Mọi trình độ"], ["topic", "IdeaTopic", "Mọi chủ đề"]]) {
        const values = [...new Set(usable.map(x => x[key]))].sort((a, b) => a.localeCompare(b, "vi"));
        $(id).replaceChildren(new Option(title, ""), ...values.map(v => new Option(v, v)));
      }
      ideas = usable.map(x => ({...x, search: fold([x.id, x.topic, x.level, x.idea].join(" "))}));
      filterIdeas();
      $("IdeasStatus").textContent = "";
      $("IdeaPicker").hidden = false;
    } catch {
      ideas = [];
      $("IdeasStatus").textContent = "Chưa tải được gợi ý. Bạn vẫn có thể nhập chủ đề bên dưới.";
      $("IdeasRetry").hidden = false;
    } finally { loadingIdeas = false; }
  }
  $("Ideas").ontoggle = $("IdeasRetry").onclick = loadIdeas;
  $("IdeaLevel").onchange = $("IdeaTopic").onchange = $("IdeaSearch").oninput = filterIdeas;
  $("IdeaSearch").onkeydown = event => {
    if (event.key === "Enter") event.preventDefault();
  };
  $("IdeaPrev").onclick = () => previewIdea(ideaIndex - 1);
  $("IdeaNext").onclick = () => previewIdea(ideaIndex + 1);
  $("UseIdea").onclick = () => {
    const item = filteredIdeas[ideaIndex], old = $("Idea").value.trim();
    if (!item || locked()) return;
    if ((dirty || (old && old !== sample.idea && old !== lastSuggestion && old !== item.idea)) &&
        !confirm("Thay chủ đề, trình độ và thời lượng đang nhập? Kịch bản bên dưới vẫn được giữ.")) return;
    $("Idea").value = lastSuggestion = item.idea;
    $("Level").value = item.level;
    $("Duration").value = "custom";
    $("Seconds").value = String(item.seconds);
    if ($("Provider").value === "local") $("Provider").value = "ollama";
    $("Ideas").open = false;
    describe();
    message("Đã điền gợi ý. Chọn cách viết bằng AI hoặc tự nhập lời thoại. Chưa gửi yêu cầu viết.");
    $("Idea").focus?.();
  };

  function matchesDraft() {
    const c = config();
    return draft && Object.keys(c).every(k => c[k] === draft.config[k]) &&
      ($("Provider").value === "manual") === draft.manual;
  }
  function describe() {
    const custom = $("Duration").value === "custom";
    $("SecondsField").hidden = $("Seconds").disabled = !custom;
    if (!custom) $("Seconds").value = $("Duration").value;
    if ($("Lang").value === $("Second").value) $("Second").value = "";
    for (const opt of $("Second").options) opt.disabled = opt.value === $("Lang").value;
    const c = config(), manual = $("Provider").value === "manual";
    const valid = Number.isInteger(c.seconds) && c.seconds >= 30 && c.seconds <= 5400;
    if (draft?.manual && manual && valid && draft.config.idea === c.idea) {
      draft.config.seconds = c.seconds;
      draft.config.level = c.level;
      editInfo();
    }
    const local = c.provider === "local" && !manual;
    const sampleReady = local && localSample(c);
    const summary = c.level + " · " + (valid ? clock(c.seconds) : "30–5.400 giây");
    $("Summary").textContent = summary + " · " + languages[c.lang] + (c.second ? " – " + languages[c.second] : "");
    $("Badge").textContent = summary;
    $("ArtTitle").textContent = matchesDraft() ? draft.episode.title : c.idea || "Podcast mới";
    $("ArtSubtitle").textContent = matchesDraft() ? draft.episode.subtitle :
      sampleReady ? "Mara và Jonas ở sân ga" : "Tiếng " + languages[c.lang];
    $("Manual").hidden = !manual;
    $("Connect").hidden = !["ollama", "cloud"].includes(c.provider);
    $("Draft").textContent = manual ? "Mở để chỉnh sửa" : "Viết kịch bản";
    $("Hint").dataset.error = String(!valid || (local && !sampleReady));
    $("Hint").textContent = !valid ? "Nhập số giây nguyên từ 30 đến 5.400." :
      manual ? "Ghi Nữ hoặc Nam đầu dòng, thêm dấu | trước bản dịch. Nếu bỏ tên vai, NovaCut chia lượt nữ và nam xen kẽ." :
      local && !sampleReady ? "Mẫu Chuyến tàu cuối dùng B1 và dài 30 giây, 1, 2, 3, 5, 10 hoặc 10,5 phút. Chọn Ollama, AI đám mây hoặc tự nhập cho nội dung khác." :
      local ? "Mara và Jonas gặp nhau ở sân ga. Để viết chủ đề khác, đổi Cách viết. Các bản dịch khác có thể cần Google Translate." :
      c.provider === "cloud" ? "Dùng AI đã kết nối. Chủ đề được gửi đến nhà cung cấp và có thể tính phí." :
      "Ollama viết kịch bản trên máy. Hãy khởi động mô hình trước khi viết.";
    describeOutput();
  }
  const selected = kind => codes.filter(code => checks[kind][code].checked);
  function describeOutput() {
    if (!draft) return;
    const cfg = draft.config, mismatch = !matchesDraft();
    $("Restore").hidden = !mismatch;
    $("Edition").dataset.error = String(mismatch);
    $("Edition").textContent = mismatch ? "Cài đặt đã đổi. Viết lại kịch bản hoặc khôi phục cài đặt để xuất tập này." :
      "Mỗi ngôn ngữ tạo một bản riêng. Chọn ngôn ngữ ảnh bìa và video độc lập.";
    const covers = selected("covers"), videos = selected("render");
    $("AllCovers").textContent = covers.length === codes.length ? "Bỏ chọn tất cả" : "Chọn tất cả";
    $("AllVideos").textContent = videos.length === codes.length ? "Bỏ chọn tất cả" : "Chọn tất cả";
    $("Covers").disabled = mismatch || !covers.length;
    $("Render").disabled = mismatch || !videos.length;
    $("Covers").textContent = covers.length ? "Tạo " + covers.length + " ảnh bìa" : "Chọn ngôn ngữ ảnh bìa";
    $("Render").textContent = videos.length ? "Dựng " + videos.length + " video × " + clock(cfg.seconds) : "Chọn ngôn ngữ video";
    $("Offline").hidden = !videos.includes("vi");
    const local = videos.includes("vi") && $("LocalVi").checked;
    $("RenderInfo").textContent = "Mỗi bản gồm MP4, SRT và ảnh bìa. " +
      (local ? "Cài sẵn cả hai giọng Việt trong Công cụ GitHub. " : "") +
      (videos.some(code => code !== "vi" || !local) ? "Giọng Edge cần Internet. " : "") +
      "NovaCut dùng Google Translate khi cần dịch.";
    for (const code of codes) titles[code].label.hidden = !(covers.includes(code) || videos.includes(code));
  }
  function setupLanguages() {
    for (const id of ["Lang", "Second"]) {
      const options = codes.map(code => new Option("Tiếng " + languages[code], code));
      if (id === "Second") options.unshift(new Option("Không thêm", ""));
      $(id).replaceChildren(...options);
    }
    for (const [kind, prefix] of [["covers", "Cover"], ["render", "Video"]]) {
      for (const code of codes) {
        const box = node("input"), label = node("label");
        box.type = "checkbox";
        box.value = code;
        box.onchange = describeOutput;
        checks[kind][code] = box;
        label.append(box, node("span", languages[code]));
        $(prefix + "Languages").append(label);
      }
      $("All" + prefix + "s").onclick = () => {
        const all = selected(kind).length === codes.length;
        codes.forEach(code => { checks[kind][code].checked = !all; });
        describeOutput();
      };
    }
    for (const code of codes) {
      const label = node("label", "Tiếng " + languages[code]), input = node("input");
      input.type = "text";
      input.maxLength = 120;
      input.lang = code;
      input.oninput = markDirty;
      titles[code] = {label, input};
      label.append(input);
      $("Titles").append(label);
    }
  }

  function markDirty() {
    dirty = true;
    if (hasFiles) $("ResultInfo").textContent = "Bản xuất trước khi chỉnh sửa";
  }
  const leaveDraft = () => !dirty || confirm("Thay kịch bản đang chỉnh sửa? Hãy lưu tệp .json nếu muốn dùng lại.");
  function cleanEpisode(source, c) {
    const title = String(source?.title ?? c.idea).trim();
    const subtitle = String(source?.subtitle ?? "").trim();
    const lines = Array.isArray(source) ? source : source?.lines;
    if (!title || title.length > 120 || subtitle.length > 240) throw Error("Tiêu đề cần từ 1 đến 120 ký tự, dòng giới thiệu tối đa 240 ký tự.");
    if (!Array.isArray(lines) || !lines.length || lines.length > 1500) throw Error("Kịch bản cần từ 1 đến 1.500 lượt thoại.");
    const speakers = {};
    for (const key of ["female", "male"]) {
      const name = source?.speakers?.[key];
      if (typeof name === "string" && name.trim()) speakers[key] = name.trim().slice(0, 120);
    }
    return {title, subtitle, speakers, lines: lines.map((line, i) => {
      const speaker = line?.speaker ?? (i % 2 ? "male" : "female");
      const text = typeof line?.text === "string" ? line.text.trim() : "";
      const translation = typeof line?.translation === "string" ? line.translation.trim() : "";
      const chapter = String(line?.chapter ?? "").trim() || chapterNames[c.lang];
      if (!["male", "female"].includes(speaker) || !text || text.length > 350 || translation.length > 350 || chapter.length > 120) {
        throw Error("Kiểm tra câu " + (i + 1) + ". Cần vai male hoặc female và lời thoại từ 1 đến 350 ký tự. Bản dịch tối đa 350, tên chương tối đa 120 ký tự.");
      }
      return {speaker, text, translation, chapter};
    })};
  }
  function fromTranscript(c) {
    const lines = $("Transcript").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean).map((line, i) => {
      const role = line.match(/^(nữ|nam|female|male|mara|jonas)\s*[:：]\s*/iu);
      const speaker = role ? /^(nữ|female|mara)$/iu.test(role[1]) ? "female" : "male" : i % 2 ? "male" : "female";
      const [text, ...translation] = line.slice(role?.[0].length || 0).split("|");
      return {speaker, text, translation: translation.join("|")};
    });
    return {title: c.idea.slice(0, 120), lines};
  }
  function pagesFor(lines) {
    const result = [];
    for (let i = 0; i < lines.length; i++) {
      const last = result.at(-1);
      if (!last || last.chapter !== lines[i].chapter || last.end - last.start >= 5) {
        result.push({chapter: lines[i].chapter, start: i, end: i + 1});
      } else last.end++;
    }
    return result;
  }
  function showPage(index) {
    page = index;
    $("Page").value = String(page);
    $("Prev").disabled = page === 0;
    $("Next").disabled = page === pages.length - 1;
    const {start, end} = pages[page], c = draft.config;
    const cards = [];
    for (let i = start; i < end; i++) {
      const line = draft.episode.lines[i], row = node("div"), head = node("div");
      row.className = "ls-line";
      head.className = "ls-row";
      const speaker = node("select");
      speaker.setAttribute("aria-label", "Vai câu " + (i + 1));
      speaker.replaceChildren(new Option(draft.names.female ? "Nữ · " + draft.names.female : "Nữ", "female"),
        new Option(draft.names.male ? "Nam · " + draft.names.male : "Nam", "male"));
      speaker.value = line.speaker;
      speaker.onchange = () => { line.speaker = speaker.value; markDirty(); };
      head.append(node("strong", "Câu " + (i + 1)), speaker);
      row.append(head);
      for (const [key, lang] of [["text", c.lang], ["translation", c.second]]) {
        if (!lang) continue;
        const label = node("label", "Tiếng " + languages[lang]), field = node("textarea");
        field.lang = lang;
        field.value = line[key];
        field.rows = 2;
        field.maxLength = 350;
        if (key === "translation") field.placeholder = "Để trống để dịch qua Google Translate";
        field.oninput = () => { line[key] = field.value; markDirty(); };
        label.append(field);
        row.append(label);
      }
      cards.push(row);
    }
    $("Rows").replaceChildren(...cards);
  }
  function editInfo() {
    const {episode, config: c} = draft;
    $("EditInfo").textContent = episode.lines.length + " lượt thoại · " + c.level + " · " + clock(c.seconds) +
      ". Chỉnh sửa được dùng khi xuất. Lưu .json để tiếp tục sau.";
  }
  function edit(source, settings, manual = false) {
    const c = Object.fromEntries(Object.keys(sample).map(k => [k, settings[k]]));
    const episode = cleanEpisode(source, c);
    const names = episode.speakers;
    draft = {episode, config: c, manual, names};
    if (manual) $("Transcript").value = episode.lines.map(line =>
      (line.speaker === "female" ? "Nữ: " : "Nam: ") + line.text + (line.translation ? " | " + line.translation : "")).join("\n");
    dirty = false;
    $("Workspace").hidden = false;
    $("Title").value = episode.title;
    $("Subtitle").value = episode.subtitle;
    pages = pagesFor(episode.lines);
    $("Page").replaceChildren(...pages.map(({chapter, start, end}, i) =>
      new Option((chapter ? chapter + " · " : "") + "Câu " + (start + 1) + "–" + end, String(i))));
    editInfo();
    for (const code of codes) {
      checks.covers[code].checked = checks.render[code].checked = code === c.lang;
      titles[code].input.value = "";
    }
    showPage(0);
    restore(c, manual);
    $("Workspace").scrollIntoView({block: "start"});
  }
  $("Page").onchange = () => showPage(Number($("Page").value));
  $("Prev").onclick = () => showPage(page - 1);
  $("Next").onclick = () => showPage(page + 1);
  $("Restore").onclick = () => restore(draft.config, draft.manual);
  for (const field of ["Title", "Subtitle"]) $(field).oninput = () => {
    draft.episode[field.toLowerCase()] = $(field).value;
    markDirty();
    describe();
  };
  function download(type) {
    const {episode, config: c} = draft;
    const text = type === "json" ? JSON.stringify({config: c, episode, titles: customTitles(codes)}, null, 2) :
      [episode.title, episode.subtitle, ...episode.lines.map((line, i) => [
        line.chapter && line.chapter !== episode.lines[i-1]?.chapter ? line.chapter : "",
        (line.speaker === "female" ? "Nữ" : "Nam") + " · " + line.text, line.translation,
      ].filter(Boolean).join("\n"))].filter(Boolean).join("\n\n");
    const a = node("a");
    a.href = URL.createObjectURL(new Blob([text], {type: type === "json" ? "application/json" : "text/plain;charset=utf-8"}));
    a.download = (episode.title.replace(/[\\/:*?"<>|]/g, "-") || "podcast") + "." + type;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  $("Json").onclick = () => download("json");
  $("Text").onclick = () => download("txt");
  $("Import").onclick = () => $("ImportFile").click();
  $("ImportFile").onchange = async () => {
    const file = $("ImportFile").files?.[0];
    $("ImportFile").value = "";
    if (!file || locked() || !leaveDraft()) return;
    await run(async () => {
      if (file.size > 8 * 1024 ** 2) throw Error("Tệp JSON vượt quá 8 MB.");
      let data;
      try { data = JSON.parse(await file.text()); }
      catch { throw Error("Không đọc được JSON. Chọn tệp kịch bản có danh sách lines."); }
      const cfg = data?.config || data || {}, c = config();
      if (cfg.idea && typeof cfg.idea === "string") c.idea = cfg.idea.slice(0, 20000);
      if (codes.includes(cfg.lang)) c.lang = cfg.lang;
      if (codes.includes(cfg.second) || cfg.second === "") c.second = cfg.second;
      if (c.second === c.lang) c.second = "";
      if (Number.isInteger(cfg.seconds) && cfg.seconds >= 30 && cfg.seconds <= 5400) c.seconds = cfg.seconds;
      if (/^(A1|A2|B1|B2|C1)$/.test(cfg.level)) c.level = cfg.level;
      c.provider = "local";
      if (!cfg.idea && typeof data?.title === "string") c.idea = data.title.trim();
      c.idea ||= "Podcast";
      edit(data?.episode || data, c, true);
      restoreTitles(data?.titles);
      files([]);
      message("Đã nhập kịch bản. Kiểm tra giọng và phụ đề trước khi xuất.");
    });
  };

  function backgrounds() {
    selectedImage = Math.min(Math.max(0, images.length - 1), selectedImage);
    $("Art").src = images[selectedImage]?.url || base + "/art/station";
    $("ImageCount").textContent = images.length ? images.length + "/8 ảnh nền" : "Nền mặc định";
    $("Images").hidden = $("Reset").hidden = !images.length;
    $("Pick").disabled = images.length >= 8;
    $("Images").replaceChildren(...images.map((image, i) => {
      const item = node("div"), icon = node("img");
      icon.alt = "Xem nền " + (i + 1);
      icon.src = image.url;
      const preview = button("", () => {
        images.unshift(images.splice(i, 1)[0]);
        selectedImage = 0;
        backgrounds();
      });
      preview.title = "Đặt làm ảnh bìa";
      preview.setAttribute("aria-pressed", String(i === selectedImage));
      preview.append(icon);
      const remove = button("×", () => { images.splice(i, 1); backgrounds(); });
      remove.setAttribute("aria-label", "Bỏ ảnh nền " + (i + 1));
      item.append(preview, remove);
      return item;
    }));
  }
  $("Pick").onclick = () => $("File").click();
  $("Reset").onclick = () => { images = []; selectedImage = 0; backgrounds(); };
  $("File").onchange = async () => {
    const list = Array.from($("File").files || []);
    $("File").value = "";
    if (!list.length || locked()) return;
    if (list.length + images.length > 8) return message("Mỗi tập dùng tối đa 8 ảnh nền.", true);
    if (list.some(f => !/\.(png|jpe?g|webp)$/i.test(f.name) || !f.size || f.size > 12 * 1024 ** 2)) {
      return message("Hãy chọn tệp JPG, PNG hoặc WebP tối đa 12 MB mỗi ảnh.", true);
    }
    await run(async () => {
      for (const [i, file] of list.entries()) {
        message("Đang nhập ảnh " + (i + 1) + "/" + list.length + "…");
        const image = await api("/images", file, true);
        if (!image.id || !mediaURL(image.url)) throw Error("Chưa nhận được ảnh hợp lệ từ NovaCut.");
        images.push(image);
        selectedImage = images.length - 1;
        backgrounds();
      }
      message("Đã thêm ảnh nền. Bấm ảnh nhỏ để chọn làm bìa.");
    });
  };
  function preview(file) {
    $("Video").pause();
    $("Video").removeAttribute("src");
    $("Video").load();
    $("Video").hidden = $("Image").hidden = true;
    if (!file) return;
    const media = file.type === "mp4" ? $("Video") : $("Image");
    media.src = file.url;
    media.hidden = false;
  }
  function files(entries = []) {
    const items = entries.filter(x => mediaURL(x.url)).map(x => {
      const name = x.label || x.url.split("/").at(-1);
      const type = (name + " " + x.url).match(/\.(jpg|jpeg|png|webp|mp4|srt|json)(?=\s|\?|$)/i)?.[1].toLowerCase();
      return {name, type, url: x.url, view: ["mp4", "jpg", "jpeg", "png", "webp"].includes(type)};
    });
    hasFiles = !!items.length;
    $("Results").hidden = !hasFiles;
    $("ResultInfo").textContent = items.length + " tệp";
    $("Files").replaceChildren(...items.map(item => {
      const row = node("div"), link = node("a", "Tải " + (item.type || "tệp").toUpperCase());
      row.className = "ls-row";
      row.append(node("strong", item.name));
      if (item.view) {
        const show = button("Xem", () => preview(item));
        show.setAttribute("aria-label", "Xem " + item.name);
        row.append(show);
      }
      link.href = item.url + (item.url.includes("?") ? "&" : "?") + "download=true";
      link.download = "";
      row.append(link);
      return row;
    }));
    preview(items.find(x => x.type === "mp4") || items.find(x => x.view));
    if (hasFiles) $("Results").scrollIntoView({block: "start"});
  }

  // Only GET requests are polled. A lost acknowledgement must not replay AI use.
  async function run(fn) {
    if (busy) return;
    busy = true;
    controls();
    try { await fn(); }
    catch (err) { message(err.message || "Chưa thể hoàn tất. Bấm Cập nhật để kiểm tra lại.", true); }
    finally { busy = false; controls(); }
  }
  async function history(recover = false) {
    const token = ++historyToken;
    try {
      const jobs = await api("/jobs");
      if (token !== historyToken || !Array.isArray(jobs)) return;
      $("History").replaceChildren(new Option("Lịch sử podcast (" + jobs.length + ")", ""),
        ...jobs.map(j => new Option([kinds[j.kind], j.config?.idea?.slice(0, 46), states[j.status]].filter(Boolean).join(" · "), j.id)));
      $("History").value = "";
      const job = jobs.find(j => j.status === "running");
      if (recover && job && !current && !busy && !draft) await openJob(job.id);
    } catch (err) {
      if (token === historyToken && !current) message("Chưa mở được lịch sử. Bấm Cập nhật để thử lại.", true);
    }
  }
  function schedule() {
    clearTimeout(timer);
    if (current && visible()) timer = setTimeout(checkJob, 1800);
  }
  function receive(job) {
    if (!current || current.id !== job.id) return;
    current.kind = job.kind || current.kind;
    const status = job.status;
    const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
    $("Stage").textContent = (kinds[job.kind || current.kind] || "Podcast") + " · " + Math.round(progress) + "%";
    $("Progress").value = progress;
    message(job.message || states[status] || "Đang xử lý…", status === "failed");
    if (status === "running") {
      schedule();
      return;
    }
    clearTimeout(timer);
    const load = current.restore;
    current = null;
    if (job.episode && (load || job.kind === "draft")) {
      const c = job.config;
      edit(job.episode, c, c.provider === "local" && !localSample(c));
      if (load) {
        images = (c.images || []).map(id => ({id, url: base + "/images/" + encodeURIComponent(id)}));
        selectedImage = 0;
        backgrounds();
        if (checks[job.kind] && c.languages) {
          for (const code of codes) checks[job.kind][code].checked = c.languages.includes(code);
        }
        $("LocalVi").checked = Boolean(c.local_vi);
        restoreTitles(c.titles);
        describeOutput();
      }
    } else if (status === "done" && job.kind === "draft") {
      throw Error("Chưa đọc được kịch bản. Mở lại từ Lịch sử podcast.");
    }
    if (status === "done" || load || job.files?.length) files(job.kind === "draft" ? [] : job.files);
    history();
  }
  async function checkJob() {
    if (!current || busy) return;
    const id = current.id;
    await run(async () => {
      try { receive(await api("/jobs/" + encodeURIComponent(id))); }
      catch (err) {
        if (current?.restore && !current.kind) current = null;
        message("Bấm Cập nhật để kiểm tra lại. " + err.message, true);
      }
    });
  }
  async function openJob(id) {
    if (!id || locked() || !leaveDraft()) return;
    current = {id, restore: true};
    message("Đang mở công việc…");
    await checkJob();
  }
  function launch(kind, data) {
    if (locked()) return;
    return run(async () => {
      clearTimeout(timer);
      message("Đang gửi yêu cầu…");
      const job = await api("/" + kind, data);
      if (!job.id) throw Error("Thiếu mã công việc. Kiểm tra Lịch sử podcast trước khi gửi lại.");
      current = {id: job.id, kind};
      if (job.status === "running") receive(job);
      else receive(await api("/jobs/" + encodeURIComponent(job.id)));
      if (current) $("Activity").scrollIntoView({block: "nearest"});
    });
  }
  $("Cancel").onclick = () => {
    if (!current || busy || !confirm("Dừng công việc podcast này?")) return;
    return run(async () => {
      const data = await api("/jobs/" + encodeURIComponent(current.id) + "/cancel", {});
      if (data.id && data.status) receive(data);
      else schedule();
    });
  };
  $("Refresh").onclick = () => current ? checkJob() : history(true);
  $("History").onchange = () => {
    const id = $("History").value;
    $("History").value = "";
    return openJob(id);
  };
  $("Connect").onclick = () => document.getElementById("openAiHubBtn").click();
  $("Sample").onclick = () => {
    if (locked() || !leaveDraft()) return;
    draft = null;
    dirty = false;
    $("Workspace").hidden = true;
    $("Transcript").value = "";
    restore(sample);
    files([]);
    message("Đã chọn Chuyến tàu cuối. Bấm Viết kịch bản để bắt đầu.");
  };
  $("Form").oninput = $("Form").onchange = describe;
  $("Form").onsubmit = event => {
    event.preventDefault();
    if (locked() || !$("Form").reportValidity()) return;
    const c = config(), manual = $("Provider").value === "manual";
    if (!c.idea) return message("Nhập chủ đề tập trước khi viết.", true);
    if (!Number.isInteger(c.seconds) || c.seconds < 30 || c.seconds > 5400) return message("Nhập số giây nguyên từ 30 đến 5.400.", true);
    if (!leaveDraft()) return;
    if (manual) {
      try {
        edit(fromTranscript(c), c, true);
        files([]);
        message("Đã chia lượt thoại. Kiểm tra từng câu trước khi xuất.");
      } catch (err) { message(err.message, true); }
      return;
    }
    if (c.provider === "local" && !localSample(c)) return message($("Hint").textContent, true);
    if (c.provider === "cloud" && !confirm("Gửi ý tưởng đến AI đám mây để viết tập " + clock(c.seconds) + "? Nhà cung cấp có thể tính phí.")) return;
    return launch("draft", c);
  };
  function customTitles(candidates) {
    const overrides = {};
    for (const code of candidates) {
      const title = titles[code].input.value.trim();
      if (title) overrides[code] = title;
    }
    return overrides;
  }
  function restoreTitles(overrides) {
    for (const code of codes) {
      const title = overrides?.[code];
      titles[code].input.value = typeof title === "string" ? title.slice(0, 120) : "";
    }
  }
  function output(kind) {
    if (!draft || locked() || !matchesDraft()) return;
    const selectedLanguages = selected(kind);
    if (!selectedLanguages.length) return;
    const c = draft.config;
    let episode;
    try { episode = cleanEpisode(draft.episode, c); }
    catch (err) { return message(err.message, true); }
    if (kind === "render" && c.seconds > episode.lines.length * 32) {
      return message("Tập " + clock(c.seconds) + " cần ít nhất " + Math.ceil(c.seconds / 32) +
        " câu. Thêm lời thoại hoặc rút ngắn thời lượng.", true);
    }
    const summary = selectedLanguages.map(code => languages[code]).join(", ");
    const local_vi = kind === "render" && selectedLanguages.includes("vi") && $("LocalVi").checked;
    const voiceNote = local_vi ? " Bản Việt dùng hai giọng trên máy." +
      (selectedLanguages.length > 1 ? " Các bản còn lại gửi lời thoại đến Microsoft Edge." : "") :
      " Microsoft Edge sẽ nhận lời thoại để tạo giọng.";
    const question = kind === "render" ?
      "Dựng " + selectedLanguages.length + " video, mỗi bản " + clock(c.seconds) + " (" + summary + ")?" + voiceNote :
      "Tạo ảnh bìa theo các ngôn ngữ đã chọn (" + summary + ")?";
    if (!confirm(question + " NovaCut dùng Google Translate nếu cần bản dịch.")) return;
    return launch(kind, {...c, episode, local_vi, languages: selectedLanguages, titles: customTitles(selectedLanguages), images: images.map(x => x.id)});
  }
  $("LocalVi").onchange = describeOutput;
  $("Covers").onclick = () => output("covers");
  $("Render").onclick = () => output("render");

  function visibility() {
    clearTimeout(timer);
    if (!visible()) return;
    if (current) schedule();
    else if (!initialized) { initialized = true; history(true); }
  }
  setupLanguages();
  restore(sample);
  controls();
  const observer = new MutationObserver(visibility);
  for (const el of [panel, document.getElementById("ws-creator")]) {
    observer.observe(el, {attributes: true, attributeFilter: ["class"]});
  }
  document.addEventListener("visibilitychange", visibility);
  visibility();
})();
