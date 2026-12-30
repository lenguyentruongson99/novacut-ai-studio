(() => {
  "use strict";
  const $ = name => document.getElementById("gh" + name);
  const plan = name => document.getElementById("plan" + name);
  const base = "/api/creator/github";
  const groups = [
    ["Kịch bản", ["ollama", "webui"]],
    ["Hình ảnh", ["comfyui", "iopaint", "upscayl"]],
    ["Giọng đọc và phụ đề", ["vieneu", "piper", "whisper"]],
    ["Dựng phim", ["remotion", "moneyprinter", "autoeditor"]],
  ];
  const voices = ["vieneu", "piper"];
  const forms = ["Ollama", "Comfy", "Image", "Money", "Remotion", "Jump"];
  const form = {ollama: "Ollama", comfyui: "Comfy", iopaint: "Image", upscayl: "Image",
    moneyprinter: "Money", remotion: "Remotion", whisper: "Jump", autoeditor: "Jump", piper: "Jump", vieneu: "Jump"};
  const dialog = $("Dialog");
  let data, current, job, timer, pending = false, refreshing = false, loadToken = 0;
  const projects = new Map();
  const label = project => project.ready ? "Sẵn sàng" : "Cần thiết lập";
  const running = () => job?.status === "running";
  const notify = (type, detail) => document.dispatchEvent(new CustomEvent("novacut:" + type, {detail}));

  async function api(path, body, timeout = 30000) {
    const multipart = body instanceof FormData;
    const options = {cache: "no-store", signal: globalThis.AbortSignal?.timeout?.(timeout)};
    if (body) {
      options.method = "POST";
      options.body = multipart ? body : JSON.stringify(body);
      if (!multipart) options.headers = {"Content-Type": "application/json"};
    }
    let response;
    try {
      response = await fetch(path.startsWith("/api/") ? path : base + path, options);
    } catch (err) {
      if (err.name === "TimeoutError") throw new Error("Quá thời gian chờ. Kiểm tra tiến độ hoặc Kho tệp trước khi chạy lại.");
      throw new Error("Chưa kết nối được với NovaCut. Kiểm tra ứng dụng đang chạy trên máy rồi bấm Kiểm tra lại.");
    }
    const value = await response.json().catch(() => null);
    if (!response.ok || !value) {
      throw new Error(typeof value?.detail === "string" ? value.detail : "Chưa xử lý được yêu cầu. Kiểm tra công cụ và dữ liệu đầu vào.");
    }
    return value;
  }

  function controls() {
    const locked = pending || refreshing || running();
    for (const name of ["Install", "InstallTurbo", "Start", "Source", "All", "Actions"]) $(name).disabled = locked;
    $("Refresh").disabled = pending || refreshing;
    $("Choose").disabled = $("Projects").inert = pending || refreshing;
  }

  function error(message) {
    $("Error").textContent = message;
    $("Feedback").hidden = !message && !$("Notice").textContent && $("Result").hidden;
  }
  function status(text, progress, media, image = false) {
    $("Notice").textContent = text;
    $("Progress").hidden = progress === undefined;
    if (Number.isFinite(progress) && progress > 0) $("Progress").value = progress;
    else $("Progress").removeAttribute("value");
    const localMedia = path => /^\/api\/(storage|creator\/github)\//.test(path || "");
    $("Result").hidden = !localMedia(media?.url);
    if (!$("Result").hidden) {
      $("Watch").href = media.url;
      $("Download").href = localMedia(media.download_url) ? media.download_url :
        media.url + (media.url.includes("?") ? "&" : "?") + "download=true";
      $("Path").textContent = media.saved_path || "";
      $("Preview").hidden = !image;
      if (image) $("Preview").src = media.url;
    }
    error("");
  }

  function selectOptions(select, values, preferred) {
    select.replaceChildren(...values.map(v => new Option(v, v)));
    if (values.includes(preferred)) select.value = preferred;
  }

  function menu() {
    const entries = [], mobile = [];
    projects.clear();
    for (const [title, ids] of groups) {
      const tools = ids.map(id => data.projects.find(p => p.id === id)).filter(Boolean);
      if (!tools.length) continue;
      const heading = document.createElement("h4");
      heading.textContent = title;
      entries.push(heading);
      const group = document.createElement("optgroup");
      group.label = title;
      for (const item of tools) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = item.name;
        btn.dataset.ready = String(item.ready);
        btn.setAttribute("aria-label", item.name + " · " + label(item));
        btn.setAttribute("aria-controls", "ghPanel");
        btn.onclick = () => choose(item.id);
        projects.set(item.id, {item, btn});
        entries.push(btn);
        group.append(new Option(item.name + " · " + label(item), item.id));
      }
      mobile.push(group);
    }
    $("Projects").replaceChildren(...entries);
    $("Choose").replaceChildren(...mobile);
    const n = data.projects.filter(p => p.ready).length;
    const downloaded = data.projects.filter(p => p.source_present).length;
    const disk = Number.isFinite(data.free_gb) ? " · Còn " + data.free_gb.toLocaleString("vi-VN", {maximumFractionDigits: 1}) + " GB" : "";
    $("Summary").textContent = n + "/" + data.projects.length + " sẵn sàng · " + downloaded + " mã nguồn đã tải" + disk;
  }

  async function scripts() {
    const token = ++loadToken;
    $("Render").disabled = true;
    $("Plan").replaceChildren();
    $("PlanInfo").textContent = "Đang tìm kịch bản…";
    try {
      const {plans} = await api("/api/creator/plans");
      if (token !== loadToken) return;
      const ready = plans.filter(p => p.ready && p.ready === p.count);
      $("Plan").replaceChildren(...ready.map(p => new Option(p.title + " · " + p.count + " cảnh", p.id)));
      $("Render").disabled = !ready.length;
      $("PlanInfo").textContent = ready.length ? "Bản xem trước hiển thị chữ theo từng cảnh, không có âm thanh." :
        "Chưa có kịch bản hoàn tất. Trở lại Từ ý tưởng và bấm Chỉ tạo prompt.";
    } catch (err) {
      if (token === loadToken) $("PlanInfo").textContent = err.message;
    }
  }

  function choose(id) {
    const project = projects.get(id);
    if (!project) return;
    const old = current?.id;
    current = project.item;
    for (const [key, {btn}] of projects) btn.setAttribute("aria-current", String(id === key));
    $("Choose").value = id;
    if (old !== id) {
      $("Panel").scrollTop = 0;
      if (!running() && !pending) error("");
    }
    $("Name").textContent = current.name;
    $("Description").textContent = current.description;
    $("State").dataset.ready = String(current.ready);
    $("State").textContent = current.message || label(current);
    $("Repo").hidden = !/^https:\/\/github\.com\//.test(current.url);
    if (!$("Repo").hidden) $("Repo").href = current.url;
    const local = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/.test(current.action_url);
    $("External").hidden = !local && !/^https:\/\//.test(current.action_url);
    if (!$("External").hidden) {
      $("External").href = current.action_url;
      $("External").textContent = local ? "Mở " + current.name + " ↗" : "Trang cài đặt ↗";
    }
    $("Setup").open = !current.ready;
    $("Guide").textContent = current.setup || "";
    $("Install").hidden = !current.can_install;
    const turbo = id === "vieneu" && current.can_install_turbo === true;
    $("Podcast").hidden = !turbo && !(id === "vieneu" && current.turbo_ready);
    $("InstallTurbo").hidden = !turbo;
    $("TurboState").textContent = current.turbo_ready ?
      "Đã có VieNeu Turbo cho Podcast. Chọn Đọc tiếng Việt trên máy trong mục Podcast để nghe thử." :
      "Hai giọng Việt cho Podcast. Bộ Turbo và trình giải mã MOSS cài riêng, giữ nguyên bản Nano nếu đã có.";
    $("Start").hidden = !current.can_start;
    $("Source").hidden = !!current.source_present;
    $("Present").hidden = !current.source_present;
    $("Present").textContent = current.commit ? "Đã tải mã nguồn · " + current.commit.slice(0, 8) : "Đã tải mã nguồn";
    $("Present").title = ".runtime/github/sources/" + id + ".zip";
    $("All").hidden = data.projects.every(p => p.source_present);
    $("Actions").hidden = !form[id] || !(current.ready || (id === "ollama" && data.models?.length));
    for (const name of forms) $(name).hidden = form[id] !== name;
    if ($("Actions").hidden) return;
    if (id === "ollama") selectOptions($("Model"), data.models || [], data.selected_model);
    if (id === "comfyui") selectOptions($("Checkpoint"), data.checkpoints || [], $("Checkpoint").value);
    if (id === "remotion") scripts();
    if (form[id] === "Image") {
      $("ScaleField").hidden = id !== "upscayl";
      $("Paint").hidden = id !== "iopaint";
      $("Edit").textContent = id === "iopaint" ? "Xóa vùng đã chọn" : "Phóng to ảnh";
      paintControls();
    }
    if (form[id] === "Jump") {
      const [action, hint] = {
        autoeditor: ["Mở trình chỉnh sửa", "Chọn video, sau đó bấm Cắt Khoảng Lặng AI để bỏ những đoạn im tiếng."],
        whisper: ["Mở Dịch và phụ đề", "Chọn video và mô hình Whisper để nhận diện giọng nói và làm phụ đề."],
      }[id] || ["Chọn giọng " + current.name, "Dùng giọng này cho lần tạo phim mới. Bạn có thể đổi lại trong Tuỳ chỉnh."];
      $("Go").textContent = action;
      $("Hint").textContent = hint;
    }
  }

  function displayJob(update) {
    job = update;
    clearTimeout(timer);
    const name = projects.get(job.project)?.item.name || "Công cụ GitHub";
    const text = name + " · " + job.message;
    if (job.status === "failed") {
      status("");
      error(text);
    } else {
      status(text, running() ? job.progress ?? 0 : undefined, job);
    }
    controls();
    if (running()) timer = setTimeout(poll, 2100);
  }
  async function poll() {
    if (!running() || refreshing) return;
    const id = job.id;
    try {
      const update = await api("/jobs/" + encodeURIComponent(id));
      if (refreshing || job?.id !== id) return;
      displayJob(update);
      if (job.status === "completed") await refresh(true);
    } catch {
      if (refreshing || job?.id !== id) return;
      error("Mất kết nối. Bấm Kiểm tra lại để xem tiến độ. NovaCut sẽ không tự gửi lại yêu cầu.");
    }
  }

  async function refresh(keepResult = false) {
    if (refreshing || pending) return;
    clearTimeout(timer);
    refreshing = true;
    controls();
    error("");
    try {
      const result = await api("");
      data = result;
      menu();
      $("Body").hidden = !projects.size;
      if (!projects.size) throw new Error("Chưa có danh sách công cụ.");
      const initial = projects.has(current?.id) ? current.id : projects.has(data.job?.project) ?
        data.job.project : projects.keys().next().value;
      choose(initial);
      if (data.job && (!keepResult || data.job.status === "running")) displayJob(data.job);
      else if (!data.job && running()) { job = null; status(""); }
      if (keepResult && voices.includes(job?.project)) notify("voices", {});
    } catch (err) {
      $("Summary").textContent = "Chưa kiểm tra được các công cụ";
      error(err.message || "Hãy kiểm tra kết nối với NovaCut.");
    } finally {
      refreshing = false;
      controls();
    }
  }

  async function perform(action, message) {
    if (pending || refreshing || running()) return;
    pending = true;
    status(message, 0);
    controls();
    try { return await action(); }
    catch (err) {
      status("");
      error(err.message || "Hãy kiểm tra lại kết nối.");
    } finally {
      pending = false;
      controls();
    }
  }

  async function setup(action, all = false) {
    if (pending || refreshing || running()) return;
    if (action === "install-turbo" && (current?.id !== "vieneu" || !current.can_install_turbo)) return;
    const name = all ? "tất cả dự án chưa tải" : current.name;
    const question = {
      source: "Tải mã nguồn của " + name + " về máy? Cần Internet và có thể tốn nhiều dung lượng. Mã nguồn không tự chạy.",
      install: "Tải và cài " + name + " trên máy này? Quá trình cài đặt có thể cần thêm dung lượng và tải các thư viện đi kèm.",
      "install-turbo": "Tải và cài riêng VieNeu v3 Turbo cùng bộ giải mã MOSS để đọc tiếng Việt trong Podcast? Gói tùy chọn này cần Internet và dung lượng trống trên ổ đĩa. NovaCut sẽ giữ nguyên bản Nano nếu đã cài.",
      start: "Khởi động " + name + " trên máy này?",
    }[action];
    if (!confirm(question)) return;
    const id = all ? "all" : current.id;
    const accepted = await perform(async () => {
      const task = await api("/setup/" + id, {action});
      displayJob(task);
      return task;
    }, "Đang gửi yêu cầu…");
    if (accepted?.status === "completed") await refresh(true);
  }
  $("Source").onclick = () => setup("source");
  $("Install").onclick = () => setup("install");
  $("InstallTurbo").onclick = () => setup("install-turbo");
  $("Start").onclick = () => setup("start");
  $("All").onclick = () => setup("source", true);
  $("Choose").onchange = () => choose($("Choose").value);
  $("Refresh").onclick = () => refresh();
  $("Close").onclick = () => dialog.close();
  dialog.addEventListener("keydown", e => e.stopPropagation());
  async function openDialog(project) {
    if (!dialog.open) dialog.showModal();
    const idea = plan("Idea").value.trim();
    for (const field of ["Prompt", "Topic"]) {
      if (!$(field).value || $(field).value === $(field).dataset.seed) {
        const seed = idea.slice(0, field === "Prompt" ? 4000 : 2000);
        $(field).value = $(field).dataset.seed = seed;
      }
    }
    const ratio = plan("Ratio").value;
    if (["9:16", "16:9", "1:1"].includes(ratio)) $("Ratio").value = $("Aspect").value = ratio;
    await refresh();
    if (project && dialog.open) choose(project);
  }
  $("Open").onclick = () => openDialog();
  document.getElementById("listenSetupVoices").onclick = () => openDialog("vieneu");

  $("Go").onclick = () => {
    const id = current.id;
    dialog.close();
    if (voices.includes(id)) return notify("voices", {voice: id});
    const whisper = id === "whisper";
    document.querySelector(whisper ? '[data-ws="translator"]' : '[data-ws="editor"]').click();
    const control = document.getElementById(whisper ? "whisperModelSelect" : "ptJumpcutBtn");
    control.scrollIntoView({block: "center"});
    control.focus({preventScroll: true});
  };

  function submit(name, action, message) {
    $(name).onsubmit = event => {
      event.preventDefault();
      if (!current || form[current.id] !== name || $("Actions").hidden) return;
      return perform(action, message);
    };
  }
  submit("Ollama", async () => {
    const model = $("Model").value;
    if (!data.models.includes(model)) throw new Error("Chọn mô hình đã cài trên máy.");
    await api("/ollama/model", {model});
    data.selected_model = model;
    notify("providers", {provider: "ollama"});
    status("Đã chọn Ollama · " + model + ". Trở lại Từ ý tưởng để viết kịch bản.");
  }, "Đang lưu mô hình…");

  submit("Money", async () => {
    const idea = $("Topic").value.trim(), ratio = $("Aspect").value;
    if (!idea) throw new Error("Hãy nhập chủ đề video.");
    if (!confirm("Gửi chủ đề cho MoneyPrinterTurbo để tạo một video " + ratio +
        "? Các dịch vụ bạn đã cấu hình có thể tính phí.")) return status("");
    displayJob(await api("/video/moneyprinter", {idea, ratio}));
  }, "Đang gửi chủ đề…");
  submit("Remotion", async () => {
    const plan_id = $("Plan").value;
    if (!plan_id) throw new Error("Hãy chọn một kịch bản đã hoàn tất.");
    displayJob(await api("/video/remotion", {plan_id}));
  }, "Đang gửi kịch bản…");

  async function imageRequest(id, body) {
    const result = await api("/images/" + id, body, 900000);
    status("Đã lưu ảnh " + (result.width && result.height ? result.width + " × " + result.height : "") + " vào Kho tệp.", undefined, result, true);
  }
  submit("Comfy", async () => {
    const prompt = $("Prompt").value.trim(), checkpoint = $("Checkpoint").value;
    if (!prompt || !checkpoint) throw new Error("Nhập mô tả và chọn mô hình ảnh.");
    const input = new FormData();
    input.set("prompt", prompt);
    input.set("checkpoint", checkpoint);
    input.set("ratio", $("Ratio").value);
    await imageRequest("comfyui", input);
  }, "Đang tạo ảnh…");

  const canvas = $("MaskCanvas");
  let picture, painted = false, pointer = null, objectURL = "";
  function paintControls() {
    const active = current?.id === "iopaint";
    const upload = active && $("Method").value === "mask";
    $("BrushTools").hidden = !active || upload || !picture;
    $("MaskField").hidden = !upload;
    $("Mask").required = upload;
  }
  function validateFile(file) {
    if (!file || !["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 20 * 1024 * 1024) {
      throw new Error("Chọn một ảnh JPG, PNG hoặc WebP tối đa 20 MB.");
    }
  }
  $("File").onchange = async () => {
    const file = $("File").files[0];
    picture = null;
    painted = false;
    if (objectURL) URL.revokeObjectURL(objectURL);
    canvas.style.backgroundImage = "";
    paintControls();
    if (!file) return;
    try {
      validateFile(file);
      const image = new Image();
      image.src = objectURL = URL.createObjectURL(file);
      await image.decode();
      if (file !== $("File").files[0]) return;
      if (image.naturalWidth * image.naturalHeight > 16000000) throw new Error("Ảnh vượt quá 16 megapixel.");
      picture = file;
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      canvas.style.backgroundImage = 'url("' + objectURL + '")';
      paintControls();
      error("");
    } catch (err) {
      if (file === $("File").files[0]) error(err.message || "Không đọc được ảnh.");
    }
  };
  $("Method").onchange = paintControls;
  $("Erase").onclick = () => {
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    painted = false;
  };
  function paint(event) {
    const bounds = canvas.getBoundingClientRect(), ctx = canvas.getContext("2d");
    const x = (event.clientX - bounds.left) * canvas.width / bounds.width;
    const y = (event.clientY - bounds.top) * canvas.height / bounds.height;
    const diameter = Number($("Brush").value) * Math.min(canvas.width, canvas.height) / 100;
    ctx.lineWidth = diameter;
    ctx.strokeStyle = ctx.fillStyle = "white";
    ctx.lineCap = "round";
    ctx.beginPath();
    if (pointer) {
      ctx.moveTo(pointer.x, pointer.y);
      ctx.lineTo(x, y);
      ctx.stroke();
    } else {
      ctx.arc(x, y, diameter / 2, 0, Math.PI * 2);
      ctx.fill();
    }
    pointer = {id: event.pointerId, x, y};
    painted = true;
  }
  canvas.onpointerdown = e => {
    if (pending || pointer || e.button !== 0) return;
    canvas.setPointerCapture(e.pointerId);
    paint(e);
  };
  canvas.onpointermove = e => { if (pointer?.id === e.pointerId) paint(e); };
  canvas.onlostpointercapture = () => { pointer = null; };

  submit("Image", async () => {
    const input = new FormData(), id = current.id;
    if (!picture) throw new Error("Chọn ảnh gốc và đợi ảnh tải xong.");
    input.set("image", picture);
    if (id === "upscayl") {
      const scale = Number($("Scale").value);
      if (canvas.width * canvas.height * scale * scale > 40000000) {
        throw new Error("Ảnh kết quả vượt quá 40 megapixel. Giảm độ phóng đại hoặc chọn ảnh nhỏ hơn.");
      }
      input.set("scale", String(scale));
    } else if ($("Method").value === "mask") {
      const mask = $("Mask").files[0];
      validateFile(mask);
      input.set("mask", mask);
    } else {
      if (!painted) throw new Error("Tô vùng cần xóa trên ảnh hoặc chọn ảnh mặt nạ.");
      const mask = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
      if (!mask) throw new Error("Không tạo được mặt nạ từ vùng đã tô.");
      input.set("mask", mask, "mask.png");
    }
    await imageRequest(id, input);
  }, "Đang xử lý ảnh…");
})();
