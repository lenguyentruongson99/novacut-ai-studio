// Exercise the real GitHub dialog and film controls without launching any tools.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = file => fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8");
const html = read("index.html");
const dom = new Map(), listeners = {}, jumps = [], calls = [], confirmations = [];
let accept = false, timer, disconnected = false;

class Element {
  constructor(tag, attrs = "") {
    this.tag = tag;
    this.value = attrs.match(/value="([^"]*)"/)?.[1] || "";
    this.hidden = /\shidden\b/.test(attrs);
  }
  dataset = {};
  style = {};
  children = [];
  textContent = "";
  classList = {toggle() {}, contains: () => false};
  get options() { return this.children; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) {
    this.children = items;
    if (this.tag === "select") this.value = items[0]?.value || "";
  }
  setAttribute(k, v) { this[k] = v; }
  removeAttribute(k) { delete this[k]; }
  addEventListener(k, handler) { listeners[k] = handler; }
  dispatchEvent(e) { listeners[e.type]?.(e); }
  focus() { this.focused = true; }
  scrollIntoView() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  setPointerCapture() {}
  getBoundingClientRect() { return {left: 0, top: 0, width: 200, height: 100}; }
  getContext() { return {beginPath() {}, arc() {}, fill() {}, clearRect() {}}; }
  toBlob(resolve, type) { resolve(new Blob(["mask"], {type})); }
}
for (const [, tag, attrs, id] of html.matchAll(/<(\w+)([^<>]*?\sid="([^"]+)"[^<>]*)>/g)) {
  dom.set(id, new Element(tag, attrs));
}
const $ = id => dom.get("gh" + id);
const plan = id => dom.get("plan" + id);
const document = Object.assign(new Element("document"), {
  getElementById: id => dom.get(id), createElement: tag => new Element(tag),
  querySelector: query => ({click: () => jumps.push(query)}),
});

const api = "/api/creator/github";
const ids = "ollama webui comfyui iopaint upscayl piper vieneu whisper remotion moneyprinter autoeditor".split(" ");
const projects = ids.map(id => ({
  id, name: id, ready: id !== "piper", can_install: id === "piper", can_start: false,
  source_present: id === "whisper", url: "https://github.com/example/" + id,
  action_url: id === "webui" ? "http://127.0.0.1:3000" : null,
}));
const catalog = {projects, models: ["a", "b"], selected_model: "b", checkpoints: ["image.safetensors"], free_gb: 12};
const piper = projects.find(p => p.id === "piper");
const vieneu = projects.find(p => p.id === "vieneu");
Object.assign(vieneu, {can_install_turbo: true, turbo_ready: false});
const media = {url: "/api/storage/stream?rel=out", saved_path: "out"};
const respond = (value, ok = true) => ({ok, json: async () => JSON.parse(JSON.stringify(value))});
const posts = () => calls.filter(c => c.body);
async function request(url, options = {}) {
  const {body} = options;
  calls.push({url, body: body instanceof FormData || !body ? body : JSON.parse(body)});
  if (disconnected) throw new TypeError("Failed to fetch");
  if (url === "/api/creator/plans") return respond({providers: ["ollama"], chunk: 8, plans: [
    {id: "unfinished", title: "A", count: 2, ready: 1}, {id: "full", title: "B", count: 2, ready: 2},
  ]});
  if (url === "/api/creator/muse/auto") return respond({status: "idle", local_voices: piper.ready ? ["piper"] : []});
  if (url === api) return respond(catalog);
  if (url.startsWith(api + "/jobs/")) return respond(catalog.job);
  if (url.startsWith(api + "/images/")) return respond(media);
  if (url === api + "/ollama/model") return respond({model: "a"});
  if (url === api + "/setup/all") return respond({detail: "Thiếu dung lượng"}, false);
  catalog.job = {id: "job1", project: url.split("/").pop(), status: "running", message: "Đang chạy", progress: 30};
  return respond(catalog.job);
}
const ctx = vm.createContext({
  document, fetch: request, confirm: question => { confirmations.push(question); return accept; }, URL, FormData,
  CustomEvent: class { constructor(type, {detail}) { Object.assign(this, {type, detail}); } },
  Option: class { constructor(text, value) { Object.assign(this, {text, value}); } },
  MutationObserver: class { observe() {} },
  Image: class { naturalWidth = 400; naturalHeight = 200; async decode() {} },
  setTimeout(fn) { return timer = fn; }, clearTimeout(id) { if (id === timer) timer = null; },
});
const flush = () => new Promise(resolve => setImmediate(resolve));
const choose = id => $("Projects").children.find(btn => btn.textContent === id).onclick();
const submit = name => $(name).onsubmit({preventDefault() {}});

