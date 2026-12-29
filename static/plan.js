(() => {
  "use strict";
  const $ = suffix => document.getElementById("plan" + suffix);
  const api = "/api/creator/plans";
  const movieAPI = "/api/creator/muse/auto";
  const pool = document.getElementById("c-muse");
  const movieLabels = {
    checking: "Kiểm tra Muse", planning: "Viết prompt", rendering: "Tạo video",
    assembling: "Ghép phim", pausing: "Đang dừng", paused: "Đã tạm dừng",
    failed: "Cần kiểm tra", completed: "Hoàn tất",
  };
  let film, pending = false, offline = false, timer, filmToken = 0;
  const working = () => ["checking", "planning", "rendering", "assembling", "pausing"].includes(film?.status);
  const providers = { local: "Viết trên máy", ollama: "Ollama · Trên máy", gemini: "Gemini", openai: "OpenAI", deepseek: "DeepSeek", groq: "Groq" };
  const intro = $("Intro").textContent;
  const defaultVoice = "vi-VN-HoaiMyNeural";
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
  function voiceInfo(voice) {
    if (voice === "none") return "Phim giữ âm thanh gốc của các cảnh Muse.";
    if (voice.startsWith("vi-VN-")) return "Khi tạo phim, NovaCut gửi lời dẫn đến Microsoft Edge để đọc bằng tiếng Việt.";
    if (!localVoices.includes(voice)) return "Giọng này chưa sẵn sàng. Hãy kiểm tra cài đặt hoặc chọn giọng khác.";
    return voice === "vieneu" ? "VieNeu đọc lời dẫn trên máy. Lần đầu sử dụng có thể cần tải mô hình." : "Lời dẫn được đọc trên máy.";
  }
  setVoices($("Voice"), defaultVoice);
  const fields = ["Action", "Camera", "Narration", "End"];
  const pageSize = 10;
  let draft, parent, busy = false, dirty = false, pause = false, selected = 0, historyToken = 0, chunk = 8;
  const fmt = n => n.toLocaleString("vi-VN");
  const pad = n => String(n).padStart(2, "0");
  function clock(seconds, full = false) {
    const h = Math.floor(seconds / 3600);
    return (h || full ? pad(h) + ":" : "") + pad(Math.floor(seconds / 60) % 60) + ":" + pad(seconds % 60);
  }
  const timeLabel = seconds => seconds < 60 ? seconds + " giây" :
    [Math.floor(seconds / 60) + " phút", seconds % 60 ? seconds % 60 + " giây" : ""].filter(Boolean).join(" ");
  const promptText = plan => plan.shots.map(s => s.prompt.replace(/[\r\n]+/g, " ").trim()).join("\n");
  function subtitles(plan) {
    const duration = plan.brief.duration;
    let n = 0;
    return plan.shots.filter(s => s.narration.trim()).map(s => {
      const start = (s.index - 1) * duration;
      return `${++n}\n${clock(start, true)},000 --> ${clock(start + duration, true)},000\n${s.narration}\n`;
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

  function describe() {
    const count = Number($("Count").value), duration = Number($("Duration").value);
    const valid = count > 0 && count <= 1000 && duration > 0 && duration <= 60
      && Number.isInteger(count) && Number.isInteger(duration);
    const provider = $("Provider").value;
    const voice = $("Voice").value;
    $("Format").textContent = `${voices[voice]} · ${$("Subtitles").checked ? "Có phụ đề" : "Không phụ đề"}`;
    $("VoiceInfo").textContent = voiceInfo(voice);
    $("Length").textContent = valid ? `${fmt(count)} cảnh · khoảng ${timeLabel(count * duration)}` : "1–1.000 cảnh, 1–60 giây mỗi cảnh";
    $("Generate").textContent = valid ? `Chỉ tạo ${fmt(count)} prompt` : "Chỉ tạo prompt";
    $("Cost").textContent = valid ? `Tạo phim sẽ dùng hạn mức Muse cho ${fmt(count)} video × ${duration} giây.` : "";
    $("Mode").textContent = provider === "ollama" ? "Ollama viết kịch bản trên máy." : provider === "local" ?
      (count > 20 ? "Với phim dài, hãy viết các mốc truyện trên từng dòng hoặc dùng AI để tránh lặp cảnh." :
        "Chia cảnh theo mẫu trên máy. Chọn AI để phát triển thêm cốt truyện.") :
      `Gửi ý tưởng và chi tiết cảnh đến ${providers[provider]}. ${valid ? "Dự kiến " + fmt(Math.ceil(count / chunk)) + " lượt gọi AI. " : ""}Có thể tính phí.`;
    $("Connect").hidden = provider !== "local" || $("Provider").options.length > 1;
  }

  let defaultProvider = "local";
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
      const selected = preferred || $("Provider").value;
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
    $("Auto").disabled = !film || running || busy || offline;
    $("Auto").textContent = working() ? movieLabels[film.status] + "…" : pending ? "Đang xử lý…" : "Tạo phim tự động";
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
    for (const name of ["Copy", "CopyAll", "Txt", "Srt", "Continue", "Revise", "Story", "Delete", "Muse"]) {
      $(name).disabled = locked || dirty || (incomplete && ["Continue", "Story", "Muse"].includes(name));
    }
    $("Muse").textContent = draft ? `Chuyển ${fmt(draft.shots.length)} cảnh sang Muse →` : "Chuyển sang Muse →";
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
    $("Identity").hidden = $("Ratio").disabled = !!parent;
    $("Example").hidden = !!parent;
    $("Locks").open = mode === "revise";
    $("Idea").value = mode === "revise" ? source.brief.idea : "";
    for (const name of ["Audience", "Purpose", "Character", "Style", "Setting", "Count", "Duration", "Ratio"]) {
      const key = name.toLowerCase();
      $(name).value = mode === "new" ? ({ count: 6, duration: 8, ratio: "9:16" }[key] ?? "") : source.brief[key] ?? "";
    }
    if (source && mode !== "new" && Array.from($("Provider").options).some(o => o.value === source.provider)) {
      $("Provider").value = source.provider;
    }
    if (mode === "new") $("Provider").value = Array.from($("Provider").options).some(o => o.value === defaultProvider) ? defaultProvider : "local";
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
      when.textContent = clock(index * d) + " – " + clock((index + 1) * d);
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
    fields.forEach(name => { $(name).value = shot[name.toLowerCase()]; });
    renderList();
    controls();
  }

  function show(plan) {
    draft = plan;
    parent = null;
    $("Form").hidden = true;
    $("Result").hidden = $("New").hidden = false;
    const b = draft.brief;
    $("Heading").textContent = draft.title;
    $("Intro").textContent = `${fmt(b.count)} cảnh × ${b.duration} giây · ${timeLabel(b.count * b.duration)} dự kiến · ${b.ratio} · ${providers[draft.provider]}`;
    $("Story").hidden = !["9:16","16:9"].includes(b.ratio) || b.count > 20 || b.count < 2;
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
    } finally {
      history();
    }
  }

  $("Form").oninput = describe;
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
      if (!$("Rejoin").hidden) {
        setVoices($("RejoinVoice"), $("RejoinVoice").value);
        describeRejoin();
      }
      describe();
      if (requested) {
        $("Locks").open = true;
        if (!$("Form").hidden) $("Voice").focus();
        tell("Đã chọn " + voices[requested] + " cho lần tạo phim mới.");
      }
    } catch {
      if (requested) tell("Chưa dùng được giọng này. Hãy kiểm tra lại trong Công cụ GitHub.", true);
    }
  });
  function planRequest() {
    const brief = {
      idea: $("Idea").value.trim(), count: Number($("Count").value), duration: Number($("Duration").value),
      ratio: $("Ratio").value, style: $("Style").value.trim(), character: $("Character").value.trim(),
      setting: $("Setting").value.trim(),
      audience: $("Audience").value.trim(), purpose: $("Purpose").value.trim(),
    };
    return {brief, provider: $("Provider").value, ...(parent ? {continue_from: parent.id, source_revision: parent.revision} : {})};
  }
  $("Form").onsubmit = event => {
    event.preventDefault();
    if ($("Fields").disabled) return;
    const body = planRequest();
    const {brief, provider} = body;
    if (!brief.idea) return tell("Hãy nhập ý tưởng trước khi tạo prompt.", true);
    if (!["local", "ollama"].includes(provider) && brief.count > chunk &&
        !confirm(`Dùng ${providers[provider]} để viết ${brief.count} cảnh với khoảng ${Math.ceil(brief.count / chunk)} lượt gọi AI? Có thể phát sinh chi phí.`)) return;
    run(async () => {
      tell(provider === "local" ? "Đang chia cảnh trên máy…" : "Đang viết nhóm cảnh đầu tiên…");
      const plan = await request("", "POST", body);
      show(plan);
      await generateRest();
    });
  };
  $("Pause").onclick = () => { pause = true; $("Pause").disabled = true; tell("Đang hoàn tất nhóm hiện tại…"); };
  $("Resume").onclick = () => run(generateRest);
  function openPlan(id) {
    $("History").value = "";
    if (!id || !canLeave()) return;
    if (!draft && $("Idea").value.trim() && !confirm("Mở kịch bản đã lưu và bỏ nội dung đang nhập?")) return;
    run(async () => show(await request("/" + encodeURIComponent(id))));
  }
  $("History").onchange = () => openPlan($("History").value);
  $("Prev").onclick = () => choose((Math.floor(selected / pageSize) - 1) * pageSize);
  $("Next").onclick = () => choose((Math.floor(selected / pageSize) + 1) * pageSize);
  for (const name of fields) $(name).oninput = () => {
    dirty = fields.some(key => $(key).value !== draft.shots[selected][key.toLowerCase()]);
    controls();
  };
  $("Undo").onclick = () => choose(selected, true);
  $("Save").onclick = () => {
    if (["Action", "Camera", "End"].some(key => !$(key).value.trim())) return tell("Hành động, góc máy và khung cuối cần có nội dung.", true);
    run(async () => {
      const body = { revision: draft.revision, index: selected + 1 };
      fields.forEach(name => { body[name.toLowerCase()] = $(name).value.trim(); });
      const data = await request("/" + draft.id, "PATCH", body);
      draft.revision = data.revision;
      draft.shots.splice(body.index - 1, data.shots.length, ...data.shots);
      updateNotes(data);
      choose(body.index - 1, true);
      tell(data.shots.length === 2 ? "Đã lưu và cập nhật khung mở đầu cảnh kế tiếp." : "Đã lưu cảnh.");
    });
  };
  $("Delete").onclick = () => {
    if (!confirm(`Xóa kịch bản “${draft.title}” đã lưu trên máy? Các video và lô Muse vẫn được giữ.`)) return;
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
  $("Srt").onclick = () => download(subtitles(draft), "srt");
  $("Muse").onclick = () => {
    const target = document.getElementById("musePrompts");
    const prompts = promptText(draft);
    if (target.value.trim() && target.value.trim() !== prompts && !confirm("Thay danh sách prompt đang nhập ở Muse Pool? Các lô đã tạo vẫn được giữ.")) return;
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
    $("RejoinInfo").textContent = voiceInfo($("RejoinVoice").value);
  }
  $("RejoinVoice").onchange = describeRejoin;

  function showFilm(data) {
    const refreshPlans = data.plan_id && (data.plan_id !== film?.plan_id || data.status !== film?.status);
    if (Array.isArray(data.local_voices) && data.local_voices.join() !== localVoices.join()) {
      localVoices = data.local_voices;
      setVoices($("Voice"), $("Voice").value);
      describe();
    }
    const rejoin = data.can_resume && data.total && data.succeeded === data.total && data.can_change_tracks !== false;
    const reset = $("Rejoin").hidden || film?.id !== data.id;
    $("Rejoin").hidden = !rejoin;
    if (rejoin) {
      // A previous export may have used a voice that is no longer installed.
      // Never switch its narration to an online service implicitly.
      setVoices($("RejoinVoice"), reset ? data.voice || "none" : $("RejoinVoice").value);
      if (reset) $("RejoinSubtitles").checked = !!data.subtitles;
      describeRejoin();
    }
    film = data;
    $("Film").hidden = data.status === "idle";
    $("FilmError").textContent = "";
    if ($("Film").hidden) return;
    if (refreshPlans) history();
    // A paused storyboard may be open when its remaining prompts are
    // generated on the server. Do not leave a stale "Viết tiếp" action.
    if (!working() && !dirty && draft && draft.id === data.plan_id && draft.shots.length < data.planned) {
      run(async () => show(await request("/" + encodeURIComponent(data.plan_id))));
    }
    $("Film").dataset.status = data.status;
    $("FilmTitle").textContent = [movieLabels[data.status], data.title].filter(Boolean).join(" · ");
    const recent = data.recent || [];
    $("Films").hidden = recent.length < 2;
    if (!$("Films").hidden) {
      $("Films").replaceChildren(...recent.map(f => new Option(`${movieLabels[f.status]} · ${f.title}`, f.id)));
      $("Films").value = data.id;
    }
    $("Stages").hidden = false;
    for (const [key, name, count] of [["Written", "Prompt", data.planned], ["Rendered", "Video", data.succeeded]]) {
      $(key).textContent = `${name} · ${fmt(count)}/${fmt(data.total)}`;
      $(key + "Bar").max = data.total;
      $(key + "Bar").value = count;
    }
    const percent = data.status === "completed" ? 100 : data.assembly?.progress || 0;
    $("Joined").textContent = `Ghép phim · ${percent}%`;
    $("JoinedBar").value = percent;
    $("FilmMessage").textContent = (data.status === "assembling" && data.assembly?.message) || data.message || "";
    if (data.status === "failed" && !data.batch_id && !data.planned && /giọng|VieNeu|Linh/i.test(data.message)) {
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
          filmError(typeof data?.detail === "string" ? data.detail : "Hãy kiểm tra thông tin phim và cấu hình Muse.");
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

  // Keep the paid action separate from the form's implicit Enter submit.
  $("Auto").onclick = () => {
    if ($("Auto").disabled || !$("Form").reportValidity()) return;
    const plan = planRequest();
    if (!plan.brief.idea) return tell("Hãy nhập ý tưởng trước khi tạo phim.", true);
    tell();
    try {
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
      return syncFilm(id, "create", {
        request_id: id, plan, ...pool.filmOptions(), voice: $("Voice").value, subtitles: $("Subtitles").checked,
      });
    } catch (err) { filmError(err.message); }
  };
  function continueFilm(action) {
    if (action === "retry" && !confirm(`Tạo lại ${fmt(film.failed)} cảnh lỗi hoặc thiếu thời lượng? Có thể dùng thêm hạn mức Muse.`)) return;
    try {
      const rejoin = film.succeeded === film.total;
      const body = rejoin ? {} : pool.filmOptions(film);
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
  $("FilmPlan").onclick = () => openPlan(film.plan_id);
  $("Setup").onclick = $("FilmMuse").onclick = () => {
    pool.selectFilmBatch(film?.batch_id);
    document.querySelector('[data-ctab="c-muse"]').click();
    document.getElementById("museTitle").scrollIntoView({block: "center"});
  };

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
