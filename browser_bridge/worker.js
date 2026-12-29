// The extension talks to visible controls in existing tabs. It never needs a
// provider token, downloaded cookie, password, debugger, or private endpoint.
"use strict";
const hosts = {
  muse_web: ["https://muse.ai/*", "https://www.muse.ai/*"],
  flow_web: ["https://flow.google.com/*", "https://labs.google/fx/*"]
};
const busy = new Set();
const failure = error => ({ok:false, error});
const studio = url => /^http:\/\/(?:127\.0\.0\.1|localhost):87(?:6[5-9]|7[0-4])\/(?:[?#].*)?$/.test(url);
const validTarget = (tab, site) => tab.id != null && !tab.discarded &&
  !tab.pendingUrl && (site === "muse_web" ? /^https:\/\/(?:www\.)?muse\.ai\// :
    /^https:\/\/(?:flow\.google\.com\/|labs\.google\/fx\/(?:[a-zA-Z-]+\/)?tools\/flow(?:\/|[?#]|$))/).test(tab.url);

async function task(req, sender) {
  if (sender.id !== chrome.runtime.id || !sender.tab || sender.frameId !== 0 ||
      !studio(sender.url) || !Object.hasOwn(hosts, req?.site) ||
      !["create","result","focus"].includes(req.op) || !/^[a-f0-9-]{36}$/.test(req.job) ||
      typeof req.prompt !== "string" || !req.prompt.trim() || req.prompt.length > 12000) {
    return failure("Yêu cầu không hợp lệ.");
  }
  const {site, job, prompt} = req;
  if (busy.has(site)) return failure("Đang thao tác trên tab tạo video. Hãy chờ.");
  busy.add(site);
  try {
    const tabs = (await chrome.tabs.query({url:hosts[site],windowId:sender.tab.windowId}))
      .filter(tab => validTarget(tab, site));
    if (!tabs.length) return failure("Mở trang bằng nút Đăng nhập trong cùng cửa sổ, chọn chế độ Video rồi quay lại NovaCut. Sau khi cài tiện ích, tải lại cả hai tab.");
    if (tabs.length !== 1) return failure("Có nhiều tab của dịch vụ. Chỉ giữ một tab tạo video trong cửa sổ NovaCut.");
    const tab = tabs[0];
    const key = "nc-" + site + "-" + tab.id;
    const active = (await chrome.storage.session.get(key))[key];
    const deliver = op => chrome.tabs.sendMessage(tab.id, {op,site,job,prompt}, {frameId:0});
    if (req.op === "focus") {
      await chrome.tabs.update(tab.id,{active:true});
      return {ok:true};
    }
    if (req.op === "result") {
      if (active?.job !== job) return failure("Tab đã thay đổi. Kiểm tra kết quả trên trang tạo video.");
      const current = await deliver("result");
      if (current?.ok && current.ready) await chrome.storage.session.remove(key);
      return current;
    }
    if (active && (active.job === job || Date.now()-active.time < 30000))
      return failure("Vừa chuyển một cảnh sang trang tạo video. Kiểm tra trang trước khi gửi thêm.");
    const prepared = await deliver("prepare");
    if (!prepared?.ok) return prepared || failure("Hãy kiểm tra ô mô tả trên trang tạo video.");
    // Store only an opaque marker before sending. Even a lost reply must never
    // trigger another billable click. The prompt stays out of storage.
    await chrome.storage.session.set({[key]:{job,time:Date.now()}});
    return await deliver("generate");
  } finally {
    busy.delete(site);
  }
}
chrome.runtime.onMessage.addListener((req,sender,reply)=>{
  task(req,sender).then(response=>reply(response || failure("Kiểm tra trang tạo video.")),
    ()=>reply(failure("Chưa xác nhận được thao tác. Kiểm tra tab tạo video trước khi thử lại và tải lại tab nếu vừa cài tiện ích.")));
  return true;
});
