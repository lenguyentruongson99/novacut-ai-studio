// Offline exercise of Podcast controls and request payloads against a fake queue.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const read = name => fs.readFileSync(path.join(__dirname, "..", "static", name), "utf8");
const html = read("index.html");
assert(html.includes('data-ctab="c-listening"') && html.includes('src="/listening.js"'));
assert(read("listening.css").includes('/api/listening/art/font'));
const dom = new Map(), calls = [], timers = new Map(), jobs = new Map(), downloads = [], confirmations = [];
let nextId = 0, allow = true, visible, latest, fail = null;
let catalogRequests = 0;
const catalog = Array.from({length: 571}, (_, i) => ({
  id: i + 1, level: i === 0 ? "A2" : "B1", seconds: i === 0 ? 1044 : 600,
  topic: i % 2 === 0 ? "Gia đình" : "Du lịch",
  idea: i === 0 ? "Một chiếc hộp đựng thư" : "Một câu chuyện " + (i + 1),
}));

class Element {
  constructor(tag, attrs = "") {
    this.tagName = tag.toUpperCase();
    this.value = attrs.match(/value="([^"]*)"/)?.[1] || "";
    this.disabled = /\sdisabled\b/.test(attrs);
    this.hidden = /\shidden\b/.test(attrs);
    const classes = new Set(attrs.match(/class="([^"]*)"/)?.[1].split(" "));
    this.classList = {contains: k => classes.has(k), remove: k => classes.delete(k), add: k => classes.add(k)};
  }
  children = [];
  checked = false;
  dataset = {};
  style = {setProperty(k, v) { this[k] = v; }};
  getContext() {
    assert.equal(this.tagName, "CANVAS");
    return {measureText: text => ({width: 66 * text.length})};
  }
  get options() { return this.children; }
  setAttribute(k, v) { this[k] = v; }
  removeAttribute(k) { delete this[k]; }
  replaceChildren(...items) { this.children = items; }
  append(...items) { this.children.push(...items); }
  click() {
    if (this.disabled) return;
    if (this.tagName === "A") downloads.push({name: this.download, blob: this.href});
    else return this.onclick?.();
  }
  reportValidity() { return true; }
  scrollIntoView() {}
  pause() {}
  load() {}
}
for (const [, tag, attrs, id] of html.matchAll(/<(\w+)([^<>]*?\sid="([^"]+)"[^<>]*)>/g)) {
  assert(!dom.has(id));
  dom.set(id, new Element(tag, attrs));
}
const get = id => { assert(dom.has(id), "Unknown control " + id); return dom.get(id); };
const ls = suffix => get("listen" + suffix);
const document = {getElementById: get, createElement: tag => new Element(tag), addEventListener(event, fn) {
  if (event === "visibilitychange") visible = fn;
}};
const defaults = {idea: "Chuyến tàu cuối", lang: "de", second: "vi", level: "B1", seconds: 630, provider: "local"};
const episode = {title: "Der letzte Zug", subtitle: "Chuyến tàu cuối", speakers: {female: "Mara", male: "Jonas"},
  lines: Array.from({length: 24}, (_, i) => ({speaker: i % 2 ? "male" : "female",
    text: "Hallo " + i, translation: "Chào " + i, chapter: i < 7 ? "Gleis 6" : "Am Bahnhof"}))};
