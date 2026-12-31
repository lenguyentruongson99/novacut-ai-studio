"use strict";
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm"),assert=require("node:assert/strict");
const source=fs.readFileSync(path.join(__dirname,"../studio.js"),"utf8");
const setup=(url="http://127.0.0.1:8765/")=>{
  const btns=[0,1,2].map(()=>({addEventListener(k,fn){this.click=fn}})),calls=[],confirmations=[];
  const output={classList:{toggle(){}}},root={querySelector:()=>output,querySelectorAll:()=>btns};
  const fields={"#wfPrompt":{value:"Tìm đường",getClientRects(){return [1]},after(){}},
    "#wfLogin":{href:"https://flow.google.com/"},"#wfShot":{value:"1",addEventListener(){}}};
  const host={querySelector:k=>fields[k]};
  const win={confirm:q=>{confirmations.push(q);return Boolean(win.approve)}};win.top=win;
  const chrome={runtime:{sendMessage:async msg=>{calls.push(msg);return {ok:true,ready:true}}}};
  vm.runInNewContext(source,{window:win,location:{href:url},crypto:require("node:crypto"),chrome,
    MutationObserver:class{observe(){}},document:{getElementById:()=>host,hasFocus:()=>true,title:"NovaCut",
      createElement:()=>({attachShadow:()=>root})}});
  return {fields,host,btns,calls,confirmations,output,win};
};
(async()=>{
  assert.equal(setup("https://example.org/").btns[0].click,undefined);
  const {fields,btns,calls,confirmations,output,win}=setup(), user={isTrusted:true};
  await btns[0].click({isTrusted:false});assert.equal(confirmations.length,0);
  await btns[0].click(user);assert.equal(calls.length,0);
  assert.match(confirmations[0],/Google Flow/);assert.match(confirmations[0],/Tìm đường/);
  win.approve=true;
  await btns[0].click(user);assert.equal(calls[0].site,"flow_web");
  await btns[1].click(user);assert.equal(calls[1].job,calls[0].job);assert.match(output.textContent,/video mới/);
  fields["#wfLogin"].href="https://muse.ai/";
  await btns[1].click(user);assert.equal(calls.length,2);
  await btns[0].click(user);assert.equal(calls[2].site,"muse_web");
  await btns[2].click(user);assert.equal(calls[3].op,"focus");
  console.log("NovaCut account controls and explicit confirmation passed");
})().catch(err=>{console.error(err);process.exitCode=1});
