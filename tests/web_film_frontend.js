// Exercise the web-account workflow without opening a provider or reading any real videos.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = name => fs.readFileSync(path.join(__dirname, "..", "static", name), "utf8");
const html = read("index.html");
assert(html.includes('id="planWebFilm"'));
assert(html.includes('src="/web_film.js'));
const elements = new Map(), calls = [], prompts = [], confirmations = [], timers = new Map();
let allow = true, clipboardBlocked = false, timerId = 0, version = 0;
const get = id => {
  assert(elements.has(id), "Unknown control " + id);
  return elements.get(id);
};
const wf = suffix => get("wf" + suffix);
class Element {
  constructor(attrs = "") {
    this.hidden = /\shidden\b/.test(attrs);
    this.disabled = /\sdisabled\b/.test(attrs);
    this.attrs = Object.fromEntries(Array.from(attrs.matchAll(/([\w-]+)="([^"]*)"/g), m => [m[1], m[2]]));
    const classes = new Set();
    this.classList = {
      toggle: (name, on) => on ? classes.add(name) : classes.delete(name),
      contains: name => classes.has(name),
    };
  }
  set innerHTML(markup) {
    for (const [, attrs, id] of markup.matchAll(/<\w+([^<>]*?\sid="(wf\w+)"[^<>]*)>/g)) {
      assert(!elements.has(id), "Duplicate control " + id);
      elements.set(id, new Element(attrs));
    }
  }
  getAttribute(key) { return this[key] ?? this.attrs[key] ?? null; }
  removeAttribute(key) { delete this[key]; }
  replaceChildren(...options) { this.options = options; }
  click() {
    if (this.disabled) return;
    this.clicked = true;
    return this.onclick?.();
  }
  focus() { this.focused = true; }
  select() { this.selected = true; }
  pause() { this.paused = true; }
  load() { this.loaded = true; }
}
const host = new Element(" hidden");
elements.set("planWebFilm", host);
function plan(letter, count, german) {
  return {
    id: letter.repeat(32), revision: 1,
    brief: {count, ratio: "16:9", duration: german ? 5 : 8, ...(german ? {target_seconds: 30, german_level: "A2"} : {})},
    shots: Array.from({length: count}, (_, i) => ({index: i + 1, title: "Cảnh " + (i + 1), prompt: "Một chuyến tàu " + (i + 1)})),
  };
}
const de = plan("a", 6, true), vn = plan("b", 2, false);
const tracks = {voice: "de-dialogue", subtitles: true};
const noTracks = {voice: "none", subtitles: false};
const webBase = "/api/creator/muse/web/";
const output = "/api/creator/muse/batches/1234567890abcdef/assembled";
const finished = {status: "completed", message: "Đã lưu", url: output + ".mp4", srt_url: output + ".srt"};
const data = new Map([de, vn].map(d => [d.id, {draft: d, clips: [], job: null}]));
const state = d => data.get(d.id);
let failNext = "", delayed;
function reply(body, ok = true) {
  const snapshot = JSON.stringify(body);
  return {ok, json: async () => JSON.parse(snapshot)};
}
async function fetch(url, opts = {}) {
  const method = opts.method || "GET";
  calls.push({url, method, body: opts.body});
  assert(url.startsWith(webBase), "Unexpected external or paid endpoint " + url);
  const [id, op, tail] = url.slice(webBase.length).split("/");
  const s = data.get(id);
  assert(s);
  if (failNext) {
    const detail = failNext;
    failNext = "";
    return reply({detail}, false);
  }
  if (method === "GET") {
    assert.equal(op, undefined);
    if (delayed) return delayed;
  } else if (method === "PUT") {
    assert.equal(op, "clips");
    const [index, rev] = tail.split("?revision=").map(Number);
    assert.equal(rev, s.draft.revision);
    if (opts.body.name === "bad.mp4") return reply({detail: "Clip quá ngắn."}, false);
    const indices = index === 0 ? s.draft.shots.map(x => x.index) : [index];
    s.clips = s.clips.filter(c => !indices.includes(c.index)).concat(indices.map(i => ({index: i, version: ++version})));
    s.job = null;
  } else {
    assert.equal(method, "POST");
    assert.equal(op, "export");
    assert.equal(s.clips.length, s.draft.shots.length);
    assert.equal(opts.headers["Content-Type"], "application/json");
    s.job = {status: "running", message: "Đang ghép"};
    return reply(s.job);
  }
  return reply({clips: s.clips, export: s.job});
}
const ctx = vm.createContext({
  document: {getElementById: get}, window: {}, fetch,
  Option: class { constructor(text, value) { Object.assign(this, {text, value}); } },
  navigator: {clipboard: {writeText: async t => { if (clipboardBlocked) throw Error(); prompts.push(t); }}},
  confirm: text => { confirmations.push(text); return allow; },
  setTimeout(fn) { timers.set(++timerId, fn); return timerId; },
  clearTimeout(id) { timers.delete(id); },
});
vm.runInContext(read("web_film.js"), ctx, {filename: "web_film.js"});
const web = ctx.window.NovaWebFilm;
const flush = () => new Promise(resolve => setImmediate(resolve));
async function poll() {
  assert.equal(timers.size, 1);
  const [[id, fn]] = timers;
  timers.delete(id);
  await fn();
}
const file = (name, size = 1000) => ({name, size});
function pick(mode, ...files) {
  const input = wf("Files");
  input.clicked = false;
  wf(mode).click();
  assert(input.clicked);
  assert.equal(input.multiple, mode === "Many");
  input.files = files;
  return input.onchange();
}
function choose(index) {
  wf("Shot").value = String(index);
  wf("Shot").onchange();
}
async function run() {
  web.open({...de, shots: de.shots.slice(1)}, "muse_web", tracks);
  web.open(de, "veo3", tracks);
  assert(host.hidden && !calls.length);
  web.open(de, "muse_web", tracks);
  await flush();
  assert(!host.hidden);
  assert.equal(wf("Login").href, "https://muse.ai/");
  assert.equal(wf("Login").getAttribute("target"), "_blank");
  assert.match(wf("Login").getAttribute("rel"), /noopener.*noreferrer/);
  assert.match(wf("Summary").textContent, /6 cảnh.*5 giây/);
  assert.equal(wf("Shot").options.length, 6);
  assert(wf("Export").disabled && wf("Previous").hidden && wf("Preview").hidden);
  await wf("Copy").click();
  assert.equal(prompts.at(-1), de.shots[0].prompt);
  clipboardBlocked = true;
  await wf("Copy").click();
  assert(wf("Prompt").focused && wf("Prompt").selected);
  assert.match(wf("Status").textContent, /Ctrl\+C/);
  clipboardBlocked = false;

  // Invalid files, excessive selections and canceled file dialogs stay local.
  const initial = calls.length;
  await pick("Pick");
  for (const bad of [file("x.gif"), file("x.mp4", 0), file("x.mov", 512 * 1024**2 + 1)]) {
    await pick("Pick", bad);
    assert(wf("Status").classList.contains("wf-error"));
  }
  await pick("Full", file("x.mov", 2 * 1024**3 + 1));
  await pick("Many", ...Array(7).fill(file("x.mp4")));
  assert.match(wf("Status").textContent, /Quá số cảnh/);
  await wf("Export").click();
  assert.equal(calls.length, initial);

  const first = file("first.MP4");
  await pick("Pick", first);
  assert.equal(calls.at(-1).url, webBase + de.id + "/clips/1?revision=1");
  assert.equal(calls.at(-1).body, first);
  assert.equal(wf("Shot").value, "2");
  assert.equal(wf("Previous").href, webBase + de.id + "/clips/1/frame.jpg?v=1");
  choose(1);
  assert.equal(wf("Preview").src, webBase + de.id + "/clips/1?v=1");
  assert(!wf("Preview").hidden && !wf("Frame").hidden);
  assert.match(wf("Frame").href, /frame\.jpg\?v=1$/);
  allow = false;
  await pick("Pick", file("replace.mov"));
  assert.equal(calls.length, initial + 1);
  assert.match(confirmations.at(-1), /Thay 1 cảnh/);
  allow = true;
  choose(2);
  await pick("Many", file("clip10.mov"), file("clip2.mp4"));
  assert.deepEqual(calls.slice(-2).map(c => c.body.name), ["clip2.mp4", "clip10.mov"]);
  assert.match(confirmations.at(-1), /Cảnh 2 · clip2\.mp4\nCảnh 3 · clip10\.mov/);
  assert.equal(wf("Shot").value, "4");
  assert.match(wf("Count").textContent, /3\/6/);

  const beforeSwitch = calls.length;
  web.open(de, "flow_web", tracks);
  assert.equal(wf("Login").href, "https://flow.google.com/");
  assert.equal(wf("Shot").value, "4");
  assert.equal(calls.length, beforeSwitch);
  await wf("Copy").click();
  assert.match(wf("Status").textContent, /Google Flow/);
  web.close();
  assert(host.hidden && wf("Preview").paused);
  web.open(de, "flow_web", tracks);
  await flush();
  assert.equal(wf("Shot").value, "4", "Restore at the first missing scene");
  await pick("Many", file("a.mp4"), file("bad.mp4"), file("z.mp4"));
  assert.match(wf("Status").textContent, /quá ngắn/);
  assert.match(wf("Count").textContent, /4\/6/);
  assert(!wf("Pick").disabled && wf("Export").disabled);
  choose(5);
  await pick("Many", file("05.mp4"), file("06.mp4"));
  assert(!wf("Export").disabled);
  de.revision++;
  web.open(de, "flow_web", tracks);
  assert.match(wf("Status").textContent, /đã sửa/);

  failNext = "Đang bận.";
  await wf("Export").click();
  assert.match(wf("Status").textContent, /Đang bận/);
  assert(!wf("Export").disabled);
  await wf("Export").click();
  assert.deepEqual(JSON.parse(calls.at(-1).body), {revision: 2, renderer: "flow_web", ...tracks});
  assert(wf("Pick").disabled && wf("Export").disabled);
  state(de).job = {status: "failed", message: "Lỗi ghép"};
  await poll();
  assert(wf("Status").classList.contains("wf-error") && !wf("Export").disabled);
  await wf("Export").click();
  web.close();
  assert.equal(timers.size, 0);
  web.open(de, "flow_web", tracks);
  await flush();
  assert(wf("Export").disabled);
  state(de).job = finished;
  await poll();
  assert(!wf("Result").hidden && !wf("Srt").hidden);
  assert.equal(wf("MP4").href, finished.url + "?download=1");
  assert.equal(wf("Video").src, finished.url);
  assert.equal(wf("Srt").href, finished.srt_url);
  assert.match(wf("Srt").textContent, /Đức – Việt/);
  assert(!wf("TrackNotice").hidden, "Restored exports may have used earlier track settings");
  web.close();
  assert.equal(wf("Video").getAttribute("src"), null);
  web.open(de, "muse_web", tracks);
  await flush();
  assert.equal(wf("Video").src, finished.url);

  // Full video import uses index zero and needs explicit replacement approval.
  const beforeFull = calls.length;
  allow = false;
  await pick("Full", file("long.mov"));
  assert.equal(calls.length, beforeFull);
  assert.match(confirmations.at(-1), /Chia đều.*6 cảnh.*\nThay 6 cảnh/);
  allow = true;
  await pick("Full", file("long.mov"));
  assert.equal(calls.at(-1).url, webBase + de.id + "/clips/0?revision=2");
  assert(wf("Result").hidden && !wf("Export").disabled);
  assert.equal(wf("Shot").value, "1");

  // A late GET from a previous draft must not replace the current selection.
  let release;
  delayed = new Promise(resolve => { release = resolve; });
  const stale = wf("Refresh").click();
  delayed = null;
  failNext = "Mất kết nối.";
  web.open(vn, "muse_web", noTracks);
  await flush();
  assert.match(wf("Status").textContent, /Cập nhật.*Mất kết nối/);
  assert(!wf("Refresh").disabled);
  for (const key of ["Pick", "Many", "Full", "Export"]) assert(wf(key).disabled, key + " must wait for known clip state");
  release(reply({clips: state(de).clips, export: finished}));
  await stale;
  assert.match(wf("Count").textContent, /0\/2/);
  assert(wf("Result").hidden);
  await wf("Refresh").click();
  assert.match(wf("Summary").textContent, /Giữ thời lượng/);
  assert(!wf("Full").disabled);
  await pick("Full", file("full.mp4"));
  await wf("Export").click();
  assert.deepEqual(JSON.parse(calls.at(-1).body), {revision: 1, renderer: "muse_web", ...noTracks});
  state(vn).job = {...finished, srt_url: undefined};
  await poll();
  assert(!wf("Result").hidden && wf("Srt").hidden);
  assert(wf("TrackNotice").hidden);
  web.open(vn, "muse_web", {voice: "vi-VN-NamMinhNeural", subtitles: false});
  assert(!wf("TrackNotice").hidden);
  assert.match(wf("TrackNotice").textContent, /cài đặt.*cũ.*Ghép và xuất phim/);
  web.open(vn, "muse_web", noTracks);
  assert(wf("TrackNotice").hidden);
  web.open(vn, "muse_web", {...noTracks, subtitles: true});
  assert(!wf("TrackNotice").hidden);
  await wf("Export").click();
  state(vn).job = finished;
  await poll();
  assert(!wf("Result").hidden && !wf("Srt").hidden && wf("TrackNotice").hidden);
  // A poll started before a draft edit must not restore its now stale result.
  delayed = new Promise(resolve => { release = resolve; });
  const inFlight = wf("Refresh").click();
  delayed = null;
  vn.revision++;
  web.open(vn, "muse_web", noTracks);
  assert(wf("Result").hidden);
  assert.equal(wf("MP4").getAttribute("href"), null);
  assert.equal(wf("Srt").getAttribute("href"), null);
  assert.equal(wf("Video").getAttribute("src"), null);
  release(reply({clips: state(vn).clips, export: finished}));
  await inFlight;
  assert(wf("Result").hidden && !wf("Export").disabled);
  assert.match(wf("Status").textContent, /đã sửa/);
  state(vn).job = {...finished, url: "https://outside.invalid/movie.mp4"};
  await wf("Refresh").click();
  assert(wf("Result").hidden);
  assert(calls.every(c => c.url.startsWith(webBase)));
  web.close();
}
run().catch(err => { console.error(err); process.exitCode = 1; });
