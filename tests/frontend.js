// Offline smoke test for event binding and state changes. No network or real credentials.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = file => fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8");
const html = read("index.html");

class Element {
  value = "";
  files = [];
  children = [];
  style = {};
  dataset = {};
  listeners = {};
  classes = new Set();
  classList = {
    add: name => this.classes.add(name),
    remove: name => this.classes.delete(name),
    toggle: (name, active) => active ? this.classes.add(name) : this.classes.delete(name),
    contains: name => this.classes.has(name),
  };
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ??= []).push(fn); }
  emit(name) { this.listeners[name].forEach(fn => fn({ target: this, currentTarget: this })); }
  appendChild(child) { this.children.push(child); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  checkValidity() { return true; }
  get options() { return this.children; }
  set innerHTML(value) { this.children = []; this.html = value; }
  querySelector() { return new Element(); }
  querySelectorAll() { return []; }
}

const elements = new Map();
for (const [, id] of html.matchAll(/\sid="([^"]+)"/g)) {
  assert(!elements.has(id), "Duplicate ID " + id);
  elements.set(id, new Element());
}
function get(id) {
  assert(elements.has(id), "Missing ID " + id);
  return elements.get(id);
}

const navItems = key => Array.from(html.matchAll(new RegExp('<button [^>]*data-' + key + '="([^"]+)"[^>]*>', 'g')), match => {
  const button = new Element();
  button.dataset[key] = match[1];
  if (match[0].includes('aria-pressed="true"')) button.classList.add("active");
  return button;
});
const rooms = navItems("ws"), creatorTabs = navItems("ctab");
const panes = (items, key, prefix) => items.map(item => {
  const id = prefix + item.dataset[key];
  return Object.assign(get(id), {id});
});
// Model the two independent disclosure groups used by the translator and editor.
const panelButtons = Array.from(html.matchAll(/<button [^>]*data-toggle-panels[^>]*>/g), () => new Element());
assert.equal(panelButtons.length, 2);
const translation = [get("trFramePanel"), get("trSpeechPanel")];
const editing = [get("edLogoPanel"), get("edFramePanel"), get("edAudioPanel")];
[translation, editing].forEach((group, i) => {
  panelButtons[i].closest = selector => {
    assert.equal(selector, ".ws-pane");
    return {querySelectorAll: target => target === ".tool-panel" ? group : []};
  };
});
const navNodes = {
  "[data-toggle-panels]": panelButtons,
  ".super-nav .ws-btn": rooms,
  ".ws-pane": panes(rooms, "ws", "ws-"),
  "[data-ctab]": creatorTabs,
  ".ctab-pane": panes(creatorTabs, "ctab", ""),
};

const context = {
  document: Object.assign(new Element(), { getElementById: get, createElement: () => new Element(), querySelectorAll: selector => navNodes[selector] || [] }),
  window: new Element(), Option: Element,
  fetch: () => new Promise(() => {}), // leave startup requests pending
  MutationObserver: class { observe() {} },
  setInterval() {}, setTimeout() {}, clearTimeout() {}, URL, console,
};
const script = read("app.js").replace("  boot()", `
  globalThis.ui = {state, renderVaultGrid, storyCredentials, buildDanceRequestPayload,
    ensureOptionInSelect, selectDramaUrl, checkedRequest, loadDramaBatches, collectTranslateOptions, watchJobResult,
    loadTelegramHub, saveTelegramConfig};
  boot()`);
