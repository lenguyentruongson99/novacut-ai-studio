// Run the real plan and Muse event handlers against an in-memory storyboard API.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const crypto = require("node:crypto").webcrypto;
const read = file => fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8");
const html = read("index.html");
const exportsByName = new Map(), requests = [], transfers = [], confirmations = [];
const webCalls = [];
let storyboard, copied, accept = true;

class Element {
  constructor(tag, attrs = "") {
    this.tagName = tag.toUpperCase();
    this.value = attrs.match(/value="([^"]*)"/)?.[1] || "";
    this.hidden = /\shidden\b/.test(attrs);
    this.checked = /\schecked\b/.test(attrs);
    this.disabled = /\sdisabled\b/.test(attrs);
    const classes = new Set(attrs.match(/class="([^"]*)"/)?.[1].split(" "));
    this.classList = {
      contains: k => classes.has(k), add: k => classes.add(k), remove: k => classes.delete(k),
      toggle: (k, on) => on ? classes.add(k) : classes.delete(k),
    };
  }
  dataset = {};
  children = [];
  listeners = {};
  get options() { return this.children; }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  showModal() { this.open = true; }
  close() { this.open = false; }
  replaceChildren(...items) {
    this.children = items;
    if (this.tagName === "SELECT") this.value = items[0]?.value || "";
  }
  setAttribute(k, v) { this[k] = v; }
  addEventListener(k, f) { (this.listeners[k] ??= []).push(f); }
  dispatchEvent(e) {
    this["on" + e.type]?.(e);
    for (const f of this.listeners[e.type] || []) f(e);
    if (e.bubbles && this.parent) this.parent.dispatchEvent(e);
  }
  click() {
    if (this.disabled) return;
    if (this.tagName === "A") exportsByName.set(this.download, this.href);
    else return this.onclick?.();
  }
  focus() {}
  scrollIntoView() {}
  checkValidity() { return true; }
  reportValidity() { return true; }
}

const dom = new Map();
for (const [, tag, attrs, id] of html.matchAll(/<(\w+)([^<>]*?\sid="([^"]+)"[^<>]*)>/g)) {
  dom.set(id, new Element(tag, attrs));
}
function get(id) {
  assert(dom.has(id), "Missing control #" + id);
  return dom.get(id);
}
const plan = key => get("plan" + key);
for (const id of ["planProvider", "planRatio", "planRenderer", "planVideoRenderer", "planDraftRenderer",
  "museRatio", "museRenderer", "museVeoModel"]) {
  get(id).value = html.split('id="' + id + '"')[1].match(/<option value="([^"]+)"/)[1];
}
get("musePrompts").parent = get("museForm");
const document = Object.assign(new Element("document"), {
  getElementById: get,
  createElement: tag => new Element(tag),
  querySelector: selector => selector === '[data-ctab="c-muse"]' ? {click: () => transfers.push("muse")} : null,
});
document.addEventListener("novacut:storyboard", e => { storyboard = e.detail; });
const records = new Map();
const movieAPI = "/api/creator/muse/auto";
const batchAPI = "/api/creator/muse/batches";
const veoModels = ["veo-3.1-fast-generate-001", "veo-3.1-generate-001"];
const movies = new Map(), timers = new Map();
let latest, loseResponse = false, timerId = 0;
let localVoices = ["system", "vieneu"];
const notes = {
  audience: "Người thích mèo", purpose: "Kể chuyện tìm chuông", hook: "Chuông biến mất!",
  captions: ["<b>Chuông đâu?</b>", "Một cuộc tìm kiếm giữa chợ đêm", "Đi theo chân mèo con nhé!"],
};
function movieResponse(url, init, body) {
  const [, id, action] = url.slice(movieAPI.length).split("/");
  if (init.method === "POST" && !id) {
    latest = body.request_id;
    movies.set(latest, {
      id: latest, status: "planning", total: body.plan.brief.count, title: body.plan.brief.idea,
      base_url: body.renderer === "veo3" ? "veo:" + body.veo_project : body.base_url || "https://example.org/v1",
      model: body.model, ratio: body.plan.brief.ratio, target_seconds: body.plan.brief.target_seconds,
      duration: body.renderer === "veo3" && body.plan.brief.target_seconds ? 6 : body.plan.brief.duration,
      planned: 0, succeeded: 0,
      failed: 0, can_pause: true, voice: body.voice, subtitles: body.subtitles,
      renderer: body.renderer || "muse",
    });
    if (loseResponse) throw new Error("Lost acknowledgement");
  }
  const film = movies.get(id || latest);
  if (!film) return respond({status: "idle", local_voices: localVoices});
  if (action === "pause") Object.assign(film, {status: "paused", can_pause: false, can_resume: true});
  if (action === "resume" || action === "retry") {
    Object.assign(film, {status: "rendering", can_pause: true, can_resume: false, can_retry: false});
  }
  return respond({...film, local_voices: localVoices, recent: [...movies.values()].reverse()});
}
let interrupted = true;
function shot(index, start = "end " + (index - 1), german = false) {
  return {index, title: "Cảnh " + index, start, end: "end " + index, action: "action " + index,
    camera: "zoom", narration: "Lời " + index, prompt: "prompt " + index + "\n" + start,
    ...(german ? index % 2 ?
      {speaker: "female", narration: "Was möchten Sie?", translation: "Bạn muốn dùng gì?"} :
      {speaker: "male", narration: "Einen Kaffee, bitte.", translation: "Cho tôi một cà phê."} : {})};
}
function respond(body, ok = true) {
  return {ok, json: async () => JSON.parse(JSON.stringify(body))};
}
let batch;
function batchResponse(url, body) {
  const action = url.split("/").at(-1);
  if (action === "batches") {
    const total = body.prompts.length * body.copies;
    batch = {id: "b1", renderer: body.renderer, base_url: "veo:" + body.veo_project,
      model: body.model, duration: body.duration, ratio: body.ratio, concurrency: body.concurrency,
      status: "running", created_at: 1, copies: body.copies, total, queued: total, running: 0,
      succeeded: 0, failed: 0, partial: 0, items: [], message: ""};
  } else if (action === "pause") {
    batch.status = "paused";
  } else if (action === "resume") {
    Object.assign(batch, {status: "completed", queued: 0, failed: 1, succeeded: batch.total - 1});
  } else if (action === "retry") {
    Object.assign(batch, {status: "completed", failed: 0, succeeded: batch.total,
      items: [{index: 1, status: "succeeded", prompt: "First", url: batchAPI + "/b1/video/1"}]});
  } else if (action === "assemble") {
    return respond({status: "completed", url: batchAPI + "/b1/film", srt_url: batchAPI + "/b1/assembled.srt"});
  }
  return respond(batch);
}
async function mockFetch(url, init) {
  const body = init.body ? JSON.parse(init.body) : {};
  requests.push({url, method: init.method, body});
  if (url.startsWith(movieAPI)) return movieResponse(url, init, body);
  if (url.startsWith(batchAPI)) return batchResponse(url, body);
  if (url === "/api/creator/muse/config") return respond({veo_project: "demo-project", veo_models: veoModels});
  if (url === "/api/creator/muse/check") return respond({models: veoModels});
  const match = /^\/api\/creator\/plans(?:\/(\w+)(\/next)?)?$/.exec(url);
  assert(match, "Unexpected request to " + url);
  const [, id, next] = match;
  if (!id && init.method === "GET") return respond({
    chunk: 8, providers: ["gemini", "ollama"], plans: [...records.values()].map(r =>
      ({id: r.id, title: r.title, count: r.brief.count, ready: r.shots.length, updated: 100})),
  });
  if (!id) {
    const {brief, provider, continue_from} = body;
    const count = provider === "local" ? brief.count : Math.min(8, brief.count);
    const shots = Array.from({length: count}, (_, i) => shot(i + 1, undefined, brief.german_level));
    if (continue_from) shots[0].start = records.get(continue_from).shots.at(-1).end;
    const record = {id: "p" + records.size, title: "Mèo vàng", revision: 1, brief, provider, shots, continue_from, ...notes};
    records.set(record.id, record);
    return respond(record);
  }
  const record = records.get(id);
  if (init.method === "GET") return respond(record);
  assert.equal(body.revision, record.revision);
  if (next && interrupted) {
    interrupted = false;
    return respond({detail: "Tạm ngừng"}, false);
  }
  let shots;
  if (next) {
    const offset = record.shots.length;
    shots = Array.from({length: Math.min(8, record.brief.count - offset)}, (_, i) =>
      shot(offset + i + 1, undefined, record.brief.german_level));
    record.shots.push(...shots);
    record.captions = ["Cập nhật đến cảnh " + record.shots.length, ...notes.captions.slice(1)];
  } else {
    assert.equal(init.method, "PATCH");
    shots = record.shots.slice(body.index - 1, body.index + 1);
    Object.assign(shots[0], body, {prompt: "updated " + body.end});
    record.hook = "Mở đầu đã sửa";
    record.captions = [body.end, ...notes.captions.slice(1)];
    if (shots[1]) Object.assign(shots[1], {start: body.end, prompt: "updated " + body.end});
  }
  return respond({revision: ++record.revision, shots, captions: record.captions, hook: record.hook});
}