const output = [".jpg", ".srt", ".mp4"].map(ext => ({label: "B1" + ext, url: "/api/listening/files/B1" + ext}));
const clip = {label: "NovaCut-B1-de-preview.wav", url: "/api/listening/jobs/test/files/NovaCut-B1-de-preview.wav"};
const reply = (data, ok = true) => ({ok, json: async () => JSON.parse(JSON.stringify(data))});
async function fetch(url, opts) {
  if (url === "/listening_ideas.json") {
    catalogRequests++;
    return catalogRequests === 1 ? reply({}, false) : reply(catalog);
  }
  const [, , base, kind, id, action] = url.split("/");
  assert.equal(base, "listening");
  const body = opts.method === "POST" ? kind === "images" ? opts.body : JSON.parse(opts.body) : undefined;
  calls.push({url, body});
  if (fail) { const detail = fail; fail = null; return reply({detail}, false); }
  if (kind === "jobs" && !id) return reply([...jobs.values()].reverse());
  if (kind === "jobs") {
    const job = jobs.get(id);
    if (action === "cancel") Object.assign(job, {status: "cancelled", message: "Đã dừng"});
    return reply(job);
  }
  if (kind === "images") return reply({id: body.name, url: "/api/listening/images/" + body.name});
  assert(["draft", "covers", "render", "preview"].includes(kind));
  const {languages, titles, images, episode: updated, ...config} = body;
  latest = {id: "j" + jobs.size, kind, config: {...config, languages, titles, images}, status: "running", progress: 0, message: "Đang bắt đầu",
    episode: updated || episode, files: kind === "draft" ? [{label: "episode.json", url: "/api/listening/files/episode.json"}] :
      kind === "preview" ? [clip] : output};
  jobs.set(latest.id, latest);
  return reply({id: latest.id, status: latest.status, progress: latest.progress, message: latest.message});
}
const ctx = vm.createContext({
  document, fetch, Blob, URL: class extends URL { static createObjectURL(b) { return b; } static revokeObjectURL() {} },
  confirm: msg => { confirmations.push(msg); return allow; }, MutationObserver: class { observe() {} },
  Option: class { constructor(text, value) { Object.assign(this, {text, value}); } },
  setTimeout(fn, ms) { if (ms < 10000) timers.set(++nextId, fn); return nextId; }, clearTimeout(id) { timers.delete(id); },
});
const flush = () => new Promise(resolve => setImmediate(resolve));
async function poll(status) {
  const [[id, fn]] = timers;
  timers.delete(id);
  Object.assign(latest, {status, message: "Trạng thái " + status, progress: status === "running" ? 42 : 100});
  await fn();
  await flush();
}
const set = (key, value) => { ls(key).value = value; ls("Form").oninput(); };
const change = (key, value) => {
  const target = ls(key);
  if (typeof value === "boolean") target.checked = value;
  else target.value = value;
  target.onchange({target});
};
const submit = () => ls("Form").onsubmit({preventDefault() {}});
const callsTo = name => calls.filter(c => c.url === "/api/listening/" + name);
async function run() {
  vm.runInContext(read("listening.js"), ctx, {filename: "listening.js"});
  assert.equal(calls.length, 0, "Opening another area should not request a podcast");
  get("c-listening").classList.remove("hidden");
  visible();
  await flush();
  assert.equal(ls("Idea").value, defaults.idea);
  assert.equal(ls("Lang").options.length, 10);
  assert.equal(ls("Second").value, "vi");
  assert.match(ls("Summary").textContent, /B1.*10:30.*Đức.*Việt/);
  assert.equal(ls("Duration").value, "630");
  assert.equal(ls("CoverStyle").value, "story");
  assert.equal(ls("Art").src, "/api/listening/art/story");
  assert.equal(ls("ArtTitle").textContent, "Der letzte Zug");
  assert.equal(ls("ArtFrame").dataset.layout, "story");
  assert.match(ls("ArtTitle").style["--title-size"], /cqw$/);
  assert.equal(ls("VoiceMode").value, "natural");
  assert(!ls("FitVoice").checked);
  assert(!ls("Expressive").checked);
  for (const level of ["A1", "A2", "B1", "B2", "C1"]) {
    set("Level", level);
    assert.equal(ls("Badge").textContent, level);
  }
  set("Level", "B1");
  set("CoverStyle", "classic");
  assert.equal(ls("Art").src, "/api/listening/art/station");
  assert.equal(ls("ArtFrame").dataset.layout, "classic");
  for (const code of ["de","vi","en","fr","es","it","pt","ja","ko","zh"]) {
    set("Lang", code);
    assert.equal(ls("ArtTitle").lang, code);
    assert(ls("ArtTitle").textContent && ls("ArtSubtitle").textContent && ls("ArtLanguage").textContent);
  }
  ls("Sample").click();
  assert(ls("Workspace").hidden);
  assert.equal(catalogRequests, 0);
  ls("Ideas").open = true;
  await ls("Ideas").ontoggle();
  assert(!ls("IdeasRetry").hidden && ls("IdeaPicker").hidden);
  assert.match(ls("IdeasStatus").textContent, /vẫn có thể/);
  await ls("IdeasRetry").click();
  assert(!ls("IdeaPicker").hidden && ls("IdeasRetry").hidden);
  assert.equal(ls("IdeaIndex").textContent, "1 / 571");
  ls("IdeaPrev").click();
  assert.equal(ls("IdeaIndex").textContent, "571 / 571");
  ls("IdeaNext").click();
  ls("IdeaLevel").value = "A2";
  ls("IdeaLevel").onchange();
  assert.equal(ls("IdeaIndex").textContent, "1 / 1");
  ls("IdeaTopic").value = "Du lịch";
  ls("IdeaTopic").onchange();
  assert(ls("UseIdea").disabled && ls("IdeaNext").disabled);
  ls("IdeaTopic").value = "Gia đình";
  ls("IdeaTopic").onchange();
  ls("IdeaSearch").value = "hop dung";
  ls("IdeaSearch").oninput();
  assert.match(ls("IdeaMeta").textContent, /A2.*Gia đình.*17:24/);
  assert.equal(ls("IdeaText").textContent, catalog[0].idea);
  let prevented = false;
  ls("IdeaSearch").onkeydown({key: "Enter", preventDefault() { prevented = true; }});
  assert(prevented);
  ls("UseIdea").click();
  assert.equal(ls("Level").value, "A2");
  assert.equal(ls("Duration").value, "custom");
  assert.equal(ls("Seconds").value, "1044");
  assert.equal(ls("Provider").value, "ollama");
  assert.equal(ls("Idea").value, catalog[0].idea);
  assert.equal(callsTo("draft").length, 0, "Selecting an idea must not invoke a writer");
  ls("Sample").click();
  ls("Ideas").open = true;
  await ls("Ideas").ontoggle();
  assert.equal(catalogRequests, 2, "Reuse the loaded catalog");
  await submit();
  assert.deepEqual(callsTo("draft").at(-1).body, defaults);
  assert(ls("Setup").disabled && !ls("Activity").hidden);
  ls("UseIdea").onclick();
  assert.equal(ls("Idea").value, defaults.idea);
  await submit();
  assert.equal(callsTo("draft").length, 1);
  await poll("running");
  assert.equal(ls("Progress").value, 42);
  await poll("done");
  assert(!ls("Workspace").hidden && !ls("Setup").disabled && ls("Results").hidden);
  assert.equal(ls("Rows").children.length, 5);
  assert.equal(ls("Page").options[2].text, "Am Bahnhof · Câu 8–12");
  const originalID = latest.id;
  const first = ls("Rows").children[0], field = first.children[1].children[0];
  field.value = "Guten Morgen!";
  field.oninput();
  allow = false;
  ls("UseIdea").click();
  assert.equal(ls("Idea").value, defaults.idea);
  allow = true;
  ls("UseIdea").click();
  assert.equal(ls("Idea").value, catalog[0].idea);
  assert.equal(field.value, "Guten Morgen!");
  assert(ls("Render").disabled && !ls("Restore").hidden);
  assert.equal(callsTo("draft").length, 1);
  ls("Restore").click();
  ls("Next").click();
  assert.equal(ls("Rows").children.length, 2);
  ls("Prev").click();
  assert.equal(ls("Rows").children[0].children[1].children[0].value, "Guten Morgen!");
  ls("Json").click();
  const saved = JSON.parse(await downloads.at(-1).blob.text());
  assert.equal(saved.episode.lines[0].text, "Guten Morgen!");
  assert.equal(saved.config.natural, true);
  assert.equal(saved.config.cover_style, "story");
  assert(!("expressive" in saved.config));
  ls("Text").click();
  assert.match(await downloads.at(-1).blob.text(), /Guten Morgen!\nChào 0/);
  set("Level", "C1");
  assert(ls("Render").disabled && !ls("Restore").hidden);
  ls("Restore").click();
  assert(!ls("Render").disabled);

  const file = (name, size = 4000) => ({name, type: "image/jpeg", size});
  ls("File").files = [file("oversize.png", 12 * 1024**2 + 1)];
  await ls("File").onchange();
  assert.equal(callsTo("images").length, 0);
  ls("File").files = [file("first.jpg"), file("second.jpg")];
  await ls("File").onchange();
  assert.equal(ls("Images").children.length, 2);
  assert.equal(ls("Art").src, "/api/listening/images/first.jpg");
  set("CoverStyle", "classic");
  assert.equal(ls("Art").src, "/api/listening/images/first.jpg");
  ls("Images").children[0].children[1].click();
  assert.equal(ls("Images").children.length, 1);

  ls("AllCovers").click();
  assert.match(ls("Covers").textContent, /10 ảnh/);
  ls("AllCovers").click();
  assert(ls("Covers").disabled && !ls("Render").disabled);
  const check = (group, idx) => {
    const box = ls(group + "Languages").children[idx].children[0];
    box.checked = true;
    box.onchange();
  };
  check("Cover", 1);
  check("Cover", 2);
  const title = ls("Titles").children[1].children[0];
  title.value = "Chuyến tàu muộn";
  title.oninput();
  assert.equal(ls("ArtTitle").textContent, title.value);
  assert.equal(ls("ArtTitle").lang, "vi");
  change("VoiceMode", "practice");
  assert(ls("OpenAI").hidden);
  allow = false;
  await ls("Covers").click();
  assert.equal(callsTo("covers").length, 0);
  allow = true;
  await ls("Covers").click();
  const covers = callsTo("covers").at(-1).body;
  assert.deepEqual(covers.languages, ["vi", "en"]);
  assert.deepEqual(covers.titles, {vi: title.value});
  assert.deepEqual(covers.images, ["second.jpg"]);
  assert.equal(covers.cover_style, "classic");
  assert.equal(covers.natural, false);
  assert(!("expressive" in covers));
  assert(!("fit_voice" in covers));
  assert.equal(covers.episode.lines[0].text, "Guten Morgen!");
  assert.deepEqual(covers.episode.speakers, episode.speakers);
  const coverID = latest.id;
  latest.files = [output[0], {label: "External.jpg", url: "https://outside.invalid/other.jpg"}];
  await poll("done");
  assert.equal(ls("Files").children.length, 1);
  assert.equal(ls("Image").src, output[0].url);
  change("VoiceMode", "natural");
  set("CoverStyle", "story");
  check("Video", 3);
  assert.equal(ls("PreviewLang").options.length, 2);
  change("PreviewLang", "fr");
  await ls("Preview").click();
  const listen = callsTo("preview").at(-1).body;
  assert.deepEqual(listen.languages, ["fr"]);
  assert.equal(listen.episode.lines[0].text, "Guten Morgen!");
  assert.equal(listen.episode.lines.length, 24, "Keep the full draft in local history. The server reads the first four turns.");
  assert(listen.natural && listen.cover_style === "story" && !listen.expressive && !listen.local_vi);
  assert(!("fit_voice" in listen));
  latest.episode = episode;
  await poll("done");
  assert.equal(ls("Rows").children[0].children[1].children[0].value, "Guten Morgen!", "Preview cannot replace edits");
  assert.equal(ls("Image").src, output[0].url, "Hearing a sample preserves other exports");
  assert(!ls("Audition").hidden && ls("Audio").src === clip.url);
  assert.equal(ls("AudioLink").href, clip.url + "?download=true");
  assert.match(ls("AudioLabel").textContent, /Pháp.*Edge/);
  await ls("Render").click();
  const render = callsTo("render").at(-1).body;
  assert.deepEqual(render.languages, ["de", "fr"]);
  assert.deepEqual(render.titles, {});
  assert(render.natural && render.cover_style === "story" && !render.expressive);
  assert.equal(render.fit_voice, false);
  assert.equal(render.episode.lines[0].text, "Guten Morgen!");
  await poll("done");
  assert.equal(ls("Video").src, output[2].url);
  assert.equal(ls("Files").children[1].children.at(-1).href, output[1].url + "?download=true");
  ls("Files").children[0].children[1].click();
  assert(!ls("Image").hidden && ls("Video").hidden);
  ls("Reset").click();
  assert.equal(ls("Art").src, "/api/listening/art/story");
  check("Video", 1);
  change("PreviewLang", "vi");
  change("LocalVi", true);
  assert.match(ls("OfflineLabel").textContent, /VieNeu/);
  assert.doesNotMatch(ls("OfflineLabel").textContent, /Piper/);
  await ls("Preview").click();
  assert(callsTo("preview").at(-1).body.local_vi);
  assert.doesNotMatch(confirmations.at(-1), /Microsoft|OpenAI/);
  await poll("done");
  assert.match(ls("AudioLabel").textContent, /Việt.*VieNeu/);
  change("VoiceMode", "practice");
  assert.match(ls("OfflineLabel").textContent, /Piper/);
  change("VoiceMode", "natural");
  change("Expressive", true);
  assert(!ls("LocalVi").checked && !ls("FeeBox").hidden);
  assert.equal(callsTo("preview").length, 2, "Enabling OpenAI never sends a request");
  allow = false;
  for (const control of ["Preview", "Render"]) {
    await ls(control).click();
    assert.match(confirmations.at(-1), /OpenAI.*tính phí/);
    assert.doesNotMatch(confirmations.at(-1), /Microsoft|Edge/);
  }
  assert.equal(callsTo("preview").length, 2);
  assert.equal(callsTo("render").length, 1);
  allow = true;
  await ls("Preview").click();
  const paid = callsTo("preview").at(-1).body;
  assert(paid.expressive && !paid.local_vi && paid.natural);
  const auditionID = latest.id;
  await poll("done");
  assert.match(ls("AudioLabel").textContent, /OpenAI/);
  await ls("Covers").click();
  assert(!("expressive" in callsTo("covers").at(-1).body));
  await poll("done");
  await ls("Render").click();
  assert(callsTo("render").at(-1).body.expressive);
  await poll("done");
  change("LocalVi", true);
  assert(!ls("Expressive").checked);
  change("Expressive", true);
  change("VoiceMode", "practice");
  assert(!ls("Expressive").checked && ls("FeeBox").hidden);

  ls("Sample").click();
  assert(ls("Audition").hidden && !ls("Expressive").checked);
  ls("History").value = auditionID;
  await ls("History").onchange();
  assert(!ls("Expressive").checked && ls("FeeBox").hidden, "History must not re-enable billing");
  assert(!ls("Audition").hidden);
  assert.equal(ls("PreviewLang").value, "vi");
  assert(ls("History").options.some(o => /Nghe thử.*VI.*Tự nhiên.*OpenAI/.test(o.text)));
  assert(ls("History").options.some(o => /Podcast.*DE\/FR.*Tự nhiên.*Edge/.test(o.text)));
  ls("Sample").click();
  set("Duration", "5400");
  assert.match(ls("Summary").textContent, /90:00/);
  const before = callsTo("draft").length;
  await submit();
  assert.equal(callsTo("draft").length, before);
  set("Provider", "cloud");
  allow = false;
  await submit();
  assert.equal(callsTo("draft").length, before);
  allow = true;
  await submit();
  assert.equal(callsTo("draft").at(-1).body.seconds, 5400);
  await ls("Cancel").click();
  assert(ls("Activity").hidden && !ls("Setup").disabled);
  set("Provider", "ollama");
  set("Duration", "custom");
  set("Seconds", "29");
  await submit();
  assert.equal(callsTo("draft").length, before + 1);
  set("Seconds", "1729");
  await submit();
  assert.equal(callsTo("draft").at(-1).body.seconds, 1729);
  await poll("failed");
  assert.equal(ls("Status").dataset.error, "true");
  assert(!ls("Setup").disabled);

  set("Provider", "manual");
  set("Idea", "Mở đầu");
  set("Transcript", "Nữ: Hallo | Chào\nNam: Guten Tag!");
  await submit();
  assert.equal(ls("Rows").children.length, 2);
  const renders = callsTo("render").length;
  await ls("Render").click();
  assert.equal(callsTo("render").length, renders);
  change("FitVoice", true);
  assert.match(ls("Render").textContent, /theo nhịp thoại/);
  assert.match(ls("ModeInfo").textContent, /ngắn hoặc dài hơn/);
  await ls("Render").click();
  const singleID = latest.id;
  assert.equal(callsTo("render").length, renders + 1);
  assert.equal(callsTo("render").at(-1).body.fit_voice, true);
  assert.match(confirmations.at(-1), /một lượt.*ngắn hoặc dài hơn/);
  await poll("done");
  change("VoiceMode", "practice");
  assert(!ls("FitVoice").checked && ls("FitGroup").hidden);
  await ls("Render").click();
  assert.equal(callsTo("render").length, renders + 1);
  set("Seconds", "30");
  await ls("Render").click();
  const manual = callsTo("render").at(-1).body;
  assert.equal(manual.seconds, 30);
  assert.equal(manual.provider, "local");
  assert.equal(manual.episode.lines[1].speaker, "male");
  assert.equal(manual.episode.lines[0].translation, "Chào");
  await poll("done");
  ls("History").value = singleID;
  await ls("History").onchange();
  assert(ls("FitVoice").checked && ls("VoiceMode").value === "natural");
  assert(ls("History").options.some(o => /Podcast.*DE.*Một lượt/.test(o.text)));
  assert(ls("History").options.some(o => /Podcast.*DE.*Nhắc lại/.test(o.text)));

  ls("ImportFile").files = [{size: 1000, text: async () => JSON.stringify(saved)}];
  await ls("ImportFile").onchange();
  assert.equal(ls("Rows").children[0].children[1].children[0].value, "Guten Morgen!");
  assert.equal(ls("Duration").value, "630");
  assert.equal(ls("Provider").value, "manual");
  ls("History").value = coverID;
  await ls("History").onchange();
  assert.equal(ls("Art").src, "/api/listening/images/second.jpg");
  assert.equal(ls("Titles").children[1].children[0].value, "Chuyến tàu muộn");
  assert.equal(ls("CoverStyle").value, "classic");
  assert.equal(ls("VoiceMode").value, "practice");
  assert.match(ls("Covers").textContent, /2 ảnh/);
  ls("History").value = originalID;
  await ls("History").onchange();
  assert.equal(ls("Rows").children[0].children[1].children[0].value, "Hallo 0");
  assert.equal(ls("Provider").value, "local");

  fail = "Máy chủ chưa sẵn sàng";
  await submit();
  assert.match(ls("Status").textContent, /Máy chủ/);
  assert(!ls("Workspace").hidden && !ls("Setup").disabled);
  assert(calls.every(c => c.url.startsWith("/api/listening/")));
}
run().catch(error => { console.error(error); process.exitCode = 1; });