vm.runInNewContext(script, context, {filename: "app.js"});
vm.runInNewContext(read("muse.js").replace("  onVisibility();", "  globalThis.showAssembly = showAssembly; onVisibility();"), context, {filename: "muse.js"});
const ui = context.ui;
assert.equal(panelButtons[0].textContent, "Mở tất cả");
assert.equal(panelButtons[1].textContent, "Mở tất cả");
get("edTopHookInput").value = "Nội dung đang chỉnh";
panelButtons[1].emit("click");
assert(editing.every(panel => panel.open));
panelButtons[1].emit("click");
assert(editing.every(panel => !panel.open));
panelButtons[0].emit("click");
assert(translation.every(panel => panel.open));
assert(editing.every(panel => !panel.open));
panelButtons[0].emit("click");
assert(translation.every(panel => !panel.open));
editing[0].open = true;
editing[0].emit("toggle");
assert.equal(panelButtons[1].textContent, "Thu gọn tất cả");
assert.equal(get("edTopHookInput").value, "Nội dung đang chỉnh");
get("edTopHookInput").value = "";
const completed = { status: "completed", copies: 1, succeeded: 6, total: 6 };
context.showAssembly({...completed, succeeded: 5});
assert(get("museAssembly").hidden);
context.showAssembly({...completed, copies: 2});
assert(get("museJoin").hidden);
context.showAssembly(completed);
assert(!get("museJoin").hidden && get("museJoined").hidden);
context.showAssembly({...completed, assembly: {status: "running", progress: 32, message: "Đang ghép"}});
assert(get("museJoin").hidden && get("museJoinMessage").textContent.includes("32%"));
context.showAssembly({...completed, assembly: {status: "completed", url: "/film.mp4"}});
assert(!get("museJoined").hidden);
assert.equal(get("museWatchFilm").href, "/film.mp4");
assert.equal(get("museSaveFilm").href, "/film.mp4?download=true");

const activeButton = (items, key) => items.filter(item => item.classList.contains("active")).map(item => item.dataset[key]);
assert.equal(ui.state.currentWs, "creator");
assert.equal(ui.state.currentCreatorTab, "c-plan");
assert.deepEqual(activeButton(rooms, "ws"), ["creator"]);
assert.deepEqual(activeButton(creatorTabs, "ctab"), ["c-plan"]);
creatorTabs.find(b => b.dataset.ctab === "c-muse").emit("click");
assert.equal(get("ws-creator").dataset.tab, "c-muse");
assert(get("c-plan").classList.contains("hidden"));
assert(!get("c-muse").classList.contains("hidden"));
rooms.find(b => b.dataset.ws === "downloader").emit("click");
assert.deepEqual(activeButton(rooms, "ws"), ["downloader"]);
get("globalBackBtn").emit("click");
assert.deepEqual(activeButton(rooms, "ws"), ["creator"]);
assert.deepEqual(activeButton(creatorTabs, "ctab"), ["c-muse"]);
get("globalFwdBtn").emit("click");
assert.deepEqual(activeButton(rooms, "ws"), ["downloader"]);
get("studioHome").emit("click");
assert.deepEqual(activeButton(rooms, "ws"), ["creator"]);
assert.deepEqual(activeButton(creatorTabs, "ctab"), ["c-plan"]);
assert(!get("c-plan").classList.contains("hidden"));

get("museBase").value = "http://127.0.0.1:1412";
get("museKey").value = "old";
get("museBase").oninput();
assert.equal(get("museKey").value, "");
get("museModel").value = "muse-video";
get("musePrompts").value = "first\n\nsecond";
get("museCopies").value = "500";
get("museForm").oninput();
assert.equal(get("museStart").disabled, false);
get("museCopies").value = "501";
get("museForm").oninput();
assert.equal(get("museStart").disabled, true);

ui.state.vaultFiles = Array.from({length: 1000}, (_, i) => ({
  name: "clip-" + i + ".mp4", media_type: "video", subfolder: "Muse",
}));
ui.renderVaultGrid();
assert.equal(get("vaultGrid").children.length, 24);
get("vaultNextBtn").emit("click");
assert.match(get("vaultPageLabel").textContent, /25–48 \/ 1000/);
get("vaultSearchInput").value = "clip-999";
get("vaultSearchInput").emit("input");
assert.equal(get("vaultGrid").children.length, 1);
assert.equal(get("vaultPagination").hidden, true);

get("edVideoFileInput").value = "stale.mp4";
ui.ensureOptionInSelect(get("edVaultVideoSelect"), "new.mp4", "New");
assert.equal(get("edVideoFileInput").value, "");
get("spBgmFileInput").value = "stale.mp3";
get("spBgmVaultSelect").value = "new.mp3";
get("spBgmVaultSelect").emit("change");
assert.equal(get("spBgmFileInput").value, "");
get("dhAutoVideoFileInput").value = "stale.mp4";
get("dhAutoVaultSelect").value = "older.mp4";
ui.selectDramaUrl("new");
assert.equal(get("dhAutoUrlInput").value, "new");
assert.equal(get("dhAutoVideoFileInput").value, "");
assert.equal(get("dhAutoVaultSelect").value, "");