const ctx = vm.createContext({
  window: {NovaWebFilm: {
    open(draft, renderer, tracks) {
      webCalls.push({id: draft.id, revision: draft.revision, count: draft.shots.length, renderer, ...tracks});
    },
    close() { webCalls.push("close"); },
  }},
  document, fetch: mockFetch, confirm: text => { confirmations.push(text); return accept; }, Blob, Event, crypto,
  URL: class extends URL { static createObjectURL(blob) { return blob; } },
  CustomEvent: class { constructor(type, opts) { this.type = type; this.detail = opts.detail; } },
  Option: class { constructor(text, value) { Object.assign(this, {text, value}); } },
  navigator: {clipboard: {writeText: async value => { copied = value; }}},
  MutationObserver: class { observe() {} },
  setTimeout(fn) { timers.set(++timerId, fn); return timerId; }, clearTimeout(id) { timers.delete(id); },
});
const flush = () => new Promise(resolve => setImmediate(resolve));
async function poll() {
  const [id, fn] = [...timers].at(-1);
  timers.delete(id);
  await fn();
  await flush();
}
async function generate(count, duration = 5, provider = "local") {
  Object.assign(plan("Count"), {value: String(count)});
  plan("Duration").value = String(duration);
  plan("Provider").value = provider;
  plan("Form").oninput();
  plan("Form").onsubmit({preventDefault() {}});
  await flush();
}
async function run() {
  for (const file of ["muse.js", "plan.js"]) vm.runInContext(read(file), ctx, {filename: file});
  await flush();
  assert.equal(plan("Provider").value, "local");
  assert.match(plan("Provider").options.at(-1).text, /Ollama/);
  assert.equal(plan("Voice").value, "vi-VN-HoaiMyNeural");
  assert(plan("Subtitles").checked);
  assert.match(plan("VoiceInfo").textContent, /Microsoft Edge/);
  assert(plan("Voice").options.some(o => o.value === "system"));
  assert(plan("Voice").options.some(o => o.value === "vieneu"));
  plan("Voice").value = "vieneu";
  plan("Form").oninput();
  assert.match(plan("VoiceInfo").textContent, /tải mô hình/);
  plan("Voice").value = "vi-VN-HoaiMyNeural";
  assert.equal(plan("History").hidden, true);
  assert.match(plan("Generate").textContent, /6 prompt/);
  plan("Idea").value = "  ";
  await generate(3);
  assert.equal(records.size, 0);
  plan("Example").click();
  assert(plan("Idea").value.trim());
  plan("Audience").value = "  Người thích mèo ";
  plan("Purpose").value = notes.purpose;
  plan("Ratio").value = "16:9";
  await generate(3);
  assert.equal(plan("Result").hidden, false);
  assert.equal(plan("Shots").children.length, 3);
  assert.equal(plan("History").options.length, 2);
  assert.equal(records.get("p0").brief.audience, notes.audience);
  assert.equal(records.get("p0").brief.purpose, notes.purpose);
  assert(!plan("DraftNotes").hidden);
  assert.equal(plan("DraftBrief").children.at(-1).textContent, notes.hook);
  assert.equal(plan("DraftCaptions").children.length, 3);
  assert.equal(plan("DraftCaptions").children[0].children[0].textContent, notes.captions[0]);
  await plan("DraftCaptions").children[2].children[1].click();
  assert.equal(copied, notes.captions[2]);
  plan("End").value = "Chuông bạc";
  plan("End").oninput();
  assert(plan("Muse").disabled && plan("Txt").disabled);
  accept = false;
  plan("Shots").children[1].click();
  assert.equal(plan("End").value, "Chuông bạc");
  accept = true;
  plan("Save").click();
  await flush();
  assert(!("translation" in requests.find(r => r.method === "PATCH").body));
  assert.equal(plan("Muse").disabled, false);
  assert.equal(plan("DraftBrief").children.at(-1).textContent, "Mở đầu đã sửa");
  assert.equal(plan("DraftCaptions").children[0].children[0].textContent, "Chuông bạc");
  plan("Shots").children[1].click();
  assert.equal(plan("Start").textContent, "Chuông bạc");
  assert.match(plan("Prompt").textContent, /Chuông bạc/);
  plan("Story").click();
  assert.equal(storyboard.shots[1].start, storyboard.shots[0].end);
  plan("Continue").click();
  assert(plan("Ratio").disabled);
  assert(plan("Identity").hidden && !plan("Locks").hidden);
  assert.equal(plan("Audience").value, notes.audience);
  plan("Idea").value = "Qua sông";
  await generate(2);
  const followup = requests.find(r => r.body.continue_from);
  assert.equal(followup.body.source_revision, 2);
  assert.equal(plan("Start").textContent, "end 3");

  plan("New").click();
  assert.equal(plan("Audience").value, "");
  assert.equal(plan("Purpose").value, "");
  plan("Idea").value = "Chợ đêm";
  plan("Ratio").value = "3:4";
  await generate(1000, 6);
  assert.equal(plan("Shots").children.length, 10);
  assert.equal(plan("Page").textContent, "1 / 100");
  assert(plan("Story").hidden);
  for (let n = 1; n < 100; ++n) plan("Next").click();
  assert.equal(plan("Page").textContent, "100 / 100");
  assert(plan("Next").disabled);
  plan("Shots").children[9].click();
  assert.match(plan("SceneTitle").textContent, /1000/);
  plan("Txt").click();
  plan("Srt").click();
  const txt = await exportsByName.get("Mèo vàng.txt").text();
  const srt = await exportsByName.get("Mèo vàng.srt").text();
  const lines = txt.split("\n");
  assert.equal(lines.length, 1000);
  assert.equal(lines[0], "prompt 1 end 0");
  assert.equal(lines.at(-1), "prompt 1000 end 999");
  assert.equal(srt.split("-->").length, 1001);
  assert.match(srt, /1000\n01:39:54,000 --> 01:40:00,000\nLời 1000/);
  await plan("CopyAll").click();
  assert.equal(copied, txt);

  get("musePrompts").value = "keep";
  get("museCopies").value = "7";
  accept = false;
  plan("Muse").click();
  assert.equal(get("musePrompts").value, "keep");
  assert.equal(transfers.length, 0);
  accept = true;
  const before = requests.length;
  plan("Muse").click();
  await flush();
  assert.deepEqual(transfers, ["muse"]);
  assert.equal(get("musePrompts").value, txt);
  assert.equal(get("museRatio").value, "3:4");
  assert.equal(get("museCopies").value, "1");
  assert.equal(Number(get("museDuration").value), 6);
  assert.equal(get("museStart").disabled, false);
  assert.equal(requests.length, before, "Transferring prompts must not submit a paid batch");

  plan("New").click();
  plan("Idea").value = "Bến sông";
  await generate(17, 5, "gemini");
  assert.equal(plan("Status").dataset.error, "true");
  assert.equal(plan("Meter").value, 8);
  assert(plan("Muse").disabled && !plan("Resume").hidden);
  plan("New").click();
  plan("History").value = "p3";
  plan("History").onchange();
  await flush();
  await plan("Resume").click();
  await flush();
  assert.equal(plan("Meter").value, 17);
  assert.equal(plan("DraftCaptions").children[0].children[0].textContent, "Cập nhật đến cảnh 17");
  assert.equal(plan("Muse").disabled, false);
  assert.deepEqual(requests.filter(r => r.url.endsWith("/next")).map(r => r.body.revision), [1, 1, 2]);
  assert(requests.every(r => r.url.startsWith("/api/creator/plans") || r.url === movieAPI && r.method === "GET"));

  // A single explicit click launches automatic mode even with a paid
  // writing provider. The manual submit and the transfer above did not.
  plan("Continue").click();
  plan("Idea").value = "  ";
  const count = requests.length;
  plan("Auto").click();
  assert.equal(requests.length, count);
  plan("Idea").value = "Đi tìm chiếc chuông";
  plan("Form").oninput();
  assert.match(plan("Cost").textContent, /17 video × 5 giây/);
  accept = false;
  loseResponse = true;
  plan("Auto").click();
  plan("Auto").click();
  await flush();
  assert.equal(requests.length, count + 1);
  const first = requests.at(-1).body;
  assert.match(first.request_id, /^[a-f0-9]{32}$/);
  assert.equal(first.base_url, "", "Use configured server defaults before opening the Muse tab");
  assert.equal(first.concurrency, 4);
  assert.equal(first.voice, "vi-VN-HoaiMyNeural");
  assert.equal(first.subtitles, true);
  assert(!("renderer" in first) && !("german_level" in first.plan.brief));
  assert(!("voice" in first.plan.brief));
  assert.equal(first.model, "muse-video");
  assert.equal(first.plan.provider, "gemini");
  assert.equal(first.plan.continue_from, "p3");
  assert.equal(first.plan.source_revision, 3);
  assert.equal(first.plan.brief.idea, "Đi tìm chiếc chuông");
  assert(!("copies" in first));
  assert(plan("Auto").disabled);
  assert.match(plan("FilmError").textContent, /Mất kết nối/);
  await poll();
  assert.equal(requests.at(-1).url, movieAPI + "/" + first.request_id);
  assert.equal(requests.at(-1).method, "GET");
  assert(plan("Fields").disabled);
  assert(!plan("FilmPause").hidden);
  const job = movies.get(latest);
  Object.assign(job, {planned: 17, succeeded: 6, status: "rendering", batch_id: "test"});
  await poll();
  assert.equal(plan("RenderedBar").value, 6);
  await plan("FilmPause").click();
  assert(!plan("FilmResume").hidden);
  get("museBase").value = "https://elsewhere.example/v1";
  get("museBase").oninput();
  get("museKey").value = "test-credential";
  const beforeResume = requests.length;
  plan("FilmResume").click();
  assert.equal(requests.length, beforeResume, "Do not send a key to a different Gateway");
  assert.match(plan("FilmError").textContent, /example.org/);
  get("museBase").value = job.base_url;
  get("museBase").oninput();
  get("museKey").value = "test-credential";
  await plan("FilmResume").click();
  assert.deepEqual(requests.at(-1).body, {base_url: job.base_url, api_key: "test-credential"});
  Object.assign(job, {status: "failed", can_pause: false, can_retry: true, failed: 1, succeeded: 16});
  await poll();
  const beforeRetry = requests.length;
  plan("FilmRetry").click();
  assert.equal(requests.length, beforeRetry, "Failed clips need explicit retry confirmation");
  accept = true;
  await plan("FilmRetry").click();
  assert(requests.at(-1).url.endsWith("/retry"));
  Object.assign(job, {status: "assembling", can_pause: false, succeeded: 17, failed: 0, assembly: {progress: 45, message: "Đang lồng tiếng cảnh 8/17"}});
  await poll();
  assert.equal(plan("JoinedBar").value, 45);
  assert.match(plan("FilmMessage").textContent, /lồng tiếng cảnh 8/);
  assert(plan("FilmSrt").hidden && plan("FilmNotes").hidden);
  assert(plan("Download").hidden);
  job.status = "completed";
  Object.assign(job, notes);
  job.assembly.url = "/api/creator/muse/batches/test/assembled.mp4";
  job.assembly.srt_url = "/api/creator/muse/batches/test/assembled.srt";
  await poll();
  assert(!plan("Download").hidden && !plan("Watch").hidden);
  assert.equal(plan("Download").href, job.assembly.url + "?download=true");
  assert(!plan("FilmSrt").hidden);
  assert.equal(plan("FilmSrt").href, job.assembly.srt_url + "?download=true");
  assert(!plan("FilmNotes").hidden);
  assert.equal(plan("FilmCaptions").children.length, 3);
  await plan("FilmCaptions").children[0].children[1].click();
  assert.equal(copied, notes.captions[0]);
  assert(!plan("Auto").disabled);
  // Reloading the page restores the latest film without submitting again.
  const startCalls = () => requests.filter(r => r.url === movieAPI && r.method === "POST").length;
  vm.runInContext(read("plan.js"), ctx);
  await flush();
  assert.equal(startCalls(), 1);
  assert(!plan("Download").hidden);
  loseResponse = false;
  get("museConcurrency").value = "8";
  get("museModel").value = "muse-video-new";
  plan("Voice").value = "system";
  plan("Subtitles").checked = false;
  plan("Form").oninput();
  assert.doesNotMatch(plan("VoiceInfo").textContent, /Microsoft Edge/);
  assert.match(plan("Format").textContent, /Không phụ đề/);
  await plan("Auto").click();
  const second = requests.at(-1).body;
  assert.equal(second.base_url, job.base_url);
  assert.equal(second.api_key, "test-credential");
  assert.equal(second.concurrency, 8);
  assert.equal(second.model, "muse-video-new");
  assert.equal(second.voice, "system");
  assert.equal(second.subtitles, false);
  assert.notEqual(second.request_id, first.request_id);
  assert.equal(startCalls(), 2);
  assert(!plan("Films").hidden);
  await plan("FilmPause").click();
  plan("Films").value = first.request_id;
  await plan("Films").onchange();
  assert.equal(plan("Watch").href, job.assembly.url);
  assert.equal(plan("Film").dataset.status, "completed");
  // A manual resume in Muse Pool must also refresh the film here.
  const later = movies.get(second.request_id);
  Object.assign(later, {status: "rendering", can_pause: true, can_resume: false});
  document.dispatchEvent(new Event("visibilitychange"));
  await flush();
  assert.equal(plan("Film").dataset.status, "rendering");
  Object.assign(later, {status: "failed", can_pause: false, can_resume: true, succeeded: later.total});
  localVoices = [];
  await poll();
  assert.equal(plan("FilmResume").textContent, "Ghép lại phim");
  assert.equal(plan("RejoinVoice").value, "system");
  assert.match(plan("RejoinInfo").textContent, /chưa sẵn sàng/);
  assert(!plan("Rejoin").hidden && !plan("RejoinSubtitles").checked);
  get("museBase").value = "https://other.example/v1";
  get("museBase").oninput();
  get("museKey").value = "different-credential";
  await plan("FilmResume").click();
  assert.deepEqual(requests.at(-1).body, {}, "Joining completed clips requires no Gateway key");
  Object.assign(later, {status: "failed", can_pause: false, can_resume: true});
  await poll();
  plan("RejoinVoice").value = "none";
  plan("RejoinVoice").onchange();
  assert.match(plan("RejoinInfo").textContent, /âm thanh gốc/);
  plan("RejoinSubtitles").checked = true;
  await plan("FilmResume").click();
  assert.deepEqual(requests.at(-1).body, {voice: "none", subtitles: true});
  Object.assign(later, {status: "failed", can_pause: false, can_resume: true, can_change_tracks: false});
  await poll();
  assert(plan("Rejoin").hidden, "A legacy movie without a narration snapshot can only rejoin original clips");
  await plan("FilmResume").click();
  assert.deepEqual(requests.at(-1).body, {});
  Object.assign(later, {status: "failed", succeeded: 0, can_resume: true, message: "Giọng Linh chưa sẵn sàng."});
  await poll();
  assert(plan("Locks").open);
  assert.match(plan("FilmMessage").textContent, /chọn giọng khác/);
  assert.equal(startCalls(), 2);

  // German mode must run directly even if Muse is unreachable or misconfigured.
  plan("New").click();
  get("museBase").value = "invalid";
  get("museBase").oninput();
  get("museKey").value = "must-stay-local";
  plan("Voice").value = "none";
  plan("Subtitles").checked = false;
  for (const level of ["A1", "A2", "B1", "B2", "C1"]) {
    assert(html.includes('<option value="' + level + '">' + level));
    plan("GermanLevel").value = level;
    plan("GermanLevel").onchange();
    assert(plan("Auto").textContent.includes(level));
    assert.equal(plan("Provider").value, "ollama");
  }
  assert.equal(plan("Renderer").value, "local");
  assert(!plan("RendererField").hidden && !plan("Topic").hidden);
  assert(plan("VoiceFields").hidden && plan("Setup").hidden);
  assert.equal(Number(plan("Count").min), 2);
  assert.equal(Number(plan("Duration").min), 4);
  assert.match(plan("VoiceInfo").textContent, /Internet.*Katja.*Conrad/);
  assert.match(plan("Cost").textContent, /2D/);
  plan("Provider").value = "local";
  plan("Provider").onchange();
  assert.equal(Number(plan("Count").max), 6);
  plan("Topic").value = "Gọi món ở quán cà phê";
  plan("Topic").onchange();
  await plan("Auto").click();
  const lesson = requests.at(-1).body;
  assert.equal(lesson.plan.brief.idea, "Gọi món ở quán cà phê");
  assert.equal(lesson.plan.brief.german_level, "C1");
  assert.equal(lesson.plan.provider, "local");
  assert.equal(lesson.voice, "de-dialogue");
  assert.equal(lesson.subtitles, true);
  assert.equal(lesson.renderer, "local");
  assert(!("base_url" in lesson || "api_key" in lesson || "model" in lesson));
  assert(plan("FilmMuse").hidden);
  assert.equal(startCalls(), 3);
  const animated = movies.get(latest);
  await plan("FilmPause").click();
  await plan("FilmResume").click();
  assert.deepEqual(requests.at(-1).body, {});
  Object.assign(animated, {status: "failed", can_pause: false, can_retry: true, failed: 1});
  await poll();
  await plan("FilmRetry").click();
  assert.deepEqual(requests.at(-1).body, {});
  Object.assign(animated, {status: "failed", can_pause: false, can_resume: true, succeeded: animated.total});
  await poll();
  assert(plan("Rejoin").hidden);
  await plan("FilmResume").click();
  assert.deepEqual(requests.at(-1).body, {});
  Object.assign(animated, {status: "completed", can_pause: false, assembly: job.assembly});
  await poll();
  assert(!plan("FilmSrt").hidden);
  assert.match(plan("FilmSrt").textContent, /Đức – Việt/);

  // A bilingual preview preserves each role through edits and exports.
  await generate(2, 8);
  assert.equal(startCalls(), 3, "Preview does not send a film request");
  assert(plan("Muse").hidden && plan("Story").hidden);
  assert(!plan("DraftFilm").hidden && !plan("TranslationField").hidden);
  assert.match(plan("NarrationTitle").textContent, /Katja/);
  plan("Translation").value = "";
  plan("Translation").oninput();
  assert(plan("DraftAuto").disabled && plan("Dialogue").disabled);
  plan("Save").click();
  assert.match(plan("Status").textContent, /phụ đề tiếng Việt/);
  plan("Translation").value = "Anh muốn dùng gì?";
  plan("Translation").oninput();
  plan("Save").click();
  await flush();
  assert.equal(requests.at(-1).body.translation, "Anh muốn dùng gì?");
  plan("Shots").children[1].click();
  assert.match(plan("NarrationTitle").textContent, /Conrad/);
  plan("Dialogue").click();
  plan("Srt").click();
  const dialogue = await exportsByName.get("Mèo vàng.de-vi.txt").text();
  assert.match(dialogue, /Katja .*\nWas möchten Sie\?\nAnh muốn dùng gì\?/);
  assert.match(dialogue, /Conrad .*\nEinen Kaffee, bitte.\nCho tôi một cà phê./);
  assert.match(await exportsByName.get("Mèo vàng.srt").text(), /00:00:08,000\nWas möchten Sie\?\nAnh muốn dùng gì\?/);
  await plan("DraftAuto").click();
  const reviewed = requests.at(-1).body;
  assert.equal(reviewed.revision, 2);
  assert.equal(reviewed.plan_id, [...records.values()].at(-1).id);
  assert.equal(reviewed.plan.brief.german_level, "C1");
  assert.equal(reviewed.voice, "de-dialogue");
  assert.equal(reviewed.renderer, "local");
  assert(!("api_key" in reviewed));
  await plan("FilmPause").click();
  plan("Continue").click();
  assert(plan("GermanLevel").disabled && plan("GermanLevel").value === "C1");
  plan("New").click();
  assert(!plan("GermanLevel").disabled);
  assert.equal(plan("GermanLevel").value, "");
  assert(!plan("VoiceFields").hidden && plan("RendererField").hidden);
  assert.equal(Number(plan("Count").max), 1000);
  assert.equal(Number(plan("Duration").min), 1);

  // Muse is explicitly selected for this film and remains separate from the writer.
  plan("GermanLevel").value = "A1";
  plan("GermanLevel").onchange();
  assert.equal(plan("Provider").value, "local");
  plan("Renderer").value = "muse";
  plan("Form").oninput();
  assert(!plan("Setup").hidden);
  assert.match(plan("Cost").textContent, /hạn mức Muse/);
  get("museBase").value = "https://example.org/v1";
  get("museBase").oninput();
  get("museKey").value = "explicit-test-credential";
  plan("Idea").value = "Hỏi đường";
  await plan("Auto").click();
  const paid = requests.at(-1).body;
  assert.equal(paid.renderer, "muse");
  assert.equal(paid.api_key, "explicit-test-credential");
  assert.equal(paid.plan.brief.german_level, "A1");
  assert.equal(paid.voice, "de-dialogue");
  assert.equal(paid.subtitles, true);
  await plan("FilmPause").click();

  // Veo has shared, session-only settings. Checking never starts a video.
  const muse = key => get("muse" + key);
  const auth = {veo_project: "demo-project", veo_token: "test-oauth-token"};
  plan("New").click();
  assert.equal(plan("VideoRenderer").value, "muse");
  plan("Idea").value = "Chuyến tàu";
  plan("VideoRenderer").value = "veo3";
  plan("Form").oninput();
  await flush();
  assert.match(plan("Cost").textContent, /demo-project.*Veo 3\.1 Fast.*Google Translate/);
  assert.match(plan("VoiceInfo").textContent, /không có âm thanh/);
  assert.equal(Number(plan("Duration").step), 2);
  plan("Setup").click();
  assert(muse("VeoDialog").open);
  assert.equal(muse("VeoProject").value, auth.veo_project);
  assert.equal(muse("VeoModel").value, veoModels[0]);
  muse("VeoToken").value = auth.veo_token;
  muse("VeoModel").value = veoModels[1];
  muse("VeoModel").onchange();
  muse("VeoConcurrency").value = "3";
  muse("VeoConcurrency").oninput();
  const beforeVeo = startCalls();
  await muse("VeoCheck").click();
  assert.deepEqual(requests.at(-1).body, {renderer: "veo3", ...auth});
  assert.match(muse("VeoStatus").textContent, /Chưa kiểm tra quyền/);
  muse("VeoClose").click();
  assert(!muse("VeoDialog").open);
  assert.match(plan("Cost").textContent, /Standard.*3 video/);
  assert(!plan("Cost").textContent.includes(auth.veo_token));
  plan("Duration").value = "5";
  await plan("Auto").click();
  assert.match(plan("FilmError").textContent, /4, 6 hoặc 8/);
  plan("Duration").value = "6";
  plan("Ratio").value = "1:1";
  await plan("Auto").click();
  assert.match(plan("FilmError").textContent, /9:16 hoặc 16:9/);
  plan("Ratio").value = "16:9";
  plan("Voice").value = "vi-VN-HoaiMyNeural";
  accept = false;
  await plan("Auto").click();
  assert.equal(startCalls(), beforeVeo);
  assert.match(confirmations.at(-1), /6 video × 6 giây \(36 giây\).*720p/);
  assert.match(confirmations.at(-1), /Google Translate.*Google Cloud.*tính phí/);
  assert(!confirmations.at(-1).includes(auth.veo_token));
  accept = true;
  await plan("Auto").click();
  const video = requests.at(-1).body;
  assert.equal(video.renderer, "veo3");
  assert.equal(video.model, veoModels[1]);
  assert.equal(video.concurrency, 3);
  assert.equal(video.veo_token, auth.veo_token);
  assert.equal(video.voice, "vi-VN-HoaiMyNeural");
  assert(!("base_url" in video || "api_key" in video));
  assert(!plan("FilmVeo").hidden);
  assert.match(plan("FilmMuse").textContent, /Veo/);
  await plan("FilmPause").click();
  assert.deepEqual(requests.at(-1).body, {});
  muse("VeoProject").value = "another-project";
  muse("VeoProject").oninput();
  assert.equal(muse("VeoToken").value, "");
  const beforeMismatch = requests.length;
  await plan("FilmResume").click();
  assert.equal(requests.length, beforeMismatch);
  assert.match(muse("VeoStatus").textContent, /demo-project/);
  muse("VeoProject").value = auth.veo_project;
  muse("VeoProject").oninput();
  muse("VeoToken").value = auth.veo_token;
  muse("VeoModel").value = veoModels[0];
  muse("VeoClose").click();
  await plan("FilmResume").click();
  assert.match(confirmations.at(-1), /Tiếp tục tạo.*\nVeo 3.1 Standard/);
  assert.deepEqual(requests.at(-1).body, auth);
  const veoMovie = movies.get(latest);
  Object.assign(veoMovie, {status: "failed", can_pause: false, can_retry: true, failed: 2, succeeded: 4});
  await poll();
  accept = false;
  const beforeVeoRetry = requests.length;
  await plan("FilmRetry").click();
  assert.equal(requests.length, beforeVeoRetry);
  assert.match(confirmations.at(-1), /Thử lại.*12 giây/);
  accept = true;
  await plan("FilmRetry").click();
  assert.deepEqual(requests.at(-1).body, auth);
  Object.assign(veoMovie, {status: "failed", can_pause: false, can_resume: true, failed: 0, succeeded: 6});
  await poll();
  const beforeRejoin = confirmations.length;
  await plan("FilmResume").click();
  assert.equal(confirmations.length, beforeRejoin);
  assert.deepEqual(requests.at(-1).body, {});
  Object.assign(veoMovie, {status: "completed", can_pause: false, assembly: job.assembly});
  await poll();

  // An edited German plan keeps its revision and both tracks on Veo.
  plan("History").value = reviewed.plan_id;
  plan("History").onchange();
  await flush();
  plan("DraftRenderer").value = "veo3";
  plan("DraftRenderer").onchange();
  assert(!plan("DraftVeo").hidden);
  assert.match(plan("DraftCost").textContent, /Veo 3\.1 Fast.*Katja.*Conrad/);
  await plan("DraftAuto").click();
  const de = requests.at(-1).body;
  assert.equal(de.plan_id, reviewed.plan_id);
  assert.equal(de.revision, reviewed.revision);
  assert.equal(de.voice, "de-dialogue");
  assert.equal(de.subtitles, true);
  assert.equal(de.renderer, "veo3");
  assert.equal(de.veo_token, auth.veo_token);
  assert(!("api_key" in de || "base_url" in de));
  await plan("FilmPause").click();
  plan("Revise").click();
  assert.equal(plan("Renderer").value, "veo3");
  assert(plan("VideoField").hidden);
  await plan("Auto").click();
  const direct = requests.at(-1).body;
  assert.equal(direct.renderer, "veo3");
  assert.equal(direct.plan.brief.german_level, "C1");
  assert.equal(direct.voice, "de-dialogue");
  assert.equal(direct.subtitles, true);
  assert(!("plan_id" in direct || "api_key" in direct || "base_url" in direct));
  await plan("FilmPause").click();

  plan("New").click();
  plan("VideoRenderer").value = "veo3";
  plan("Idea").value = "Khu chợ đêm";
  await generate(2, 4);
  assert.match(plan("Muse").textContent, /Veo 3\.1/);
  plan("Muse").click();
  assert.equal(muse("Renderer").value, "veo3");

  // Batch actions follow the original service, even after a form switch.
  muse("Renderer").value = "veo3";
  muse("Renderer").onchange();
  assert(muse("Gateway").hidden && muse("Model").disabled && !muse("VeoPanel").hidden);
  muse("Base").value = "invalid";
  muse("Prompts").value = "Bình minh\n\nHoàng hôn";
  muse("Copies").value = "2";
  muse("Ratio").value = "9:16";
  muse("Duration").value = "5";
  muse("Form").oninput();
  assert(muse("Start").disabled);
  muse("Duration").value = "4";
  muse("VeoConcurrency").value = "5";
  const submit = () => muse("Form").onsubmit({preventDefault() {}});
  await submit();
  assert.match(muse("FormError").textContent, /1 đến 4/);
  muse("VeoConcurrency").value = "4";
  accept = false;
  const beforeBatch = requests.length;
  await submit();
  assert.equal(requests.length, beforeBatch);
  assert.match(confirmations.at(-1), /4 video × 4 giây \(16 giây\)/);
  accept = true;
  muse("Copies").value = "1";
  await submit();
  const {request_id, ...batchOptions} = requests.at(-1).body;
  assert.match(request_id, /^[a-f0-9]{32}$/);
  assert.deepEqual(batchOptions, {...auth, renderer: "veo3", model: veoModels[0],
    concurrency: 4, copies: 1, duration: 4, ratio: "9:16", prompts: ["Bình minh", "Hoàng hôn"]});
  assert(muse("Accounts").hidden && !muse("VeoReview").hidden);
  assert.match(muse("Meta").textContent, /Veo 3\.1 Fast.*demo-project/);
  await muse("Pause").click();
  assert.deepEqual(requests.at(-1).body, {});
  muse("Renderer").value = "muse";
  muse("Renderer").onchange();
  assert(!muse("Gateway").hidden && !muse("Model").disabled && muse("VeoPanel").hidden);
  await muse("Resume").click();
  assert.deepEqual(requests.at(-1).body, auth);
  assert.match(confirmations.at(-1), /Tiếp tục tạo.*8 giây/);
  await muse("Retry").click();
  assert.deepEqual(requests.at(-1).body, auth);
  assert.match(confirmations.at(-1), /Thử lại.*4 giây/);
  assert.match(muse("Items").children[0].children[0].children[2].href, /video\/1\?download=1/);
  assert(!muse("Assembly").hidden && !muse("Join").hidden);
  const beforeAssembly = confirmations.length;
  await muse("Join").click();
  assert.equal(confirmations.length, beforeAssembly);
  assert.deepEqual(requests.at(-1).body, {});
  assert.equal(muse("SaveFilm").href, batchAPI + "/b1/film?download=true");
  assert.equal(muse("SaveSrt").href, batchAPI + "/b1/assembled.srt?download=true");
  muse("VeoClear").click();
  assert.equal(muse("VeoToken").value, "");
  const cli = get("c-muse").veoOptions({count: 1, duration: 8, ratio: "9:16", sendsImage: true});
  assert.equal(cli.veo_token, "");
  assert.match(confirmations.at(-1), /hình ảnh.*Google Cloud/);

  // Presets lock the planned 5-second shots. Switching back restores custom fields.
  const preset = secs => {
    plan("Target").value = String(secs);
    plan("Target").onchange();
  };
  plan("New").click();
  assert(!("target_seconds" in first.plan.brief));
  assert.equal(plan("Target").value, "");
  plan("Count").value = "9";
  plan("Duration").value = "7";
  for (const seconds of [30, 60, 120, 180]) {
    assert(html.includes(`<option value="${seconds}">`));
    preset(seconds);
    assert.equal(Number(plan("Count").value), seconds / 5);
    assert.equal(Number(plan("Duration").value), 5);
    assert(plan("Duration").disabled && plan("Count").disabled);
    assert.match(plan("Timing").textContent, /khung cuối/);
  }
  preset("");
  assert(!plan("Count").disabled && !plan("Duration").disabled);
  assert.equal(plan("Count").value, "9");
  assert.equal(plan("Duration").value, "7");
  plan("GermanLevel").value = "B1";
  plan("GermanLevel").onchange();
  plan("Provider").value = "local";
  plan("Provider").onchange();
  plan("Idea").value = "Hỏi đường";
  preset(180);
  assert(Number(plan("Count").max) >= 36);
  assert.doesNotMatch(plan("Mode").textContent, /2 đến 6/);
  await plan("Auto").click();
  const longLesson = requests.at(-1).body;
  assert.equal(longLesson.renderer, "local");
  assert.equal(longLesson.plan.brief.count, 36);
  assert.equal(longLesson.plan.brief.target_seconds, 180);
  assert.equal(longLesson.plan.brief.duration, 5);
  assert.equal(longLesson.voice, "de-dialogue");
  await plan("FilmPause").click();

  plan("New").click();
  plan("Idea").value = "Đường ra biển";
  muse("Base").value = "https://example.org/v1";
  muse("Base").oninput();
  muse("Concurrency").value = "20";
  preset(60);
  await plan("Auto").click();
  assert.equal(requests.at(-1).body.concurrency, 1);
  assert.equal(requests.at(-1).body.plan.brief.target_seconds, 60);
  assert.equal(requests.at(-1).body.plan.brief.count, 12);
  await plan("FilmPause").click();

  // Preset Veo bills for 6 seconds per shot before fitting each clip to 5 seconds.
  plan("VideoRenderer").value = "veo3";
  preset(120);
  assert.match(plan("Cost").textContent, /24 video × 6 giây \(144 giây\).*co về 5 giây/);
  const beforePaidPreset = startCalls();
  accept = false;
  await plan("Auto").click();
  assert.equal(startCalls(), beforePaidPreset);
  assert.match(confirmations.at(-1), /24 video × 6 giây \(144 giây\)/);
  assert.match(confirmations.at(-1), /khung cuối.*co về 5 giây/);
  accept = true;
  await plan("Auto").click();
  const longVeo = requests.at(-1).body;
  assert.equal(longVeo.plan.brief.target_seconds, 120);
  assert.equal(longVeo.plan.brief.duration, 5);
  assert.equal(longVeo.concurrency, 1);
  assert.equal(muse("VeoConcurrency").value, "4");
  await plan("FilmPause").click();
  await plan("FilmResume").click();
  assert.match(confirmations.at(-1), /144 giây/);
  get("c-muse").resumeVeo({target_seconds: 120, duration: 6, ratio: "16:9", base_url: "veo:demo-project",
    model: veoModels[0], failed: 2, partial: 1}, "retry");
  assert.match(confirmations.at(-1), /3 video × 6 giây \(18 giây\)/);
  await plan("FilmPause").click();
  await generate(24, 5);
  assert(plan("Muse").hidden && !plan("DraftFilm").hidden);
  assert(!plan("DraftVoiceFields").hidden);
  plan("DraftVoice").value = "vi-VN-NamMinhNeural";
  plan("DraftSubtitles").checked = false;
  await plan("DraftAuto").click();
  const savedLong = requests.at(-1).body;
  assert.equal(savedLong.plan_id, [...records.keys()].at(-1));
  assert.equal(savedLong.voice, "vi-VN-NamMinhNeural");
  assert.equal(savedLong.subtitles, false);
  assert.equal(savedLong.renderer, "veo3");
  assert.equal(savedLong.concurrency, 1);
  await plan("FilmPause").click();

  // Web sign-in belongs to the provider. No video API POSTs for web-mode scripts.
  for (const href of ["https://muse.ai/", "https://flow.google.com/"]) {
    assert.equal(html.split(`href="${href}" target="_blank" rel="noopener noreferrer"`).length - 1, 2);
  }
  const beforeWeb = requests.length;
  plan("New").click();
  plan("VideoRenderer").value = "flow_web";
  plan("Provider").value = "ollama";
  plan("Idea").value = "Tàu rời ga";
  preset(120);
  assert(plan("Setup").hidden);
  assert.match(plan("Auto").textContent, /Google Flow/);
  await plan("Auto").click();
  assert(!plan("WebFilm").hidden && !plan("WebFilm").inert && plan("Muse").hidden);
  assert.equal(webCalls.length, 1);
  const webDraft = webCalls.at(-1);
  assert.equal(webDraft.count, 24);
  assert.equal(webDraft.renderer, "flow_web");
  plan("DraftVoice").value = "none";
  plan("DraftVoice").onchange();
  plan("DraftSubtitles").checked = true;
  plan("DraftSubtitles").onchange();
  assert.deepEqual(webCalls.at(-1), {...webDraft, voice: "none", subtitles: true});
  plan("Action").value = "Khách xuống tàu";
  plan("Action").oninput();
  assert(plan("WebFilm").inert);
  plan("Save").click();
  await flush();
  assert.equal(webCalls.at(-1).revision, webDraft.revision + 1);
  plan("Revise").click();
  assert.equal(webCalls.at(-1), "close");
  assert.equal(plan("Target").value, "120");
  assert.equal(plan("VideoRenderer").value, "flow_web");
  assert(plan("WebFilm").hidden);
  plan("History").value = webDraft.id;
  plan("History").onchange();
  await flush();
  plan("UseWeb").click();
  assert.equal(webCalls.at(-1).id, webDraft.id);
  assert.equal(webCalls.at(-1).renderer, "muse_web");
  plan("New").click();
  plan("GermanLevel").value = "C1";
  plan("GermanLevel").onchange();
  plan("Renderer").value = "muse_web";
  plan("Idea").value = "Mua vé tàu đi Berlin";
  preset(180);
  await plan("Auto").click();
  assert.equal(webCalls.at(-1).renderer, "muse_web");
  assert.equal(webCalls.at(-1).count, 36);
  assert.equal(webCalls.at(-1).voice, "de-dialogue");
  assert.equal(webCalls.at(-1).subtitles, true);
  assert(plan("DraftVoiceFields").hidden);
  plan("DraftRenderer").value = "flow_web";
  plan("DraftRenderer").onchange();
  await plan("DraftAuto").click();
  assert.equal(webCalls.at(-1).renderer, "flow_web");
  assert(requests.slice(beforeWeb).every(r => r.url.startsWith("/api/creator/plans")));
  plan("New").click();
  assert.equal(webCalls.at(-1), "close");
}
run().catch(err => { console.error(err); process.exitCode = 1; });
