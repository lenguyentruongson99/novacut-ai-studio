// Offline exercise of Podcast controls and request payloads against a fake queue.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const read = name => fs.readFileSync(path.join(__dirname, "..", "static", name), "utf8");
const html = read("index.html");
assert(html.includes('data-ctab="c-listening"') && html.includes('src="/listening.js"'));
const dom = new Map(), calls = [], timers = new Map(), jobs = new Map(), downloads = [];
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
  dataset = {};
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
  assert(["draft", "covers", "render"].includes(kind));
  const {languages, titles, images, episode: updated, ...config} = body;
  latest = {id: "j" + jobs.size, kind, config: {...config, languages, titles, images}, status: "running", progress: 0, message: "Đang bắt đầu",
    episode: updated || episode, files: kind === "draft" ? [{label: "episode.json", url: "/api/listening/files/episode.json"}] : output};
  jobs.set(latest.id, latest);
  return reply({id: latest.id, status: latest.status, progress: latest.progress, message: latest.message});
}
const ctx = vm.createContext({
  document, fetch, Blob, URL: class extends URL { static createObjectURL(b) { return b; } static revokeObjectURL() {} },
  confirm: () => allow, MutationObserver: class { observe() {} },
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
  allow = false;
  await ls("Covers").click();
  assert.equal(callsTo("covers").length, 0);
  allow = true;
  await ls("Covers").click();
  const covers = callsTo("covers").at(-1).body;
  assert.deepEqual(covers.languages, ["vi", "en"]);
  assert.deepEqual(covers.titles, {vi: title.value});
  assert.deepEqual(covers.images, ["second.jpg"]);
  assert.equal(covers.episode.lines[0].text, "Guten Morgen!");
  assert.deepEqual(covers.episode.speakers, episode.speakers);
  const coverID = latest.id;
  latest.files = [output[0], {label: "External.jpg", url: "https://outside.invalid/other.jpg"}];
  await poll("done");
  assert.equal(ls("Files").children.length, 1);
  assert.equal(ls("Image").src, output[0].url);
  check("Video", 3);
  await ls("Render").click();
  const render = callsTo("render").at(-1).body;
  assert.deepEqual(render.languages, ["de", "fr"]);
  assert.deepEqual(render.titles, {});
  assert.equal(render.episode.lines[0].text, "Guten Morgen!");
  await poll("done");
  assert.equal(ls("Video").src, output[2].url);
  assert.equal(ls("Files").children[1].children.at(-1).href, output[1].url + "?download=true");
  ls("Files").children[0].children[1].click();
  assert(!ls("Image").hidden && ls("Video").hidden);
  ls("Reset").click();
  assert.equal(ls("Art").src, "/api/listening/art/station");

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
  set("Seconds", "30");
  await ls("Render").click();
  const manual = callsTo("render").at(-1).body;
  assert.equal(manual.seconds, 30);
  assert.equal(manual.provider, "local");
  assert.equal(manual.episode.lines[1].speaker, "male");
  assert.equal(manual.episode.lines[0].translation, "Chào");
  await poll("done");

  ls("ImportFile").files = [{size: 1000, text: async () => JSON.stringify(saved)}];
  await ls("ImportFile").onchange();
  assert.equal(ls("Rows").children[0].children[1].children[0].value, "Guten Morgen!");
  assert.equal(ls("Duration").value, "630");
  assert.equal(ls("Provider").value, "manual");
  ls("History").value = coverID;
  await ls("History").onchange();
  assert.equal(ls("Art").src, "/api/listening/images/second.jpg");
  assert.equal(ls("Titles").children[1].children[0].value, "Chuyến tàu muộn");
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
