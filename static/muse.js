(() => {
  "use strict";
  const panel = document.getElementById("c-muse");
  const $ = name => document.getElementById("muse" + name);
  const prefix = "/api/creator/muse";
  const fmt = n => n.toLocaleString("vi-VN");
  const statuses = {
    total: "Tất cả", queued: "Chờ", running: "Đang chạy", succeeded: "Đã lưu",
    partial: "Thiếu thời lượng", failed: "Lỗi",
  };
  let current, config, timer, generation = 0, busy = false, edited = false;
  let filter = "total", page = 0;
  const pageSize = 25;

  async function api(path, body) {
    const res = await fetch(prefix + path, body === undefined ? { cache: "no-store" } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok || !data) {
      const detail = data?.detail;
      const message = Array.isArray(detail) ? detail[0]?.msg : detail;
      throw new Error(message || `Không đọc được phản hồi từ NovaCut (HTTP ${res.status}).`);
    }
    return data;
  }

  // A key entered for one server must never follow a URL edit or another batch.
  function endpoint(value) {
    try {
      const url = new URL(value);
      if (url.username || url.password || url.search || url.hash || !/^\/(v1\/?)?$/.test(url.pathname)) return "";
      if (url.protocol !== "https:" && !(url.protocol === "http:" &&
          /^(localhost|127\.\d+\.\d+\.\d+|\[::1\])$/.test(url.hostname))) return "";
      return url.origin + "/v1";
    } catch {
      return "";
    }
  }
  function credentials() {
    return { base_url: endpoint($("Base").value), api_key: $("Key").value.trim() };
  }
  // The idea form can run before this tab is opened. Leave the address
  // blank then, so the server can resolve its configured Gateway.
  panel.filmOptions = (film = null) => {
    const { base_url, api_key } = credentials();
    const configured = !!config || edited || !!api_key;
    if (configured && !base_url) throw new Error("Hãy kiểm tra địa chỉ Gateway trong Muse Pool.");
    if (film) {
      if (api_key && base_url !== endpoint(film.base_url)) {
        throw new Error(`Chọn Gateway ${film.base_url} rồi nhập lại khóa của phim này trong Muse Pool.`);
      }
      return { base_url: film.base_url, api_key };
    }
    const concurrency = Number($("Concurrency").value);
    if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 100) {
      throw new Error("Chọn từ 1 đến 100 video chạy cùng lúc trong Muse Pool.");
    }
    if (!$("Model").value) throw new Error("Chọn mô hình video trong Muse Pool.");
    return { base_url: configured ? base_url : "", api_key, model: $("Model").value, concurrency };
  };
  function connectionInfo(message, state = "") {
    $("Connection").textContent = message;
    $("Connection").className = "field-hint " + state;
  }
  function resetConnection() {
    const base = endpoint($("Base").value);
    $("Dashboard").hidden = !base;
    if (base) $("Dashboard").href = new URL(base).origin;
    $("Key").placeholder = config?.has_key && base === endpoint(config.base_url)
      ? "Để trống để dùng khóa đã cấu hình"
      : base.startsWith("https:") ? "Bắt buộc khi dùng HTTPS" : "Nhập nếu Gateway yêu cầu";
    $("Model").replaceChildren(new Option("muse-video", "muse-video"));
    connectionInfo(base ? "Kiểm tra kết nối để nạp danh sách mô hình và nhóm video."
      : "Dùng địa chỉ HTTPS hoặc HTTP trên máy này, có thể kết thúc bằng /v1.", base ? "" : "muse-error");
    updateCount();
  }
  $("Base").oninput = () => {
    edited = true;
    $("Key").value = "";
    resetConnection();
  };
  $("Key").oninput = () => { edited = true; resetConnection(); };
  $("Check").onclick = async () => {
    if (!endpoint($("Base").value)) return;
    edited = true;
    $("Check").disabled = $("Base").disabled = $("Key").disabled = true;
    connectionInfo("Đang kiểm tra Gateway…");
    updateCount();
    try {
      const { models } = await api("/check", credentials());
      const previous = $("Model").value;
      $("Model").replaceChildren(...models.map(id => new Option(id, id)));
      if (!models.length) throw new Error("Gateway chưa cấp quyền dùng mô hình video cho khóa này.");
      if (models.includes(previous)) $("Model").value = previous;
      connectionInfo(`Đã kết nối · ${models.length} mô hình video. Xem số tài khoản sẵn sàng trên Gateway.`, "muse-ok");
    } catch (err) {
      connectionInfo(err.message, "muse-error");
    } finally {
      $("Check").disabled = $("Base").disabled = $("Key").disabled = false;
      updateCount();
    }
  };

  function prompts() {
    return $("Prompts").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  }
  function updateCount() {
    const lines = prompts(), copies = Number($("Copies").value), total = lines.length * copies;
    const long = lines.findIndex(s => s.length > 40000 || (s.length > 20000 && Array.from(s).length > 20000));
    const error = long >= 0 ? `Prompt ${long + 1} vượt quá 20.000 ký tự.`
      : total > 1000 ? `Đã chọn ${fmt(total)} video. Mỗi lô tối đa 1.000 video.` : "";
    const space = Number.isFinite(config?.free_bytes)
      ? ` · Còn ${fmt(Math.floor(config.free_bytes / 2 ** 30))} GiB trên ổ lưu video` : "";
    $("Count").classList.toggle("muse-error", !!error);
    $("Count").textContent = error || `${fmt(lines.length)} prompt × ${fmt(copies)} = ${fmt(total)} video${space}`;
    const active = current?.status === "running" || !!current?.running;
    $("Start").textContent = busy ? "Đang gửi yêu cầu…" : active ? "Đang xử lý lô hiện tại"
      : total > 0 && !error ? `Tạo ${fmt(total)} video` : "Tạo lô video";
    $("Start").disabled = busy || active || $("Check").disabled || !endpoint($("Base").value)
      || !total || !!error || !$("Model").value || !$("Form").checkValidity();
  }
  $("Form").oninput = () => {
    $("PlanInfo").hidden = true;
    $("FormError").textContent = "";
    updateCount();
  };

  function importPrompts(text) {
    if (!text.trim()) {
      $("FormError").textContent = "Không có prompt để nhập. Hãy tạo cảnh ở mục Kịch bản hoặc chọn một tệp có nội dung.";
      return;
    }
    $("PlanInfo").hidden = true;
    $("Prompts").value = [$("Prompts").value.trim(), text.trim()].filter(Boolean).join("\n");
    $("FormError").textContent = "";
    updateCount();
  }
  $("Story").onclick = () => importPrompts(
    Array.from(document.querySelectorAll("#scenesContainer .ai-sc-veo"), el => el.value.replace(/[\r\n]+/g, " ")).join("\n")
  );
  $("Import").onclick = () => $("File").click();
  $("File").onchange = async () => {
    const file = $("File").files[0];
    if (!file) return;
    $("File").value = "";
    try {
      if (file.size > 80 * 1024 ** 2) throw new Error("Tệp TXT vượt quá 80 MiB.");
      let text = await file.text();
      // Extract just the prompts when using NovaCut's storyboard export.
      if (text.trimStart().startsWith("=== BỘ PROMPT HÀNG LOẠT LIỀN MẠCH NOVACUT")) {
        text = Array.from(text.matchAll(/^Muse Prompt\s*:\s*(.+)$/gm), m => m[1]).join("\n");
      }
      importPrompts(text);
    } catch (err) {
      $("FormError").textContent = err.message;
    }
  };

  function label(batch) {
    const state = { running: "Đang chạy", paused: "Tạm dừng", completed: "Kết thúc" };
    return `${new Date(batch.created_at * 1000).toLocaleString("vi-VN")} · ${fmt(batch.total)} video · ${state[batch.status]}`;
  }
  function show(batch) {
    const refreshForm = current?.status !== batch.status || !!current?.running !== !!batch.running;
    if (current?.id !== batch.id) {
      page = 0;
      filter = "total";
      $("Items").scrollTop = 0;
    }
    current = batch;
    if (refreshForm) updateCount();
    const history = $("History");
    let option = Array.from(history.options).find(item => item.value === batch.id);
    if (!option) {
      option = new Option("", batch.id);
      history.prepend(option);
    }
    option.textContent = label(batch);
    history.value = batch.id;
    history.hidden = $("Detail").hidden = false;
    $("Empty").hidden = true;
    const done = batch.succeeded + batch.partial + batch.failed;
    $("Meta").textContent = `${batch.base_url} · ${batch.model} · ${batch.duration} giây · ${batch.ratio} · Tối đa ${batch.concurrency} cùng lúc`;
    $("Accounts").textContent = `Đã ghi nhận ${batch.accounts_used} tài khoản`;
    $("Progress").textContent = `Đã xử lý ${fmt(done)}/${fmt(batch.total)}`;
    $("Bar").max = batch.total;
    $("Bar").value = done;
    $("Pause").hidden = batch.status !== "running" || !batch.queued;
    $("Resume").hidden = batch.status !== "paused" || !!batch.running;
    $("Retry").hidden = batch.status !== "completed" || !batch.failed;
    $("Retry").textContent = `Thử lại ${batch.failed} video lỗi`;
    const wait = batch.retry_at > Date.now() / 1000 && batch.retry_at < 8.64e12
      ? ` Gateway giới hạn yêu cầu đến ${new Date(batch.retry_at * 1000).toLocaleString("vi-VN")}.` : "";
    const drain = batch.status === "paused" && batch.running
      ? ` Chờ ${batch.running} video đang chạy kết thúc trước khi tiếp tục.` : "";
    $("Message").textContent = batch.message + wait + drain;
    $("Output").textContent = batch.output_dir ? "Thư mục lưu · " + batch.output_dir : "";
    showAssembly(batch);
    renderItems();
  }

  let joining = false;
  function showAssembly(batch) {
    const state = batch.assembly || {};
    const ready = batch.status === "completed" && batch.total === batch.succeeded;
    const finished = state.status === "completed" && !!state.url;
    const active = state.status === "running";
    $("Assembly").hidden = !ready && !active && !finished;
    $("Join").hidden = batch.copies !== 1 || active || finished;
    $("Join").disabled = joining;
    $("Join").textContent = state.status === "failed" ? "Ghép lại" : `Ghép ${fmt(batch.total)} cảnh thành phim`;
    $("JoinMessage").textContent = active ? `${state.message} · ${state.progress}%` : state.message ||
      "Ghép theo thứ tự prompt, giữ âm thanh gốc và lưu MP4 vào Kho tệp.";
    $("Joined").hidden = !finished;
    if (finished) {
      $("WatchFilm").href = state.url;
      $("SaveFilm").href = state.url + "?download=true";
    }
  }

  async function checkAssembly(start = false) {
    const batch = current;
    if (busy || joining || !batch) return;
    clearTimeout(timer);
    const token = ++generation;
    joining = true;
    $("Join").disabled = true;
    try {
      const state = await api(`/batches/${encodeURIComponent(batch.id)}/assemble`, start ? {} : undefined);
      if (token !== generation || batch !== current) return;
      batch.assembly = state;
      $("QueueError").textContent = "";
      showAssembly(batch);
    } catch (err) {
      if (token === generation) $("QueueError").textContent = err.message;
    } finally {
      joining = false;
      $("Join").disabled = false;
      if (token === generation) poll();
    }
  }
  $("Join").onclick = () => checkAssembly(true);

  function renderItems() {
    const batch = current;
    for (const btn of $("Filters").children) {
      const key = btn.dataset.filter;
      btn.textContent = `${statuses[key]} · ${fmt(batch[key])}`;
      btn.setAttribute("aria-pressed", String(filter === key));
    }
    const items = batch.items.filter(item => filter === "total" || filter === item.status);
    const pages = Math.max(1, Math.ceil(items.length / pageSize));
    page = Math.min(page, pages - 1);
    $("Pages").hidden = pages === 1;
    $("Page").textContent = `Trang ${page + 1}/${pages}`;
    $("Prev").disabled = page === 0;
    $("Next").disabled = page === pages - 1;
    const rows = items.slice(page * pageSize, (page + 1) * pageSize).map(item => {
      const row = document.createElement("li");
      const header = document.createElement("div");
      header.className = "muse-row";
      const status = document.createElement("strong");
      status.className = item.status;
      status.textContent = `#${item.index} · ${statuses[item.status]}`;
      header.append(status);
      if (item.url?.startsWith(prefix + "/")) {
        const view = document.createElement("a");
        view.href = item.url;
        view.target = "_blank";
        view.rel = "noopener";
        view.textContent = "Xem";
        const download = document.createElement("a");
        download.href = item.url + "?download=1";
        download.download = "";
        download.textContent = "Tải MP4";
        header.append(view, download);
      }
      const prompt = document.createElement("span");
      prompt.textContent = item.prompt;
      row.append(header, prompt);
      if (item.task_id) {
        const task = document.createElement("small");
        task.textContent = item.task_id;
        row.append(task);
      }
      if (item.error) {
        const error = document.createElement("p");
        error.className = "muse-error";
        error.textContent = item.error;
        row.append(error);
      }
      return row;
    });
    $("Items").replaceChildren(...rows);
    if (!rows.length) $("Items").textContent = "Không có video ở trạng thái này.";
  }
  function changePage(index, key = filter) {
    page = index;
    filter = key;
    renderItems();
    $("Items").scrollTop = 0;
  }
  for (const key of Object.keys(statuses)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn-ghost-sm";
    button.dataset.filter = key;
    button.onclick = () => changePage(0, key);
    $("Filters").append(button);
  }
  $("Prev").onclick = () => changePage(page - 1);
  $("Next").onclick = () => changePage(page + 1);

  function visible() {
    return !document.hidden && !panel.classList.contains("hidden") &&
      document.getElementById("ws-creator").classList.contains("active");
  }
  function poll() {
    clearTimeout(timer);
    if (visible() && !busy && (current?.status === "running" || current?.running)) {
      timer = setTimeout(() => refresh(false), 5000);
    } else if (visible() && !busy && current?.assembly?.status === "running") {
      timer = setTimeout(() => checkAssembly(), 2000);
    }
  }
  let requestedBatch;
  panel.selectFilmBatch = id => { requestedBatch = id; };
  async function refresh(history = true) {
    if (busy) return;
    const token = ++generation;
    clearTimeout(timer);
    let id = requestedBatch || $("History").value;
    requestedBatch = null;
    try {
      if (history) {
        const batches = await api("/batches");
        if (token !== generation) return;
        $("History").replaceChildren(...batches.map(batch => new Option(label(batch), batch.id)));
        if (!batches.some(batch => batch.id === id)) {
          id = (batches.find(batch => batch.status === "running") || batches[0])?.id;
        }
      }
      if (id) {
        $("History").value = id;
        const batch = await api("/batches/" + encodeURIComponent(id));
        if (token !== generation) return;
        show(batch);
      } else {
        current = null;
        updateCount();
        $("History").hidden = $("Detail").hidden = true;
        $("Empty").hidden = false;
      }
      $("QueueError").textContent = "";
    } catch (err) {
      if (token === generation) $("QueueError").textContent = err.message;
    } finally {
      if (token === generation) poll();
    }
  }
  $("Refresh").onclick = () => refresh();
  $("History").onchange = () => {
    $("Detail").hidden = true;
    refresh(false);
  };

  async function submit(path, body, error) {
    if (busy) return;
    generation++;
    clearTimeout(timer);
    busy = true;
    const controls = ["History", "Refresh", "Pause", "Resume", "Retry", "Check"];
    controls.forEach(name => { $(name).disabled = true; });
    updateCount();
    $("FormError").textContent = $("QueueError").textContent = "";
    try {
      show(await api("/batches" + path, body));
    } catch (err) {
      error.textContent = err.message;
    } finally {
      busy = false;
      controls.forEach(name => { $(name).disabled = false; });
      updateCount();
      poll();
    }
  }
  $("Form").onsubmit = event => {
    event.preventDefault();
    updateCount();
    if ($("Start").disabled) return;
    const body = {
      ...credentials(), prompts: prompts(), model: $("Model").value, copies: Number($("Copies").value),
      duration: Number($("Duration").value), ratio: $("Ratio").value, concurrency: Number($("Concurrency").value),
    };
    const total = fmt(body.prompts.length * body.copies);
    if (confirm(`Tạo ${total} video × ${body.duration} giây, ${body.ratio} với ${body.model} tại ${body.base_url}?\nLô này sẽ dùng hạn mức của nhóm tài khoản Muse.`)) {
      submit("", body, $("FormError"));
    }
  };
  function action(name) {
    const { base_url, api_key } = credentials();
    if (name !== "pause" && api_key && (!base_url || base_url !== endpoint(current.base_url))) {
      $("QueueError").textContent = `Đặt địa chỉ Gateway về ${current.base_url} rồi nhập lại khóa của lô này.`;
      return;
    }
    if (name === "retry" && !confirm(`Thử lại ${current.failed} video lỗi tại ${current.base_url}? Thao tác này có thể dùng thêm hạn mức Muse.`)) return;
    submit(`/${encodeURIComponent(current.id)}/${name}`, name === "pause" ? {} : { api_key }, $("QueueError"));
  }
  $("Pause").onclick = () => action("pause");
  $("Resume").onclick = () => action("resume");
  $("Retry").onclick = () => action("retry");

  async function onVisibility() {
    clearTimeout(timer);
    if (!visible()) return;
    refresh();
    try {
      const initial = !config;
      config = await api("/config");
      if (initial && !edited && !$("Key").value) {
        $("Base").value = config.base_url;
        resetConnection();
      } else updateCount();
    } catch (err) {
      connectionInfo(err.message, "muse-error");
    }
  }
  const observer = new MutationObserver(onVisibility);
  for (const pane of [panel, document.getElementById("ws-creator")]) {
    observer.observe(pane, { attributes: true, attributeFilter: ["class"] });
  }
  document.addEventListener("visibilitychange", onVisibility);
  resetConnection();
  onVisibility();
})();