async function run() {
  plan("Ratio").value = "16:9";
  plan("Idea").value = "Chiếc chuông";
  for (const file of ["plan.js", "github.js"]) vm.runInContext(read(file), ctx, {filename: file});
  await flush();
  assert(!calls.some(c => c.url.startsWith(api)), "No scans on page load");
  assert(!plan("Voice").options.some(o => o.value === "piper"));
  disconnected = true;
  await $("Open").onclick();
  assert.match($("Error").textContent, /kết nối/);
  disconnected = false;
  await $("Refresh").onclick();
  assert($("Dialog").open);
  assert.equal($("Projects").children.filter(c => c.tag === "button").length, 11);
  assert.equal($("Choose").options.length, 4);
  assert.equal($("Model").value, "b");
  $("Model").value = "a";
  await submit("Ollama");
  await flush();
  assert.deepEqual(posts()[0], {url: api + "/ollama/model", body: {model: "a"}});
  assert.equal(plan("Provider").value, "ollama");
  choose("webui");
  assert.equal($("External").href, "http://127.0.0.1:3000");

  choose("piper");
  assert($("Actions").hidden && $("Setup").open && !$("Install").hidden);
  await $("Install").onclick();
  await $("All").onclick();
  assert.equal(posts().length, 1, "Installation and source downloads need consent");
  accept = true;
  await $("All").onclick();
  assert.deepEqual(posts().at(-1), {url: api + "/setup/all", body: {action: "source"}});
  assert.match($("Error").textContent, /Thiếu dung lượng/);
  await $("Install").onclick();
  assert.deepEqual(posts().at(-1), {url: api + "/setup/piper", body: {action: "install"}});
  assert($("Actions").disabled);
  assert.equal($("Progress").value, 30);
  $("Close").onclick();
  await $("Open").onclick();
  assert($("Actions").disabled, "Restored the active job on reopen");
  piper.ready = true;
  catalog.job.status = "completed";
  await timer();
  await flush();
  assert(plan("Voice").options.some(o => o.value === "piper"));
  assert(!$("Actions").hidden && !$("Actions").disabled);
  $("Go").onclick();
  await flush();
  assert.equal(plan("Voice").value, "piper");
  assert.equal(plan("Idea").value, "Chiếc chuông");

  // A Nano install already exists. Turbo must remain discoverable even with
  // setup collapsed, and visiting the Podcast shortcut must not install it.
  const before = posts().length;
  await dom.get("listenSetupVoices").onclick();
  assert.equal($("Choose").value, "vieneu");
  assert($("Dialog").open && !$("Setup").open && $("Install").hidden);
  assert(!$("Podcast").hidden && !$("InstallTurbo").hidden);
  assert(html.indexOf('id="ghInstallTurbo"') < html.indexOf('id="ghSetup"'));
  assert.equal(posts().length, before);
  accept = false;
  await $("InstallTurbo").onclick();
  assert.equal(posts().length, before);
  assert.match(confirmations.at(-1), /VieNeu v3 Turbo.*MOSS.*Internet.*dung lượng.*Nano/);
  accept = true;
  await $("InstallTurbo").onclick();
  assert.deepEqual(posts().at(-1), {url: api + "/setup/vieneu", body: {action: "install-turbo"}});
  assert($("InstallTurbo").disabled && $("Install").disabled);
  await $("InstallTurbo").onclick();
  assert.equal(posts().length, before + 1);
  Object.assign(vieneu, {turbo_ready: true, can_install_turbo: false});
  catalog.job.status = "completed";
  await timer();
  await flush();
  assert(!$("Podcast").hidden && $("InstallTurbo").hidden);
  assert.match($("TurboState").textContent, /Đã có VieNeu Turbo/);
  assert(vieneu.ready && $("Install").hidden);
  await $("InstallTurbo").onclick();
  assert.equal(posts().length, before + 1, "Never reinstall an existing Turbo model");
  // Fresh machine with neither model installed.
  Object.assign(vieneu, {ready: false, can_install: true, turbo_ready: false, can_install_turbo: true});
  await $("Refresh").onclick();
  assert($("Setup").open && !$("Install").hidden && !$("InstallTurbo").hidden);
  assert($("Actions").hidden && !$("Podcast").hidden);
  choose("piper");
  assert($("Podcast").hidden && $("InstallTurbo").hidden);
  await $("InstallTurbo").onclick();
  assert.equal(posts().length, before + 1, "Do not route Turbo through another project");
  $("Close").onclick();

  await $("Open").onclick();
  $("Choose").value = "comfyui";
  $("Choose").onchange();
  await submit("Comfy");
  assert.equal(posts().at(-1).url, api + "/images/comfyui");
  assert.deepEqual(Object.fromEntries(posts().at(-1).body), {prompt: "Chiếc chuông", checkpoint: "image.safetensors", ratio: "16:9"});
  assert.equal($("Preview").src, media.url);
  choose("iopaint");
  $("File").files = [new Blob(["photo"], {type: "image/png"})];
  await $("File").onchange();
  assert(!$("BrushTools").hidden);
  await submit("Image");
  assert.match($("Error").textContent, /Tô vùng/);
  $("MaskCanvas").onpointerdown({button: 0, pointerId: 1, clientX: 5, clientY: 5});
  $("MaskCanvas").onlostpointercapture();
  await submit("Image");
  assert.equal(posts().at(-1).url, api + "/images/iopaint");
  assert.equal(posts().at(-1).body.get("mask").type, "image/png");
  $("Method").value = "mask";
  $("Method").onchange();
  assert($("Mask").required);
  choose("upscayl");
  assert(!$("Mask").required);
  $("Scale").value = "4";
  await submit("Image");
  assert.equal(posts().at(-1).url, api + "/images/upscayl");
  assert.equal(posts().at(-1).body.get("scale"), "4");

  choose("moneyprinter");
  accept = false;
  await submit("Money");
  assert.equal(posts().at(-1).url, api + "/images/upscayl");
  accept = true;
  await submit("Money");
  assert.deepEqual(posts().at(-1), {url: api + "/video/moneyprinter", body: {idea: "Chiếc chuông", ratio: "16:9"}});
  Object.assign(catalog.job, {status: "failed", message: "Hết hạn mức"});
  await timer();
  assert.match($("Error").textContent, /Hết hạn mức/);
  choose("remotion");
  await flush();
  assert.deepEqual(plan("History").options.length, 3);
  assert.equal($("Plan").options.length, 1);
  await submit("Remotion");
  assert.deepEqual(posts().at(-1), {url: api + "/video/remotion", body: {plan_id: "full"}});
  Object.assign(catalog.job, {status: "completed", ...media});
  await timer();
  assert.equal($("Watch").href, media.url);
  assert.equal($("Download").href, media.url + "&download=true");
  assert($("Preview").hidden);

  choose("whisper");
  assert($("Source").hidden);
  $("Go").onclick();
  await $("Open").onclick();
  choose("autoeditor");
  $("Go").onclick();
  assert.deepEqual(jumps, ['[data-ws="translator"]', '[data-ws="editor"]']);
  assert(!posts().some(c => !c.url.startsWith(api)), "No paid Muse request from GitHub tools");
}
run().catch(err => { console.error(err); process.exitCode = 1; });
