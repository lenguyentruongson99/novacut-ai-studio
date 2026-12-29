"use strict";
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm"),assert=require("node:assert/strict");
const source=fs.readFileSync(path.join(__dirname,"../worker.js"),"utf8");
const settings=JSON.parse(fs.readFileSync(path.join(__dirname,"../manifest.json"),"utf8"));
assert.deepEqual(settings.permissions,["storage"]);
assert.equal(settings.background.service_worker,"worker.js");
assert.equal(settings.content_scripts.length,2);
const sent=[],memory={};
let listener=null, ready=false, controls=true, failDelivery=false;
let tabs=[{id:20,url:"https://labs.google/fx/vi/tools/flow/project/1"}];
const chrome={runtime:{id:"test",onMessage:{addListener(fn){listener=fn}}},tabs:{
    query:async({windowId})=>{assert.equal(windowId,1);return tabs},
    sendMessage:async(id,req,options)=>{
      assert.equal(id,20);assert.equal(options.frameId,0);
      sent.push(req.op);
      if(req.op==="prepare"&&!controls)return {ok:false,error:"no video"};
      if(req.op==="generate"&&failDelivery)throw Error("unknown state");
      return {ok:true,ready};
    },
    update:async(id,opts)=>{assert.equal(id,20);assert.equal(opts.active,true);sent.push("focus")}
  },storage:{session:{get:async()=>memory,set:async entries=>Object.assign(memory,entries),remove:async key=>delete memory[key]}}};
vm.runInNewContext(source,{chrome});
const sender={frameId:0,url:"http://127.0.0.1:8765/",tab:{windowId:1},id:"test"};
const req={site:"flow_web",op:"create",job:"aaaaaaaa-aaaa-aaaa-aaaa-000000000001",prompt:"Mèo đi tìm chuông"};
const send=(fields={},who={})=>new Promise(resolve=>listener({...req,...fields},{...sender,...who},resolve));
(async()=>{
  for(const who of [{frameId:1},{id:"other"},{url:"https://muse.ai/"},{url:"http://127.0.0.1:3000/"},{url:"http://localhost:8765/path"}])
    assert.equal((await send({},who)).ok,false);
  for(const params of [{op:"generate"},{site:"constructor"},{job:""},{prompt:""},{site:"muse_web"}])assert.equal((await send(params)).ok,false);
  tabs.push({id:25,url:"https://flow.google.com/"});
  assert.equal((await send()).ok,false);tabs.pop();
  tabs[0].pendingUrl="https://accounts.google.com/";assert.equal((await send()).ok,false);
  delete tabs[0].pendingUrl;assert.equal(sent.length,0);
  controls=false;assert.equal((await send()).ok,false);controls=true;
  const [once,twice]=await Promise.all([send(),send()]);
  assert.ok(once.ok);assert.equal(twice.ok,false);
  assert.deepEqual(sent,["prepare","prepare","generate"]);
  assert.equal((await send()).ok,false);
  assert.ok(!JSON.stringify(memory).includes(req.prompt));
  assert.equal((await send({op:"result"})).ready,false);
  ready=true;assert.equal((await send({op:"result"})).ready,true);
  assert.equal((await send({op:"focus"})).ok,true);
  tabs=[{id:20,url:"https://muse.ai/"}];failDelivery=true;
  const mus={site:"muse_web"};assert.equal((await send(mus)).ok,false);
  assert.equal((await send(mus)).ok,false);
  assert.equal(sent.filter(x=>x==="generate").length,2);
  console.log("NovaCut worker routing, errors and duplicate submission checks passed");
})().catch(err=>{console.error(err);process.exitCode=1});
