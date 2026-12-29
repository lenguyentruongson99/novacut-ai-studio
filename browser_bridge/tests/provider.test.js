// Offline fixtures for the actual MV3 content script. No browser or provider requests.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../provider.js"), "utf8");
const id = "a".repeat(32);
const sender = {id, url: "chrome-extension://" + id + "/worker.js"};
const prompt = "A red train glides over the lake.";
const good = {ok: true};

function page(url = "https://muse.ai/studio", subframe = false) {
  let listener, focused, command = 0, tick = 0;
  const location = new URL(url);
  const scene = {delay: null, covered: null};
  const nodes = [];
  class Element {
    constructor(tag, attrs = {}, text = "") {
      this.tagName = tag.toUpperCase();
      this.nodeType = 1;
      this.attrs = attrs;
      this.childNodes = [];
      this.css = {display: "block", visibility: "visible", opacity: "1"};
      this.x = nodes.length * 10;
      this.clicks = 0;
      this.labels = [];
      if (text) this.content(text);
      nodes.push(this);
    }
    content(value) { this.childNodes = [{nodeType: 3, nodeValue: value, parentElement: this}]; }
    get textContent() { return this.childNodes.map(c => c.nodeValue ?? c.textContent).join(""); }
    get innerText() { return this.textContent; }
    get isConnected() { return this === document || !!this.parentElement?.isConnected; }
    get isContentEditable() { return this.attrs.contenteditable === "true"; }
    getAttribute(key) { return this.attrs[key] ?? null; }
    hasAttribute(key) { return key in this.attrs; }
    matches(selector) {
      return selector.split(",").some(part => {
        part = part.trim();
        if (part === ":disabled") return this.disabled;
        const match = /^(\w+)?(?:\.(\S+)|\[([\w-]+)(?:(\*?=)"?([^"\] ]*)"?\s*(i)?)?\])?$/.exec(part);
        assert(match, "Selector needs fixture support: " + part);
        const [, tag, cls, key, op, value, insensitive] = match;
        if (tag && this.tagName !== tag.toUpperCase()) return false;
        if (cls) return this.attrs.class?.split(" ").includes(cls);
        if (!key) return true;
        if (!op) return this.hasAttribute(key);
        const actual = this.getAttribute(key);
        if (actual === null) return false;
        const text = insensitive ? actual.toLowerCase() : actual;
        return op === "*=" ? text.includes(value) : text === value;
      });
    }
    closest(selector) { return this.matches(selector) ? this : this.parentElement?.closest(selector) || null; }
    querySelectorAll(selector) {
      return this.childNodes.flatMap(n => n.nodeType !== 1 ? [] :
        [...(n.matches(selector) ? [n] : []), ...n.querySelectorAll(selector)]);
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
    contains(n) { return !!n && (n === this || this.contains(n.parentElement)); }
    append(n) { this.childNodes.push(n); n.parentElement = this; return n; }
    add(tag, attrs, text) { return this.append(new Element(tag, attrs, text)); }
    getBoundingClientRect() {
      return {left: this.x, right: this.x + 8, top: 20, bottom: 60, width: 8, height: 40};
    }
    focus() { focused = this; }
    dispatchEvent(e) { this.oninput?.(e); }
    click() { this.clicks++; this.onclick?.(); }
  }
  class Textarea extends Element {
    constructor(placeholder) { super("textarea", {placeholder}); }
    get value() { return this.valueText || ""; }
    set value(v) { this.valueText = v; }
  }
  const selection = {removeAllRanges() {}, addRange(range) { this.anchorNode = range.node; }};
  const document = new Element("document");
  document.body = document.add("body");
  Object.defineProperty(document, "activeElement", {get: () => focused});
  document.getElementById = key => nodes.find(n => n.attrs.id === key);
  document.elementFromPoint = x => nodes.find(n => n.x + 4 === x && n !== scene.covered);
  document.createRange = () => ({selectNodeContents(node) { this.node = node; }, collapse() {}});
  document.execCommand = (type, _, value) => {
    assert.equal(type, "insertText");
    assert(focused.contains(selection.anchorNode));
    command++;
    // Slate removes the hint after insertion, and ProseMirror keeps paragraphs.
    focused.childNodes = [];
    for (const line of value.split("\n")) focused.add("p", {}, line);
    return true;
  };
  const win = {getSelection: () => selection};
  win.top = subframe ? {} : win;
  const runtime = {id, getURL: name => "chrome-extension://" + id + "/" + name,
    onMessage: {addListener(fn) { listener = fn; }}};
  vm.runInNewContext(source, {
    location, document, window: win, chrome: {runtime}, HTMLTextAreaElement: Textarea,
    Node: {TEXT_NODE: 3, ELEMENT_NODE: 1}, innerWidth: 1024, innerHeight: 600,
    InputEvent: class { constructor(type, args) { Object.assign(this, {type, ...args}); } },
    getComputedStyle: node => node.css,
    setTimeout(fn) { scene.delay?.(++tick); queueMicrotask(fn); },
  }, {filename: "provider.js"});
  const body = document.body, form = body.add("form");
  const site = /muse\.ai$/.test(location.hostname) ? "muse_web" : "flow_web";
  function send(op, extra = {}, from = sender) {
    return new Promise(resolve => {
      const msg = {op, job: "job01", prompt, site, ...extra};
      const keep = listener?.(msg, from, value => resolve(JSON.parse(JSON.stringify(value))));
      if (!keep) resolve(undefined);
    });
  }
  return Object.assign(scene, {
    body, form, location, send, commands: () => command,
    field: (hint = "Describe your video") => form.append(new Textarea(hint)),
    button: (text = "Generate video", attrs = {}) => form.add("button", attrs, text),
    video: () => Object.assign(body.add("video"), {videoWidth: 720, videoHeight: 1280, readyState: 4}),
  });
}

test("requires top frame, worker sender, correct provider, HTTPS origin and Flow path", async () => {
  assert.equal(await page("https://muse.ai/", true).send("prepare"), undefined);
  const p = page(), field = p.field();
  for (const source of [{id: "wrong"}, {...sender, tab: {id: 3}}, {...sender, documentId: "popup"},
    {...sender, url: "chrome-extension://" + id + "/other.js"}, {...sender, origin: "https://muse.ai"}]) {
    assert.equal(await p.send("prepare", {}, source), undefined);
  }
  assert.equal((await p.send("prepare", {site: "flow_web"})).ok, false);
  assert.equal((await p.send("prepare", {job: ""})).ok, false);
  assert.equal((await p.send("prepare", {prompt: "  "})).ok, false);
  assert.equal((await p.send("other")).ok, false);
  assert.equal(field.value, "");
  for (const url of ["http://muse.ai/", "https://muse.ai.example.com/", "https://flow.google.com.example.com/",
    "https://labs.google/fx/tools/flowing", "https://labs.google/fx/other?path=/tools/flow"]) {
    const tab = page(url), editor = tab.field();
    assert.equal((await tab.send("prepare")).ok, false);
    assert.equal(editor.value, "");
  }
  for (const url of ["https://www.muse.ai/creator", "https://flow.google.com/", "https://labs.google/fx/tools/flow",
    "https://labs.google/fx/vi/tools/flow/project/demo"]) {
    const tab = page(url);
    tab.field();
    assert.deepEqual(await tab.send("prepare"), good);
  }
});

test("controlled textarea, exact job pairing, delayed button, one click and only a new playable video", async () => {
  const p = page(), editor = p.field(), old = p.video();
  old.css.display = "none";
  let inputs = 0, button;
  editor.oninput = event => { if (event.type === "input" && event.bubbles) inputs++; };
  assert.equal((await p.send("generate")).ok, false);
  assert.deepEqual(await p.send("prepare"), good);
  assert.equal(editor.value, prompt);
  assert.equal(inputs, 1);
  assert.equal((await p.send("generate", {prompt: prompt + "!"})).ok, false);
  assert.equal((await p.send("generate", {job: "other"})).ok, false);
  assert.equal((await p.send("result")).ok, false);
  p.video();
  p.delay = () => { if (!button) button = p.button("Generate"); };
  const first = p.send("generate");
  assert.equal((await p.send("generate")).ok, false);
  assert.deepEqual(await first, good);
  assert.equal(button.clicks, 1);
  assert.equal((await p.send("generate")).ok, false);
  old.css.display = "block";
  const result = p.video();
  Object.defineProperty(result, "src", {get() { throw Error("No media URL access"); }});
  result.readyState = 1;
  assert.deepEqual(await p.send("result"), {ok: true, ready: false});
  result.readyState = 3;
  result.css.visibility = "hidden";
  assert.deepEqual(await p.send("result"), {ok: true, ready: false});
  result.css.visibility = "visible";
  assert.deepEqual(await p.send("result"), {ok: true, ready: true});
  assert.equal((await p.send("prepare")).ok, false);
  assert.deepEqual(await p.send("result"), {ok: true, ready: true});
  assert.equal(button.clicks, 1);
});

test("a non-form composer uses its own video mode and button, never the surrounding page", async () => {
  const p = page("https://flow.google.com/");
  const field = p.field("What would you like to create?");
  p.form.tagName = "DIV";
  p.form.attrs.class = "prompt-composer";
  p.button("Veo 3.1 Fast", {"aria-haspopup": "menu"});
  const submit = p.button("Create"), unrelated = p.body.add("button", {}, "Generate video");
  submit.disabled = true;
  assert.deepEqual(await p.send("prepare"), good);
  assert.equal(field.value, prompt);
  p.delay = () => { submit.disabled = false; };
  assert.deepEqual(await p.send("generate"), good);
  assert.equal(submit.clicks, 1);
  assert.equal(unrelated.clicks, 0);
});

test("Slate and ProseMirror support disappearing hints and multi-line prompts", async () => {
  for (const slate of [true, false]) {
    const p = page("https://labs.google/fx/en/tools/flow/project/test");
    const field = p.form.add("div", {contenteditable: "true", class: slate ? "slate" : "ProseMirror"});
    if (slate) {
      field.add("span", {"data-slate-placeholder": "true"}, "What do you want to create?");
      field.add("span", {"data-slate-zero-width": "z"}, "\uFEFF");
    } else {
      field.add("p", {"data-placeholder": "Mô tả cảnh"}).add("br", {class: "ProseMirror-trailingBreak"});
    }
    p.form.add("span", {"aria-selected": "true"}, "Veo 3.1");
    const button = p.button("arrow_forward", {"aria-label": "Tạo"});
    const opts = {prompt: "Cảnh hoàng hôn\nTrên mái nhà"};
    assert.deepEqual(await p.send("prepare", opts), good);
    assert.equal(p.commands(), 1);
    assert.deepEqual(await p.send("generate", opts), good);
    assert.equal(button.clicks, 1);
  }
});

test("never overwrite existing content, use unrelated fields, guess between prompts or bypass overlays", async () => {
  const p = page();
  p.field("Tìm kiếm video");
  p.field("Negative prompt");
  p.field("Describe a support issue");
  p.field().css.display = "none";
  const disabled = p.field();
  disabled.disabled = true;
  assert.equal((await p.send("prepare")).ok, false);
  disabled.attrs.hidden = "";
  const editor = p.field();
  editor.value = "Personal notes";
  assert.equal((await p.send("prepare")).ok, false);
  assert.equal(editor.value, "Personal notes");
  editor.value = "";
  const duplicate = p.field();
  assert.match((await p.send("prepare")).error, /nhiều ô/);
  duplicate.css.opacity = "0";
  p.covered = editor;
  assert.equal((await p.send("prepare")).ok, false);
  assert.equal(editor.value, "");
  p.covered = null;
  editor.oninput = () => { editor.value += " extra"; };
  assert.equal((await p.send("prepare")).ok, false);
});

test("never click when login, human challenge, changed page, edited prompt or ambiguous actions intervene", async () => {
  for (const block of [
    p => p.body.add("button", {}, "Sign in with Google"),
    p => p.body.add("iframe", {title: "reCAPTCHA"}),
    p => p.body.add("input", {type: "password"}),
    p => p.button("Tạo video"),
    (p, field) => { field.value += " edited"; },
    p => { p.location.pathname = "/other"; },
    p => { p.form.add("button", {"aria-selected": "true"}, "Images"); },
  ]) {
    const p = page(), field = p.field(), btn = p.button();
    assert.deepEqual(await p.send("prepare"), good);
    block(p, field);
    assert.equal((await p.send("generate")).ok, false);
    assert.equal(btn.clicks, 0);
  }
  const p = page(), field = p.field();
  const password = p.body.add("input", {type: "password"});
  Object.defineProperty(password, "value", {get() { throw Error("Do not read"); }});
  assert.match((await p.send("prepare")).error, /đăng nhập/);
  assert.equal(field.value, "");
});

test("billing, account and generic controls outside video mode are never valid generation buttons", async () => {
  const p = page();
  p.field("Enter a prompt");
  const buttons = [p.button("Nâng cấp"), p.button("Buy credits"), p.button("Upgrade", {"aria-label": "Generate video"}),
    p.button("Manage account"), p.button("Submit"), p.button("Create"), p.button("Create project"),
    p.button("Generate video", {"aria-haspopup": "dialog"}), p.body.add("button", {}, "Generate video")];
  assert.deepEqual(await p.send("prepare"), good);
  assert.match((await p.send("generate")).error, /nút tạo video/);
  assert(buttons.every(btn => btn.clicks === 0));
  const late = p.button();
  assert.equal((await p.send("generate")).ok, false);
  assert.equal(late.clicks, 0);
});

test("recheck after re-render and never repeat a click even when its handler fails", async () => {
  const p = page(), editor = p.field(), btn = p.button();
  assert.deepEqual(await p.send("prepare"), good);
  p.delay = () => { editor.value = "Another scene"; };
  assert.equal((await p.send("generate")).ok, false);
  assert.equal(btn.clicks, 0);
  p.delay = null;
  editor.value = prompt;
  const next = {job: "job02"};
  btn.onclick = () => { throw Error("Uncertain submission"); };
  assert.deepEqual(await p.send("prepare", next), good);
  assert.equal((await p.send("generate", next)).ok, false);
  assert.equal((await p.send("generate", next)).ok, false);
  assert.equal(btn.clicks, 1);
});
