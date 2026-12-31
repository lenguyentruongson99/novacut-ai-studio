// Isolated-world content script. Only the extension worker can start an action.
// No site session data, internal API calls, media URLs or downloads cross this boundary.
(() => {
  "use strict";
  if (window.top !== window) return;
  const runtime = chrome.runtime;
  const worker = runtime.getURL("worker.js");
  const used = new Set();
  let active, busy = false;
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  const fail = error => ({ok: false, error});
  const ok = {ok: true};
  const wrongSite = "Không đúng trang. Hãy mở Muse hoặc dự án video trong Google Flow rồi thử lại.";
  const blocked = "Trang đang yêu cầu đăng nhập hoặc xác minh. Hãy tự hoàn tất trên trang và kiểm tra lại.";
  const changed = "Ô mô tả đã thay đổi. Hãy kiểm tra nội dung và tự bấm tạo trên trang.";
  const noButton = "Không tìm thấy nút tạo video rõ ràng. Hãy chọn chế độ video và tự bấm tạo trên trang.";
  const buttons = 'button, [role="button"], input[type="submit"]';
  const editors = 'textarea, [contenteditable="true"], [contenteditable=""], [contenteditable="plaintext-only"]';

  function onSite(site) {
    if (site === "muse_web") return ["https://muse.ai", "https://www.muse.ai"].includes(location.origin);
    if (site !== "flow_web") return false;
    return location.origin === "https://flow.google.com" ||
      (location.origin === "https://labs.google" && /^\/fx\/(?:[a-z-]+\/)?tools\/flow(?:\/|$)/i.test(location.pathname));
  }
  const plain = text => (text || "").toLowerCase().normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").replace(/[^a-z0-9]+/g, " ").trim();
  const attr = (node, name) => node.getAttribute(name) || "";
  const list = (root, selector) => Array.from(root.querySelectorAll(selector));
  function visible(el) {
    if (!el.isConnected || el.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
    const box = el.getBoundingClientRect();
    if (box.width < 1 || box.height < 1 || box.right <= 0 || box.bottom <= 0 ||
        box.left >= innerWidth || box.top >= innerHeight) return false;
    for (let parent = el; parent; parent = parent.parentElement) {
      const css = getComputedStyle(parent);
      if (css.display === "none" || css.visibility !== "visible" || Number(css.opacity) === 0) return false;
    }
    return true;
  }
  function accessible(el) {
    if (el.matches(":disabled") || el.closest('[aria-disabled="true"]') || !visible(el)) return false;
    const r = el.getBoundingClientRect();
    const x = (Math.max(r.left, 0) + Math.min(r.right, innerWidth)) / 2;
    const y = (Math.max(r.top, 0) + Math.min(r.bottom, innerHeight)) / 2;
    return el.contains(document.elementFromPoint(x, y));
  }
  function authWall() {
    if (/\/(?:login|sign-?in|captcha|verify|auth)(?:\/|$)/i.test(location.pathname)) return true;
    const markers = 'input[type="password"], input[autocomplete="one-time-code"], [id*="captcha" i], ' +
      '[class*="captcha" i], [class*="turnstile" i], iframe[title*="challenge" i], iframe[title*="captcha" i]';
    if (list(document, markers).some(visible)) return true;
    const login = /\b(sign in|log in|login|sign up|dang nhap|dang ky|captcha|verify you are human|verify your identity|xac minh ban|toi khong phai la nguoi may)\b/;
    return list(document, 'button, a, [role="button"], h1, h2, [role="heading"], [role="alert"]').some(el =>
      visible(el) && !el.closest(editors) && login.test(plain(attr(el, "aria-label") + " " + el.innerText)));
  }
  function label(el) {
    const parts = ["aria-label", "placeholder", "aria-placeholder", "data-placeholder", "title"].map(k => attr(el, k));
    for (const id of attr(el, "aria-labelledby").split(/\s+/).filter(Boolean)) {
      const node = document.getElementById(id);
      if (node && !node.contains(el)) parts.push(node.innerText);
    }
    for (const node of el.labels || []) parts.push(node.innerText);
    return plain(parts.join(" "));
  }
  function hint(el) {
    const parts = [label(el)];
    for (const node of list(el, "[data-placeholder], [data-slate-placeholder]")) {
      parts.push(attr(node, "data-placeholder"));
      if (node.hasAttribute("data-slate-placeholder")) parts.push(node.textContent);
    }
    return plain(parts.join(" "));
  }
  function promptBox(prepared) {
    const found = list(document, editors).filter(el => {
      if (el.tagName !== "TEXTAREA" && !el.isContentEditable) return false;
      if (el.readOnly || el.closest('[aria-readonly="true"], [role="search"]') || !visible(el)) return false;
      // Slate removes its placeholder on input. Its original hint remains
      // valid only for the exact same DOM node, never a replacement field.
      const text = hint(el) || (el === prepared?.el ? prepared.hint : "");
      if (/\b(password|mat khau|search|tim kiem|comment|binh luan|email|negative|loai tru|exclude|api key|token|support|feedback|issue|problem|phan hoi|su co)\b/.test(text)) return false;
      return /\b(prompt|what (would you like|do you want) to (make|create|generate)|ban muon tao|nhap lenh)\b/.test(text) ||
        (/\b(describe|description|mo ta)\b/.test(text) && /\b(video|scene|clip|motion|phim|canh|chuyen dong)\b/.test(text));
    });
    if (found.length > 1) return fail("Có nhiều ô mô tả. Hãy chỉ mở một ô tạo video, hoặc tự dán nội dung trên trang.");
    if (!found.length || !accessible(found[0])) return fail("Không thấy ô mô tả video có thể nhập. Hãy mở trình tạo video, đưa ô nhập vào màn hình hoặc tự dán mô tả.");
    return {ok: true, el: found[0]};
  }
  // Read only the confirmed editor. Slate markers and empty ProseMirror line
  // breaks are presentation details, not prompt text.
  function read(el) {
    if (el.tagName === "TEXTAREA") return el.value;
    function text(node) {
      if (node.nodeType === Node.TEXT_NODE) return node.nodeValue;
      if (node.nodeType !== Node.ELEMENT_NODE || node.matches("[data-slate-placeholder], [data-slate-zero-width], br.ProseMirror-trailingBreak")) return "";
      if (node.tagName === "BR") return "\n";
      let result = "", block = false;
      for (const child of node.childNodes) {
        const nextBlock = child.nodeType === Node.ELEMENT_NODE && child.matches("p, div, li");
        if (block || (result && nextBlock)) result += "\n";
        result += text(child);
        block = nextBlock;
      }
      return result;
    }
    return text(el).replace(/\u00a0/g, " ");
  }
  const matches = (el, prompt) => read(el) === prompt.replace(/\r\n?/g, "\n");
  function fill(el, prompt) {
    if (matches(el, prompt)) return true;
    if (read(el).trim() || el.querySelector('img, video, audio, iframe, input, [data-slate-void]')) return false;
    el.focus({preventScroll: true});
    if (document.activeElement !== el || !accessible(el) || read(el).trim()) return false;
    if (el.tagName === "TEXTAREA") {
      // Use the native setter so controlled textarea components see the input.
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(el, prompt);
      el.dispatchEvent(new InputEvent("input", {bubbles: true, composed: true, inputType: "insertText", data: prompt}));
    } else {
      // Keep editor-owned DOM intact. Insert only at a caret in this empty field.
      const start = el.querySelector('[data-slate-zero-width], p') || el;
      const range = document.createRange();
      range.selectNodeContents(start);
      range.collapse(true);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      if (!el.contains(selection.anchorNode) || document.activeElement !== el) return false;
      document.execCommand("insertText", false, prompt);
    }
    return true;
  }

  const video = /\b(video|clip|phim|veo)\b/;
  const action = /^(?:create|generate|make|tao)(?: (?:a |new |doan )?(?:video|clip|phim))?$/;
  function videoMode(s, zone) {
    const modes = list(zone, '[aria-selected="true"], [aria-pressed="true"], [role="combobox"]').filter(visible);
    const choices = list(zone, '[aria-haspopup="listbox"], [aria-haspopup="menu"]').filter(visible)
      .map(n => plain(n.innerText)).filter(t => /^(veo \d|(?:text|frames|ingredients) to video\b|video$|image$|tao (video|anh)$)/.test(t));
    const selection = plain([...choices, ...modes.map(n => attr(n, "aria-label") + " " + n.innerText)].join(" "));
    if (!/\b(?:image to video|anh thanh video)\b/.test(selection) &&
        /\b(images?|photo|anh|hinh anh)\b/.test(selection)) return "other";
    return video.test(selection) || video.test(s.hint) || video.test(label(zone)) ? "video" : "unknown";
  }
  function generateButton(s) {
    const el = s.el;
    const form = el.closest("form");
    let zone = form;
    if (!zone) {
      let parent = el.parentElement;
      for (let i = 0; parent && i < 7 && !parent.matches("body, html, main, [role=main]"); i++, parent = parent.parentElement) {
        const scope = plain(label(parent) + " " + attr(parent, "data-testid") + " " + attr(parent, "class"));
        if (parent.matches('[role="form"]') || /\b(prompt|composer)\b/.test(scope)) {
          zone = parent;
          break;
        }
        if (i < 4 && parent.getBoundingClientRect().height <= 440 && list(parent, buttons).length <= 10) zone = parent;
      }
    }
    if (!zone) return fail(noButton);
    const mode = videoMode(s, zone);
    if (mode === "other") return fail(noButton);
    const candidates = list(zone, buttons).filter(btn => {
      if (btn.tagName === "INPUT" && btn.type !== "submit") return false;
      if (!visible(btn) || btn.closest("form") !== form || btn.hasAttribute("form") ||
          el.contains(btn) || btn.closest('a, [role="menuitem"]') || btn.hasAttribute("formaction") ||
          (btn.hasAttribute("aria-haspopup") && attr(btn, "aria-haspopup") !== "false")) return false;
      const text = plain(btn.tagName === "INPUT" ? btn.value : btn.innerText)
        .replace(/\b(arrow forward|arrow upward|auto awesome|play arrow|videocam|send)\b/g, "").trim();
      const names = [plain(attr(btn, "aria-label")), plain(attr(btn, "title")), text].filter(Boolean);
      return names.length && names.every(name => action.test(name)) &&
        (names.some(name => video.test(name)) || mode === "video");
    });
    if (candidates.length > 1) return fail("Có nhiều nút tạo video. Hãy tự chọn nút phù hợp trên trang.");
    return {ok: true, btn: candidates[0]};
  }
  function rememberVideos(state) {
    for (const video of list(document, "video")) state.before.add(video);
  }
  async function prepare(msg) {
    if (used.has(msg.job)) return fail("Lượt tạo này đã dùng. Hãy kiểm tra kết quả trên trang.");
    active = null;
    const box = promptBox();
    if (!box.ok) return box;
    const state = {...msg, path: location.pathname, el: box.el, hint: hint(box.el), before: new Set(), generated: false};
    rememberVideos(state);
    if (!fill(box.el, msg.prompt)) return fail("Ô mô tả đang có nội dung hoặc không thể nhập. Hãy giữ nội dung cần thiết rồi tự dán mô tả.");
    await delay(100);
    if (!onSite(msg.site) || state.path !== location.pathname) return fail(wrongSite);
    if (authWall()) return fail(blocked);
    const after = promptBox(state);
    if (!after.ok) return after;
    if (after.el !== box.el || !matches(after.el, msg.prompt)) return fail(changed);
    active = state;
    return ok;
  }
  async function generate(s) {
    if (used.has(s.job)) return fail("Đã xử lý lượt này. Hãy kiểm tra trên trang trước khi tạo thêm.");
    used.add(s.job);
    // The provider may render/enable its button shortly after processing input.
    // Wait for a single stable target; never re-click on timeout or any error.
    let previous;
    const deadline = Date.now() + 3500;
    for (let step = 0; step < 13 && Date.now() < deadline; step++) {
      if (!onSite(s.site) || location.pathname !== s.path) return fail(wrongSite);
      if (authWall()) return fail(blocked);
      const box = promptBox(s);
      if (!box.ok) return box;
      if (box.el !== s.el || !matches(box.el, s.prompt)) return fail(changed);
      const found = generateButton(s);
      if (!found.ok) return found;
      const button = found.btn;
      if (button && accessible(button)) {
        if (previous === button) {
          rememberVideos(s);
          button.click();
          s.generated = true;
          return ok;
        }
        previous = button;
      } else previous = null;
      await delay(100);
    }
    return fail(noButton);
  }
  async function handle(msg) {
    if (!msg || !["prepare", "generate", "result"].includes(msg.op) ||
        typeof msg.job !== "string" || !msg.job.trim() || typeof msg.prompt !== "string" || !msg.prompt.trim()) {
      return fail("Thông tin cảnh không hợp lệ. Hãy quay lại NovaCut.");
    }
    if (!onSite(msg.site)) return fail(wrongSite);
    if (msg.op !== "generate" && authWall()) return fail(blocked);
    if (msg.op === "prepare") return prepare(msg);
    if (!active || active.job !== msg.job || active.prompt !== msg.prompt || active.site !== msg.site) {
      return fail("Chưa xác nhận đúng cảnh và mô tả. Hãy kiểm tra trong NovaCut.");
    }
    if (msg.op === "generate") return generate(active);
    if (!active.generated) return fail("Chưa bấm tạo cảnh này. Hãy kiểm tra trên trang.");
    const ready = list(document, "video").some(v => !active.before.has(v) && visible(v) &&
      !v.error && v.readyState >= 2 && v.videoWidth > 0 && v.videoHeight > 0);
    return {ok: true, ready};
  }
  runtime.onMessage.addListener((msg, sender, reply) => {
    if (sender?.id !== runtime.id || sender.tab || sender.documentId ||
        (sender.url && sender.url !== worker) || (sender.origin && sender.origin !== "chrome-extension://" + runtime.id)) return false;
    if (busy) { reply(fail("Đang xử lý một yêu cầu. Hãy kiểm tra trên trang.")); return false; }
    busy = true;
    handle(msg).catch(() => fail("Không thể xác nhận giao diện. Hãy kiểm tra và tự thao tác trên trang."))
      .then(response => { busy = false; reply(response); });
    return true;
  });
})();
