// Site logins stay in the user's browser. Only downloaded files enter NovaCut.
(() => {
  "use strict";
  const host = document.getElementById("planWebFilm");
  if (!host) return;
  const sites = {
    muse_web: ["Muse", "https://muse.ai/"],
    flow_web: ["Google Flow", "https://flow.google.com/"],
  };
  const base = "/api/creator/muse/";
  host.innerHTML = `
    <div class="wf-head">
      <div><h3>Làm phim bằng tài khoản web</h3><p id="wfSummary"></p></div>
      <a id="wfLogin" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer"></a>
    </div>
    <p>Đăng nhập trên trang chính thức, dán mô tả rồi tạo và tải clip về máy. NovaCut không đọc phiên đăng nhập. Trang tạo phim có thể trừ lượt của tài khoản.</p>
    <div class="wf-body">
      <div>
        <label>1. Chọn cảnh để tạo<select id="wfShot"></select></label>
        <textarea id="wfPrompt" readonly rows="4" aria-label="Mô tả cảnh trên web"></textarea>
        <div class="fp-actions">
          <button type="button" id="wfCopy">Sao chép mô tả</button>
          <a hidden id="wfPrevious" download>Tải khung cuối cảnh trước</a>
        </div>
        <p id="wfTip"></p>
      </div>
      <div>
        <h3>2. Đưa video vào phim</h3>
        <div class="fp-actions">
          <button type="button" id="wfPick">Nhập clip</button>
          <button type="button" id="wfMany">Nhập nhiều cảnh</button>
          <button type="button" id="wfFull">Chia một video dài</button>
        </div>
        <input type="file" id="wfFiles" accept="video/mp4,video/quicktime,.mp4,.mov" hidden>
        <p>MP4 hoặc MOV. Mỗi clip tối đa 512 MB. Video dài tối đa 2 GB sẽ được chia đều theo số cảnh.</p>
        <video id="wfPreview" hidden controls playsinline preload="metadata" aria-label="Xem trước cảnh đã nhập"></video>
        <a hidden id="wfFrame" download>Tải ảnh cuối để tạo cảnh tiếp</a>
      </div>
    </div>
    <div class="wf-head">
      <div><b id="wfCount"></b><p id="wfStatus" role="status" aria-live="polite"></p></div>
      <div class="fp-actions">
        <button type="button" id="wfRefresh">Cập nhật</button>
        <button type="button" class="fp-primary" id="wfExport" disabled>3. Ghép và xuất phim</button>
      </div>
    </div>
    <div id="wfResult" hidden>
      <p id="wfTrackNotice" role="status" hidden></p>
      <video id="wfVideo" controls playsinline preload="metadata" aria-label="Xem phim đã ghép"></video>
      <div class="fp-actions"><a id="wfMP4" download>Tải MP4</a><a id="wfSrt" download>Tải phụ đề</a></div>
    </div>`;
  const $ = id => document.getElementById("wf" + id);
  let session, timer, picking;
  const url = s => base + "web/" + s.draft.id;
  const message = (s, text, bad = false) => {
    if (s !== session) return;
    $("Status").textContent = text;
    $("Status").classList.toggle("wf-error", bad);
  };
  async function send(path, options) {
    const res = await fetch(path, options || {cache: "no-store"});
    const body = await res.json().catch(() => null);
    if (!res.ok || !body) throw new Error(typeof body?.detail === "string" ? body.detail : "Chưa đọc được kết quả từ NovaCut.");
    return body;
  }
  function controls(s) {
    if (s !== session) return;
    // A failed status request is not evidence that the draft has no clips.
    // Do not offer replacements until we know which slots already have files.
    $("Shot").disabled = $("Refresh").disabled = s.busy;
    for (const id of ["Pick", "Many", "Full", "Export"]) $(id).disabled = s.busy || s.running || !s.loaded;
    $("Export").disabled ||= s.clips.size !== s.draft.shots.length;
    $("Count").textContent = "Đã nhập " + s.clips.size + "/" + s.draft.shots.length + " cảnh";
  }
  function preview(node, src) {
    if (node.getAttribute("src") === src) return;
    node.pause();
    if (src) node.src = src;
    else node.removeAttribute("src");
    node.hidden = !src;
    node.load();
  }
  function shot(s) {
    if (s !== session) return;
    const index = s.index, clip = s.clips.get(index), prev = s.clips.get(index - 1);
    const path = url(s) + "/clips/";
    $("Shot").value = String(index);
    $("Prompt").value = s.draft.shots[index - 1].prompt;
    $("Pick").textContent = (clip ? "Thay" : "Nhập") + " cảnh " + index;
    $("Frame").hidden = !clip;
    $("Previous").hidden = !prev;
    if (prev) $("Previous").href = path + (index - 1) + "/frame.jpg?v=" + prev.version;
    if (clip) $("Frame").href = path + index + "/frame.jpg?v=" + clip.version;
    $("Tip").textContent = index === 1 ? "Giữ cùng nhân vật, trang phục và khung hình ở mọi cảnh." :
      (prev ? "Dùng ảnh cuối vừa tải làm ảnh mở đầu hoặc ảnh tham chiếu cho cảnh này." :
        "Nhập cảnh trước để lấy ảnh cuối làm tham chiếu.");
    preview($("Preview"), clip ? path + index + "?v=" + clip.version : "");
  }
  function clips(s, data, advance = false) {
    if (s !== session) return;
    s.clips = new Map(data.clips.map(c => [c.index, c]));
    if (advance) {
      const next = s.draft.shots.find(x => x.index > s.index && !s.clips.has(x.index)) ||
        s.draft.shots.find(x => !s.clips.has(x.index));
      if (next) s.index = next.index;
    }
    $("Shot").replaceChildren(...s.draft.shots.map(x => new Option(
      (s.clips.has(x.index) ? "✓ " : "") + x.index + ". " + x.title, String(x.index))));
    shot(s);
    controls(s);
  }
  function trackNotice(s) {
    const saved = s.exportTracks;
    const matches = saved && saved.voice === s.tracks.voice && saved.subtitles === s.tracks.subtitles;
    $("TrackNotice").hidden = $("Result").hidden || !!matches;
    if (!$("TrackNotice").hidden) $("TrackNotice").textContent = saved
      ? "Phim bên dưới vẫn dùng cài đặt giọng đọc và phụ đề cũ. Bấm Ghép và xuất phim để áp dụng thay đổi."
      : "Đây là bản đã xuất trước đó. Nếu đã đổi giọng đọc hoặc phụ đề, hãy bấm Ghép và xuất phim để cập nhật.";
  }
  function checkExport(s, job) {
    if (s !== session) return;
    clearTimeout(timer);
    s.running = job?.status === "running";
    const ready = job?.status === "completed" && job.url?.startsWith(base + "batches/");
    $("Result").hidden = !ready;
    if (ready) {
      preview($("Video"), job.url);
      $("MP4").href = job.url + "?download=1";
      $("Srt").hidden = !job.srt_url?.startsWith(base + "batches/");
      if (!$("Srt").hidden) {
        $("Srt").href = job.srt_url;
        $("Srt").textContent = s.draft.brief.german_level ? "Tải phụ đề Đức – Việt .srt" : "Tải phụ đề .srt";
      }
    } else {
      preview($("Video"), "");
      $("MP4").removeAttribute("href");
      $("Srt").removeAttribute("href");
      if (!s.running) s.exportTracks = null;
    }
    trackNotice(s);
    if (job) message(s, job.message || "Đang kiểm tra phim…", job.status === "failed");
    if (s.running) timer = setTimeout(() => refresh(s), 1800);
    controls(s);
  }
  async function refresh(s, first = false) {
    if (s !== session || s.busy) return;
    const revision = s.draft.revision;
    s.busy = true;
    controls(s);
    try {
      const data = await send(url(s));
      if (s !== session) return;
      s.loaded = true;
      clips(s, data, first && data.clips.some(c => c.index === 1));
      if (revision !== s.draft.revision) return;
      if (!data.export) message(s, "Có thể đóng trang rồi mở lại kịch bản để làm tiếp.");
      checkExport(s, data.export);
    } catch (err) {
      s.loaded = false;
      message(s, "Bấm Cập nhật để kiểm tra lại. " + err.message, true);
    } finally { s.busy = false; controls(s); }
  }
  $("Refresh").onclick = () => refresh(session);
  $("Shot").onchange = () => {
    session.index = Number($("Shot").value);
    shot(session);
  };
  $("Copy").onclick = async () => {
    const s = session;
    try {
      await navigator.clipboard.writeText($("Prompt").value);
      message(s, "Đã sao chép mô tả cảnh " + s.index + ". Dán vào " + sites[s.renderer][0] + " để tạo clip.");
    } catch {
      $("Prompt").focus();
      $("Prompt").select();
      message(s, "Đã chọn mô tả. Nhấn Ctrl+C hoặc ⌘C để sao chép.");
    }
  };
  for (const id of ["Pick","Many","Full"]) {
    $(id).onclick = () => {
      const input = $("Files");
      input.value = "";
      input.multiple = id === "Many";
      picking = {s: session, mode: id, first: session.index};
      input.click();
    };
  }
  $("Files").onchange = async () => {
    if (!picking) return;
    const {s, mode, first} = picking;
    picking = null;
    const files = Array.from($("Files").files || []);
    $("Files").value = "";
    if (!files.length || s !== session || !s.loaded || s.busy || s.running) return;
    const whole = mode === "Full";
    if (mode === "Many") files.sort((a,b) => a.name.localeCompare(b.name, "vi", {numeric: true}));
    if (first + files.length - 1 > s.draft.shots.length) return message(s, "Quá số cảnh còn lại. Chọn lại cảnh bắt đầu.", true);
    if (files.some(f => !/\.(mov|mp4)$/i.test(f.name) || !f.size || f.size > (whole ? 2048 : 512)*1024**2)) {
      return message(s, "Kiểm tra định dạng MP4, MOV và dung lượng của tệp.", true);
    }
    const replace = whole ? s.clips.size : files.filter((_,i) => s.clips.has(first+i)).length;
    const mapping = whole ? "Chia đều video thành " + s.draft.shots.length + " cảnh?" :
      files.map((f,i) => "Cảnh " + (first+i) + " · " + f.name).join("\n");
    if ((whole || replace || files.length > 1) && !confirm(mapping + (replace ? "\nThay " + replace + " cảnh đã nhập trong kịch bản này?" : ""))) return;
    s.busy = true;
    controls(s);
    try {
      for (const [i, file] of files.entries()) {
        if (session !== s) return;
        const index = whole ? 0 : first + i;
        message(s, whole ? "Đang chia video theo kịch bản…" : "Đang nhập cảnh " + index + "…");
        const result = await send(url(s) + "/clips/" + index + "?revision=" + s.draft.revision, {method: "PUT", body: file});
        if (s !== session) return;
        s.index = index || 1;
        clips(s, result, !whole && i === files.length - 1);
        checkExport(s, null);
      }
      message(s, s.clips.size === s.draft.shots.length ? "Đã đủ video. Kiểm tra thứ tự rồi bấm Ghép và xuất phim." : "Đã lưu video trên máy.");
    } catch (err) { message(s, err.message, true); }
    finally { s.busy = false; controls(s); }
  };
  $("Export").onclick = async () => {
    const s = session;
    if (!s || s.busy || s.running || $("Export").disabled) return;
    const revision = s.draft.revision, tracks = {...s.tracks};
    s.busy = true;
    controls(s);
    try {
      const job = await send(url(s) + "/export", {method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({revision, renderer: s.renderer, ...tracks})});
      if (s !== session || revision !== s.draft.revision) return;
      s.exportTracks = tracks;
      checkExport(s, job);
    } catch (err) { message(s, err.message, true); }
    finally { s.busy = false; controls(s); }
  };
  function close() {
    clearTimeout(timer);
    session = null;
    host.hidden = true;
    preview($("Preview"), "");
    preview($("Video"), "");
  }
  function open(draft, renderer, tracks) {
    if (!sites[renderer] || draft.shots.length !== draft.brief.count || !draft.shots.length) return;
    if (session?.draft.id !== draft.id) {
      close();
      session = {draft, renderer, tracks, index:1, clips:new Map(), running:false, busy:false, loaded:false};
      clips(session, {clips:[]});
      checkExport(session, null);
      message(session, "Đang kiểm tra các cảnh đã nhập…");
      refresh(session, true);
    }
    const changed = session.revision !== undefined && session.revision !== draft.revision;
    Object.assign(session, {draft, renderer, tracks, revision:draft.revision});
    host.hidden = false;
    $("Login").textContent = "Đăng nhập " + sites[renderer][0] + " ↗";
    $("Login").href = sites[renderer][1];
    $("Summary").textContent = draft.brief.ratio + " · " + draft.shots.length + " cảnh" +
      (draft.brief.target_seconds ? " · Căn mỗi cảnh về 5 giây" : " · Giữ thời lượng tệp nhập");
    shot(session);
    if (changed) {
      checkExport(session, null);
      message(session, "Kịch bản đã sửa. Hãy kiểm tra các cảnh đã nhập trước khi xuất lại.");
    } else trackNotice(session);
  }
  window.NovaWebFilm = {open, close};
})();
