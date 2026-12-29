(() => {
  "use strict";
  if (window.top !== window || !/^http:\/\/(?:127\.0\.0\.1|localhost):87(?:6[5-9]|7[0-4])\/(?:[?#].*)?$/.test(location.href)) return;
  const panel = document.getElementById("planWebFilm");
  if (!panel || document.title.indexOf("NovaCut") < 0) return;
  const pending = new Map();
  let running = false;
  function mount() {
    const prompt = panel.querySelector("#wfPrompt"), anchor = panel.querySelector("#wfLogin");
    if (!prompt || !anchor || panel.querySelector("#ncWebControls")) return;
    const box = document.createElement("div");
    box.id = "ncWebControls";
    const root = box.attachShadow({mode:"closed"});
    root.innerHTML = `<style>
      :host{display:block;margin-top:6px;color:#dbe9fc;font:14px/1.5 system-ui,sans-serif}
      section{padding:14px;border-radius:12px;background:#142a45;border:1px solid #355575}
      .actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
      button{cursor:pointer;border:1px solid #4a6684;background:#1d3856;color:#e5f1ff;border-radius:9px;padding:9px 12px;font:600 13px system-ui}
      button:first-child{background:#8ce3cc;border-color:#8ce3cc;color:#092c30}
      button:disabled{opacity:.5;cursor:progress}button:hover:not(:disabled){filter:brightness(1.15)}
      p{margin:5px 0;color:#bbcee6}output{display:block;margin-top:8px;color:#fff}
      output:empty{display:none}output.bad{color:#ffbcbc}
    </style><section><b>Tạo cảnh từ NovaCut</b>
    <p>Đăng nhập, chọn chế độ video, mô hình và tỉ lệ trên tab dịch vụ. Để trống ô mô tả rồi quay lại đây. Mỗi lần tạo có thể trừ lượt.</p>
    <div class="actions"><button type="button">Tạo video cho cảnh này</button><button type="button">Kiểm tra video</button><button type="button">Mở tab dịch vụ</button></div>
    <output aria-live="polite"></output></section>`;
    const out = root.querySelector("output");
    const buttons = [...root.querySelectorAll("button")];
    const show = (text,bad=false)=>{out.textContent=text;out.classList.toggle("bad",bad)};
    const current = () => {
      const site = ({"https://muse.ai/":"muse_web","https://flow.google.com/":"flow_web"})[anchor.href];
      const name = site === "muse_web" ? "Muse" : "Google Flow";
      const text = prompt.value.trim(), number = panel.querySelector("#wfShot")?.value;
      return {site, name, number, text, key:JSON.stringify([site,number,text])};
    };
    async function invoke(event, op) {
      if (!event.isTrusted || running || panel.hidden || !document.hasFocus()) return;
      const {site,name,number,text,key} = current();
      if (!site || !Number(number) || !text || !prompt.getClientRects().length)
        return show("Vui lòng chọn một cảnh đã có mô tả.",true);
      let job = pending.get(key);
      if (op === "create") {
        const question = (job ? "Đã thử gửi cảnh này. Tạo lại có thể mất thêm lượt.\n\n" : "") +
          "Gửi mô tả cảnh " + number + " sang " + name + " và bấm tạo một lần?\n" +
          "Dịch vụ có thể trừ lượt theo thiết lập đang chọn. Chỉ tiếp tục nếu tab đang ở chế độ video. Tiện ích chỉ gửi văn bản.\n\n" + text;
        if (!window.confirm(question) || current().key !== key) return;
        job = crypto.randomUUID();
        pending.set(key,job);
      } else if (op === "result" && !job) {
        return show("Chưa gửi cảnh này trong lần mở NovaCut hiện tại. Mở tab dịch vụ để kiểm tra.");
      }
      running = true;
      buttons.forEach(b=>b.disabled=true);
      show("Đang kiểm tra tab " + name + "…");
      try {
        const result = await chrome.runtime.sendMessage({op, site, prompt:text, job:job || crypto.randomUUID()});
        if (current().key !== key) return show("Bạn đã đổi cảnh. Kiểm tra cảnh " + number + " trên " + name + ".");
        if (!result?.ok) return show(result?.error || "Hãy kiểm tra tab dịch vụ trước khi gửi lại.", true);
        if (op === "focus") return show("");
        if (op === "create") return show("Đã bấm tạo cảnh " + number + " trên " + name + ". Bấm Kiểm tra video sau khi trang xử lý xong.");
        show(result.ready ? "Phát hiện video mới. Mở tab dịch vụ, kiểm tra và tải video rồi nhập vào cảnh " + number + "." :
          "Chưa thấy video mới. Xem trạng thái trên " + name + " trước khi thử lại.");
      } catch {
        show("Mất kết nối với tiện ích. Kiểm tra tab dịch vụ trước khi gửi lại. Nếu tiện ích vừa cập nhật, tải lại hai tab.",true);
      } finally {
        running = false;
        buttons.forEach(b=>b.disabled=false);
      }
    }
    ["create","result","focus"].forEach((op,i)=>buttons[i].addEventListener("click",e=>invoke(e,op)));
    panel.querySelector("#wfShot")?.addEventListener("change",()=>show(""));
    new MutationObserver(()=>show("")).observe(anchor,{attributes:true,attributeFilter:["href"]});
    prompt.after(box);
  }
  mount();
  new MutationObserver(mount).observe(panel,{childList:true});
})();
