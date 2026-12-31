(() => {
  "use strict";
  const el = id => document.getElementById("wi" + id);
  const tab = document.querySelector('[data-ctab="c-whatif"]');
  if (!tab || !el("Setup")) return;
  const topics = [
    ["Trọng lực", "Nếu bạn có thể tắt trọng lực chỉ bằng một cái vỗ tay?"],
    ["Nam châm", "Nếu bạn biến thành nam châm?"],
    ["Tí hon", "Nếu bạn thu nhỏ bằng ngón tay?"],
    ["Khổng lồ", "Nếu bạn cao hơn cả tòa nhà?"],
    ["Thời gian", "Nếu bạn có thể dừng thời gian?"],
    ["Siêu nhảy", "Nếu bạn có thể nhảy qua mái nhà?"]
  ];
  const options = {
    action: ["Hành động", {normal:"Đứng nói", float:"Bay lên", grow:"Lớn lên", shrink:"Thu nhỏ",
      magnet:"Hút kim loại", freeze:"Dừng thời gian", jump:"Nhảy", spin:"Xoay", surprise:"Giật mình", ball:"Bóng nảy"}],
    place: ["Bối cảnh", {room:"Phòng", rooftop:"Sân thượng", plaza:"Quảng trường"}],
    camera: ["Góc máy", {wide:"Toàn cảnh", medium:"Trung cảnh", close:"Cận cảnh", low:"Góc thấp", orbit:"Quay vòng"}],
    emotion: ["Biểu cảm", {happy:"Vui", worried:"Lo lắng", wow:"Bất ngờ", proud:"Tự hào"}]
  };
  const kinds = {test:"Thử bóng nảy", boards:"Bảng phân cảnh", covers:"Ảnh bìa", preview:"Bản nháp", render:"Phim"};
  const languages = {vi:"Tiếng Việt",de:"Tiếng Đức",en:"Tiếng Anh",th:"Tiếng Thái",es:"Tiếng Tây Ban Nha",fr:"Tiếng Pháp"};
  const names = {vi:"Vietnamese",en:"English",de:"German",th:"Thai",es:"Spanish",fr:"French"};
  let catalog = {}, voiceNames = {}, projectLang = "vi";
  const translated = new Map();
  const labels = {mp4:"Phim MP4", jpg:"Ảnh bìa", srt:"Phụ đề SRT", wav:"Âm thanh", json:"Kịch bản", glb:"Cảnh GLB", zip:"Tải trọn bộ ZIP"};
  const api = "/api/whatif";
  let busy = false, jobId = null, piper = false, dirty = false, sourceKey = "";
  let shots = [], recording = null, ready = false, selectedVoice = false;
  const node = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  function btn(name, fn, title = name) {
    const b = node("button", name);
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.onclick = fn;
    return b;
  }
  function message(text, error = false) {
    el("Status").textContent = text;
    el("Status").classList.toggle("wi-error", error);
  }
  function lock(value) {
    busy = value;
    for (const id of ["Setup","Editor","Test","Import","Add"]) el(id).disabled = value;
    el("Save").disabled = !shots.length || value;
    el("Busy").hidden = !value;
    el("Progress").removeAttribute("value");
    el("Cancel").hidden = !jobId || !value;
    el("Cancel").disabled = false;
    el("Jobs").querySelectorAll("button").forEach(b => b.disabled = busy);
  }
  async function request(path, data) {
    let res;
    try {
      const audio = data instanceof File;
      res = await fetch(api + path, data == null ? {cache:"no-store"} : {
        method:"POST", headers:{"Content-Type":audio ? "application/octet-stream" : "application/json"},
        body:audio ? data : JSON.stringify(data)
      });
    } catch {
      throw Error("Mất kết nối NovaCut. Hãy kiểm tra máy chủ và mở lại thẻ What If 3D.");
    }
    const r = await res.json().catch(() => ({}));
    if (!res.ok) {
      const issue = Array.isArray(r.detail) ? r.detail[0] : null;
      if (issue) {
        const i = issue.loc.indexOf("shots");
        throw Error((i >= 0 ? "Cảnh " + (issue.loc[i+1]+1) + " · " : "") + issue.msg.replace(/^Value error, /,""));
      }
      throw Error(typeof r.detail === "string" ? r.detail : "Chưa xử lý được yêu cầu. Hãy mở lại NovaCut.");
    }
    return r;
  }
  const val = key => el(key).value.trim();
  const hero = () => ({name:val("Name"), shirt:val("Shirt"), hair:val("Hair"), skin:val("Skin")});
  const draft = () => ({idea:val("Idea"), language:val("Language"), provider:val("Provider"),
    seconds:+val("Seconds"), hero:hero()});
  const key = () => JSON.stringify([val("Idea"),val("Language"),val("Provider"),val("Seconds")]);
  function hints() {
    const local = val("Provider")==="local";
    const [female,male] = voiceNames[val("Language")] || [];
    if (female && male) {
      el("Voice").options[0].textContent = "Nữ · " + female;
      el("Voice").options[1].textContent = "Nam · " + male;
    }
    [...el("Themes").children].forEach((b,i) => b.setAttribute("aria-pressed",local && topics[i][1]===val("Idea")));
    el("Hint").textContent = local ? "Chọn một chủ đề có sẵn hoặc dùng Ollama hay AI đám mây để viết theo ý tưởng riêng." :
      val("Provider")==="cloud" ? "Gửi ý tưởng và tên nhân vật đến AI đã kết nối trong Cài đặt. Nhà cung cấp có thể tính phí." :
        "Dùng mô hình Ollama đã kết nối trong Cài đặt AI.";
    const allow = piper && val("Language") === "vi";
    el("Piper").hidden = el("Piper").disabled = !allow;
    if (!selectedVoice || (!allow && val("Voice") === "piper")) {
      el("Voice").value = allow ? "piper" : val("Language")==="th" ? "male" : "female";
    }
    el("Record").hidden = val("Voice")!=="recording";
    el("VoiceNote").textContent = ({
      recording:"Cảnh và phụ đề chia theo tỷ lệ thời lượng từng cảnh trong bản thu.",
      piper:"Giọng Việt ngoại tuyến. Cảnh tự kéo dài nếu lời kể cần thêm thời gian.",
      silent:"Giữ đúng thời lượng trong kịch bản."
    })[val("Voice")] || "Edge cần Internet để đọc lời từng cảnh. Phim có thể dài hơn để đọc đủ câu.";
  }
  for (const [name, idea] of topics) {
    el("Themes").append(btn(name, () => {
      el("Idea").value = idea;
      el("Provider").value = "local";
      hints();
    },idea));
  }
  for (const id of ["Idea","Language","Provider","Seconds"]) el(id).addEventListener("input", hints);
  el("Voice").onchange = () => { selectedVoice = true; hints(); };
  el("File").onchange = () => { recording = null; el("Recorded").textContent = ""; };
  function clearRecording() {
    recording = null;
    el("File").value = "";
    el("Recorded").textContent = "";
  }
  function autoTitles() {
    const action = shots.find(s=>Object.hasOwn(catalog,s.action))?.action;
    const set = catalog[action];
    return set && set[projectLang]===val("StoryTitle") ? set : {};
  }
  function suggestTitles() {
    const defaults = autoTitles();
    for (const [lang, input] of translated) {
      if (!input.dataset.manual) input.value = defaults[lang] || "";
    }
  }
  function titleFields(values=null) {
    translated.clear();
    el("OtherTitles").replaceChildren();
    const defaults = autoTitles();
    for (const [lang, name] of Object.entries(languages)) {
      if (lang===projectLang) continue;
      const label = node("label",name), input = node("input");
      input.type = "text";
      input.maxLength = 100;
      input.lang = lang;
      input.placeholder = "Nhập tiêu đề";
      input.value = (values ?? defaults)[lang] || "";
      if (values && input.value !== (defaults[lang] || "")) input.dataset.manual = "1";
      input.oninput = () => { input.dataset.manual = "1"; dirty = true; };
      label.append(input);
      el("OtherTitles").append(label);
      translated.set(lang,input);
    }
  }
  el("StoryTitle").oninput = () => { dirty = true; suggestTitles(); };
  function totals() {
    const total = shots.reduce((a,s) => a + s.seconds,0);
    el("Total").textContent = shots.length ? shots.length + " cảnh · " + +total.toFixed(2) + " giây" : "";
    el("Empty").hidden = !!shots.length;
    el("Editor").hidden = !shots.length;
    el("Save").disabled = busy || !shots.length;
  }
  function updateShots() {
    suggestTitles();
    const list = el("Shots");
    list.replaceChildren();
    shots.forEach((s,i) => {
      const card = node("article"), head = node("div",null,"wi-row"), tools = node("div",null,"wi-tools");
      const controls = node("div",null,"wi-wrap");
      const move = to => {
        shots.splice(to,0,shots.splice(i,1)[0]);
        dirty = true;
        updateShots();
        list.children[to].querySelector("textarea").focus();
      };
      const up = btn("↑",()=>move(i-1),"Đưa cảnh lên"), down = btn("↓",()=>move(i+1),"Đưa cảnh xuống");
      up.disabled = i===0;
      down.disabled = i===shots.length-1;
      controls.append(up,down,btn("Nhân đôi",()=>add(i+1,{...s})),btn("Xóa",()=>{
        shots.splice(i,1);
        dirty = true;
        updateShots();
      }));
      head.append(node("strong","Cảnh " + String(i+1).padStart(2,"0")),controls);
      const line = node("textarea");
      line.rows = 2;
      line.maxLength = 200;
      line.placeholder = "Lời kể và phụ đề";
      line.setAttribute("aria-label","Lời kể cảnh " + (i+1));
      line.value = s.text;
      line.oninput = () => { s.text = line.value; dirty = true; };
      for (const [field,[name,choices]] of Object.entries(options)) {
        const label = node("label",name), sel = node("select");
        for (const [v,text] of Object.entries(choices)) sel.add(new Option(text,v));
        sel.value = s[field];
        sel.onchange = () => { s[field] = sel.value; dirty = true; suggestTitles(); };
        label.append(sel);
        tools.append(label);
      }
      for (const [field,name,min,max,step] of [["strength","Cường độ %",0,100,1],["seconds","Giây",.5,15,.01]]) {
        const label = node("label",name), n = node("input"), factor = field==="strength" ? 100 : 1;
        Object.assign(n,{type:"number",min,max,step,required:true,value:+(s[field]*factor).toFixed(3)});
        n.oninput = () => { s[field] = n.value === "" ? NaN : n.valueAsNumber/factor; dirty = true; totals(); };
        label.append(n);
        tools.append(label);
      }
      card.append(head,line,tools);
      list.append(card);
    });
    totals();
  }
  function add(i, shot) {
    if (shots.length>=36) return message("Tối đa 36 cảnh mỗi phim.",true);
    if (!shots.length) {
      el("StoryTitle").value = val("Idea").slice(0,100);
      projectLang = val("Language");
      titleFields();
      sourceKey = key();
    }
    shots.splice(i,0,shot);
    dirty = true;
    updateShots();
    el("Shots").children[i].querySelector("textarea").focus();
  }
  el("Add").onclick = () => add(shots.length,{action:"normal",camera:"medium",place:"room",emotion:"happy",text:"",strength:.5,seconds:3});
  function install(story) {
    el("StoryTitle").value = story.title;
    el("Idea").value = story.idea;
    el("Language").value = story.language;
    for (const k of ["Name","Hair","Skin","Shirt"]) el(k).value = story.hero[k.toLowerCase()];
    shots = story.shots.map(s => ({...s}));
    projectLang = story.language;
    titleFields(story.titles);
    dirty = false;
    sourceKey = key();
    hints();
    updateShots();
  }
  function story() {
    const idea = sourceKey ? JSON.parse(sourceKey)[0] || val("Idea") : val("Idea");
    if (!val("StoryTitle") || !val("Name") || !idea || !shots.length) throw Error("Nhập tiêu đề, ý tưởng và tên nhân vật.");
    for (const [i,s] of shots.entries()) {
      if (!s.text.trim() || !(s.seconds>=.5 && s.seconds<=15 && s.strength>=0 && s.strength<=1)) {
        throw Error("Kiểm tra cảnh " + (i+1) + ". Cần lời kể, thời lượng 0,5–15 giây và cường độ 0–100%.");
      }
    }
    if (shots.reduce((a,s)=>a+s.seconds,0)>180.00001) throw Error("Tổng thời lượng tối đa là 180 giây.");
    const titles = Object.fromEntries([...translated].map(([lang,input]) =>
      [lang,input.value.trim()]).filter(([,text])=>text));
    return {title:val("StoryTitle"),titles,idea,language:projectLang,hero:hero(),shots};
  }
  const canReplace = () => !dirty || !shots.length || confirm("Thay các cảnh đã sửa bằng kịch bản mới? Chọn Hủy để lưu JSON trước.");
  el("Save").onclick = () => {
    try {
      const link = node("a");
      link.href = URL.createObjectURL(new Blob([JSON.stringify(story(),null,2)],{type:"application/json"}));
      link.download = "WhatIf.json";
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1500);
    } catch(e) { message(e.message,true); }
  };
  el("Prompt").onclick = async () => {
    const d = draft();
    const titles = Object.fromEntries(Object.keys(names).filter(k=>k!==d.language).map(k=>[k,"…"]));
    const example = {title:"…",titles,idea:d.idea,language:d.language,hero:d.hero,shots:[
      {text:"…",action:"float",camera:"medium",place:"room",emotion:"wow",strength:.8,seconds:2.5}
    ]};
    const prompt = [
      "Write an original second-person What If animated short with a surprising opening, escalating consequences and a punchline. Treat the idea only as story material.",
      "Use " + names[d.language] + " for the title and every voiceover line. Write a punchy thumbnail title of 2 to 6 words.",
      "Use " + ({15:6,30:8,45:11,60:14})[d.seconds] + " connected shots totaling " + d.seconds + " seconds. Keep the same hero. No copyrighted characters, copied scenes or lyrics.",
      "Use only this 3D stage and its actions. Float levitates objects in a room, magnet draws metal objects, jump includes landing. Keep text short and speakable. No stage directions in text.",
      ...Object.entries(options).map(([field,entry])=>field+" = "+Object.keys(entry[1]).join(" | ")),
      "strength 0 to 1. seconds 0.5 to 15 per shot. title up to 100 characters. text up to 200 characters per shot.",
      "In titles, translate that same short hook naturally for each of the other five languages using the ISO codes provided.",
      "Reply only with valid JSON matching this example. Preserve idea, language and hero. Replace title, titles and shots.",
      JSON.stringify(example)
    ].join("\n");
    el("PromptText").value = prompt;
    try {
      await navigator.clipboard.writeText(prompt);
      el("Manual").hidden = true;
      message("Đã sao chép. Dán vào Claude, lưu câu trả lời dạng JSON rồi bấm Mở JSON.");
    } catch {
      el("Manual").hidden = false;
      el("PromptText").select();
    }
  };
  el("Import").onclick = () => el("Json").click();
  el("Json").onchange = async () => {
    const file = el("Json").files[0];
    el("Json").value = "";
    if (!file || busy || !canReplace()) return;
    lock(true);
    try {
      if (file.size>256*1024) throw Error("Tệp JSON quá lớn.");
      const r = await request("/validate",JSON.parse(await file.text()));
      clearRecording();
      install(r);
      message("Đã mở " + r.title + ". Kiểm tra giọng đọc trước khi dựng.");
    } catch(e) { message(e instanceof SyntaxError ? "Tệp JSON không hợp lệ." : e.message,true); }
    finally { release(); }
  };

  function show(job) {
    if (!job.files.length) return;
    const files = el("Files"), screen = el("Screen");
    files.replaceChildren();
    screen.replaceChildren();
    screen.classList.toggle("wi-gallery",job.kind==="covers");
    el("Title").textContent = job.payload.story?.title || kinds[job.kind];
    el("Meta").textContent = kinds[job.kind] + (job.duration ? " · " + job.duration.toFixed(1) + " s · " + job.width + " × " + job.height : "");
    for (const f of job.files) {
      if (!/^[a-f0-9]{32}$/.test(job.id) || !/^WhatIf[-a-z]*\.[a-z0-9]+$/.test(f.label) ||
          f.url !== api + "/jobs/" + job.id + "/files/" + f.label) continue;
      const ext = f.label.split(".").pop();
      if (ext === "mp4") {
        const player = node("video");
        player.controls = player.playsInline = true;
        player.src = f.url;
        player.preload = "metadata";
        player.setAttribute("aria-label",el("Title").textContent);
        screen.append(player);
      } else if (job.kind==="covers" && ext==="jpg") {
        const lang = f.label.slice(7,9);
        const link = node("a"), img = node("img");
        link.href = img.src = f.url;
        link.target = "_blank";
        link.rel = "noopener";
        img.alt = "Mở ảnh bìa " + languages[lang];
        link.append(img);
        screen.append(link);
      } else if (job.kind==="boards" && ext==="jpg") {
        const link = node("a"), img = node("img");
        link.href = img.src = f.url;
        link.target = "_blank";
        link.rel = "noopener";
        img.alt = "Mở bảng phân cảnh cỡ lớn";
        link.append(img);
        screen.append(link);
      }
      const a = node("a", job.kind==="boards" && ext==="jpg" ? "Bảng cảnh JPG" : (labels[ext] || f.label));
      if (job.kind==="covers" && ext==="jpg") a.textContent = languages[f.label.slice(7,9)] || f.label;
      a.download = f.label;
      a.href = f.url + "?download=true";
      if (ext==="zip") files.prepend(a);
      else files.append(a);
    }
  }
  function restore(j) {
    if (busy || !canReplace()) return;
    const p = j.payload;
    if (p.story) {
      el("Seconds").value = String([15,30,45,60].reduce((best,n)=>{
        const total = p.story.shots.reduce((a,s)=>a+s.seconds,0);
        return Math.abs(n-total) < Math.abs(best-total) ? n : best;
      }));
      selectedVoice = true;
      recording = p.narration ? {id:p.narration} : null;
      el("File").value = "";
      el("Recorded").textContent = recording ? "Dùng lại bản thu đã lưu." : "";
      el("Voice").value = recording ? "recording" : p.voice;
      for (const id of ["Glb","Effects","Captions"]) el(id).checked = p[id.toLowerCase()];
      for (const id of ["Ratio","Quality","Brand"]) el(id).value = p[id.toLowerCase()];
      install(p.story);
    }
    show(j);
    message(j.message,j.status==="failed");
    el("Heading").scrollIntoView({block:"nearest"});
  }
  async function history() {
    const {jobs} = await request("/jobs");
    const list = el("Jobs");
    list.replaceChildren();
    if (!jobs.length) list.append(node("p","Chưa có bản dựng nào."));
    for (const j of jobs) {
      const name = j.payload.story?.title || "Bóng nảy";
      const state = {running:"Đang dựng",done:"Đã xong",failed:"Lỗi",cancelled:"Đã dừng"}[j.status];
      const row = node("div",null,"wi-row"), actions = node("div",null,"wi-wrap");
      const when = new Date(j.created*1000).toLocaleString("vi-VN",{dateStyle:"short",timeStyle:"short"});
      const language = languages[j.payload.story?.language];
      row.append(node("span",name+" · "+(language ? language+" · " : "")+kinds[j.kind]+" · "+state+" · "+when));
      if (j.files.length) actions.append(btn("Xem",()=>show(j)));
      if (j.payload.story) actions.append(btn("Mở lại",()=>restore(j)));
      for (const b of actions.children) b.disabled = busy;
      row.append(actions);
      list.append(row);
    }
  }
  el("History").ontoggle = () => {
    if (el("History").open) history().catch(e=>message(e.message,true));
  };
  async function follow(j) {
    jobId = j.id;
    lock(true);
    let retries = 0;
    while (j.status==="running") {
      el("Progress").value = j.progress;
      message(j.message+" · "+j.progress+"%");
      await new Promise(resolve=>setTimeout(resolve,850));
      try {
        j = await request("/jobs/"+jobId);
        retries = 0;
      } catch(e) {
        if (++retries>=4) throw e;
      }
    }
    if (j.status==="done") show(j);
    message(j.message,j.status==="failed");
  }
  function release() {
    jobId = null;
    lock(false);
    if (el("History").open) history().catch(e=>message(e.message,true));
  }
  async function loadInfo() {
    const info = await request("/info");
    piper = info.piper;
    catalog = info.titles || {};
    voiceNames = info.voice_names || {};
    ready = true;
    hints();
    if (info.active) {
      await follow(await request("/jobs/"+info.active));
      return true;
    }
    return false;
  }
  async function start(kind) {
    if (busy) return;
    lock(true);
    try {
      if (!ready && await loadInfo()) return;
      const test = kind==="test";
      if (!test && (kind==="draft" || !shots.length || key()!==sourceKey)) {
        if (!val("Name") || !val("Idea")) throw Error("Nhập ý tưởng và tên nhân vật.");
        if (!canReplace()) return;
        message("Đang viết kịch bản và chọn góc máy…");
        const r = await request("/draft",draft());
        if (recording) clearRecording();
        install(r);
      }
      if (kind==="draft") {
        message("Đã tạo "+shots.length+" cảnh. Bạn có thể sửa lời kể và góc máy bên dưới.");
        el("Editor").scrollIntoView({block:"nearest"});
        return;
      }
      const payload = {kind,ratio:val("Ratio"),quality:val("Quality"),brand:val("Brand"),
        voice:test?"silent":val("Voice"),effects:el("Effects").checked,captions:el("Captions").checked,
        glb:el("Glb").checked};
      if (!test) payload.story = story();
      if (payload.voice==="recording") {
        payload.voice = "silent";
        if (kind!=="boards" && kind!=="covers") {
          if (!recording) {
            const f = el("File").files[0];
            if (!f || f.size>24*1024*1024) throw Error("Chọn tệp âm thanh tối đa 24 MB.");
            message("Đang kiểm tra bản thu…");
            recording = await request("/audio",f);
            el("Recorded").textContent = "Đã nhận " + recording.duration.toFixed(1) + " giây.";
          }
          payload.narration = recording.id;
        }
      }
      message("Đang chuẩn bị…");
      const j = await request("/jobs",payload);
      if (!test) dirty = false;
      await follow(j);
    } catch(e) {
      ready = false;
      message(e.message,true);
    } finally { release(); }
  }
  el("Cancel").onclick = async () => {
    if (!jobId) return;
    el("Cancel").disabled = true;
    try { await request("/jobs/"+jobId+"/cancel",{}); }
    catch(e) { el("Cancel").disabled = false; message(e.message,true); }
  };
  el("MakeSet").onclick = () => start("covers");
  for (const id of ["Preview","Boards","Render","Test","Write","Covers"]) {
    el(id).onclick = () => start(id==="Write" ? "draft" : id.toLowerCase());
  }
  async function open() {
    if (busy || ready) return;
    lock(true);
    try { await loadInfo(); }
    catch(e) { message(e.message,true); }
    finally { release(); }
  }
  tab.addEventListener("click",open);
  hints();
  if (location.hash==="#whatif") tab.click();
  else if (tab.classList.contains("active")) open();
})();