const engine = get("translationEngineSelect");
engine.value = "deepseek";
engine.emit("change");
get("apiKeyInput").value = "deepseek";
assert.equal(ui.collectTranslateOptions().api_base_url, "https://api.deepseek.com/v1");
get("apiBaseUrlInput").emit("input");
assert.equal(get("apiKeyInput").value, "");
get("apiKeyInput").value = "deepseek";
engine.value = "gemini";
engine.emit("change");
assert.equal(get("apiKeyInput").value, "");
get("apiKeyInput").value = "gemini";
assert.equal(ui.collectTranslateOptions().api_key, "gemini");
assert.equal(ui.collectTranslateOptions().api_base_url, undefined);
for (const mode of ["auto", "free"]) {
  engine.value = mode;
  const opts = ui.collectTranslateOptions();
  for (const key of ["api_key", "api_model", "api_base_url"]) assert(!(key in opts));
}

get("storyVideoEngineSelect").value = "veo3";
get("storyVideoEngineSelect").emit("change");
assert(get("creatorLegacyCloudFields").classList.contains("hidden"));
get("creatorCloudKeyInput").value = "legacy-key";
get("creatorEndpointInput").value = "legacy-endpoint";
get("storyAspectSelect").value = "16:9";
get("hubGeminiKeyInput").value = "gemini-key";
get("museVeoProject").value = "test-project";
get("museVeoToken").value = "test-oauth";
get("museVeoModel").value = "veo-3.1-fast-generate-001";
get("museVeoConcurrency").value = "1";
let paidWarning = "";
context.confirm = warning => { paidWarning = warning; return false; };
assert.equal(ui.storyCredentials(2), null);
assert.match(paidWarning, /2 video × 8/);
assert.match(paidWarning, /test-project/);
assert(!paidWarning.includes("test-oauth"));
context.confirm = () => true;
assert.deepEqual({...ui.storyCredentials(2)}, {
  veo_project: "test-project", veo_token: "test-oauth", veo_model: "veo-3.1-fast-generate-001"
});
get("storyVideoEngineSelect").value = "kling_cloud";
get("storyVideoEngineSelect").emit("change");
assert.equal(get("creatorCloudKeyInput").value, "");
get("creatorCloudKeyInput").value = "story";
assert.equal(ui.storyCredentials().muse_model_endpoint, null);
assert.equal(ui.storyCredentials().gemini_api_key, undefined);
assert.equal(ui.buildDanceRequestPayload().gemini_api_key, undefined);
assert.equal(ui.buildDanceRequestPayload().veo_token, undefined);
assert.equal(ui.buildDanceRequestPayload().muse_api_key, null);

async function checkRequests() {
  // Rejecting a charge must stop all four legacy workflows, even batch previews.
  const sends = [];
  const warnings = [];
  context.fetch = async (path, options) => {
    sends.push({path, options});
    return {ok: false, json: async () => ({detail: "rejected"})};
  };
  context.FormData = class {
    append(name, value) { this[name] = value; }
  };
  ui.state.cfg = {cooking_presets: [{id: "kim_anh_lunchbox", steps: [{}, {}, {}]}]};
  ui.state.aiScenes = [{veo3_prompt: "First"}, {veo3_prompt: "Second"}];
  get("storyVideoEngineSelect").value = "veo3";
  get("danceMotionModeSelect").value = "veo3_dance";
  get("danceFalKeyInput").value = "fal-key";
  get("danceHfTokenInput").value = "hf-token";
  get("cookMotionEngineSelect").value = "veo3";
  get("mcCloudModeSelect").value = "veo3_talk";
  get("batchDanceUrlsInput").value = "first\nsecond";
  const render = async id => {
    const button = get(id);
    await button.listeners.click[0]({currentTarget: button, target: button});
    assert(!button.disabled);
  };
  context.confirm = message => { warnings.push(message); return false; };
  for (const id of ["createStoryMovieBtn", "createDanceBtn", "createCookingBtn", "createMcBtn", "runBatchDanceBtn"]) {
    await render(id);
  }
  assert.equal(sends.length, 0);
  assert.equal(warnings.length, 5);
  assert.match(warnings[1], /2 video × 6/);
  assert.match(warnings[2], /3 video × 6/);
  assert.match(warnings[3], /1 video × 8/);
  assert.match(warnings[4], /4 video × 6/);
  context.confirm = () => true;
  for (const id of ["createStoryMovieBtn", "createDanceBtn", "createCookingBtn", "createMcBtn"]) {
    await render(id);
  }
  assert.deepEqual(sends.map(call => call.path), ["story", "dance", "cooking", "talking"].map(name => "/api/creator/" + name));
  for (const {options} of sends) {
    const request = JSON.parse(options.body.request_json || options.body);
    assert.equal(request.veo_project, "test-project");
    assert.equal(request.veo_token, "test-oauth");
    assert.equal(request.veo_model, "veo-3.1-fast-generate-001");
    assert.equal(request.gemini_api_key, undefined);
    assert.equal(request.api_key, undefined);
    assert.equal(request.hf_token, undefined);
    assert.equal(request.muse_api_key, undefined);
    if (request.motion_engine === "veo3") assert.equal(request.veo_clip_limit, 3);
  }

  context.fetch = async () => ({ ok: false, status: 409, json: async () => ({detail: "busy"}) });
  await assert.rejects(ui.checkedRequest("/fake", { method: "DELETE" }), /busy/);
  for (const id of ["trPickBigFileBtn", "narPickBigFileBtn", "edPickBigFileBtn", "spPickBigFileBtn", "openCapcutDirectBtn"]) {
    const btn = get(id);
    get("appToast").textContent = "";
    await btn.listeners.click[0]({currentTarget: btn, target: btn});
    assert.match(get("appToast").textContent, /busy/);
    assert(!btn.disabled);
  }
  const tg = { bot_token: "fake", default_chat_id: "-123", allowed_user_ids: "42", remote_bot_enabled: true };
  context.fetch = async () => ({ ok: true, json: async () => tg });
  await ui.loadTelegramHub();
  assert.equal(get("tgAllowedUsersInput").value, "42");
  const post = get("tgSendSelectedVidBtn");
  const send = () => post.listeners.click[0]({currentTarget: post});
  get("pubVideoSelect").value = "film.mp4";
  const calls = [];
  let ok = false;
  context.fetch = async (path, opts) => {
    calls.push({path, body: JSON.parse(opts.body)});
    return { ok, json: async () => ({detail: "error"}) };
  };
  for (const invalid of ["", "-123", "1,abc"]) {
    get("tgAllowedUsersInput").value = invalid;
    await send();
  }
  get("tgAllowedUsersInput").value = "42, 43, 42";
  get("tgChatIdInput").value = "";
  await send();
  assert.equal(calls.length, 0);
  get("tgChatIdInput").value = "-123";
  await send();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/telegram/config");
  assert.equal(calls[0].body.allowed_user_ids, "42,43");
  ok = true;
  await send();
  assert.equal(calls[2].path, "/api/telegram/send-media");
  assert.equal(calls[2].body.chat_id, "-123");

  const updates = [];
  let resolveFirst;
  context.fetch = () => new Promise(resolve => { resolveFirst = resolve; });
  const watch = url => ui.watchJobResult("ttsPoll", url, 800, () => {}, job => updates.push(job.id));
  watch("/first");
  context.fetch = async () => ({ ok: true, json: async () => ({id: "new", status: "completed"}) });
  watch("/second");
  resolveFirst({ ok: true, json: async () => ({id: "old", status: "completed"}) });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(updates, ["new"]);
  assert.equal(ui.state.ttsPoll, null);

  for (const status of ["running", "paused", "cancelled", "completed"]) {
    const batches = [{batch_id: "fake", status, items: [{status: "waiting"}]}];
    context.fetch = async () => ({ ok: true, json: async () => ({batches}) });
    await ui.loadDramaBatches();
    assert.equal(get("dhBatchesList").html.includes('data-act="post_next_now"'), status === "running");
  }
}

checkRequests().catch(err => {
  console.error(err);
  process.exitCode = 1;
});
