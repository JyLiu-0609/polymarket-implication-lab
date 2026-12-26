"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const requests = [];
const nodes = new Map();
const timers = new Set();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {textContent:"", open:false, style:{},
    classList:{toggle(){}}, replaceChildren(){}, close(){this.open=false;}});
  return nodes.get(id);
}
const sandbox = vm.createContext({
  URLSearchParams, AbortController,
  setTimeout(fn){timers.add(fn);return fn;}, clearTimeout(fn){timers.delete(fn);},
  setInterval:()=>0, window:{addEventListener(){}}, history:{replaceState(){}},
  document:{querySelector:node, querySelectorAll:()=>[], addEventListener(){}},
  location:{search:"?mode=live"},
  fetch(url,{signal}={}) {
    // The mock ignores abort to establish that the UI itself releases a read.
    return new Promise((resolve,reject)=>requests.push({url,signal,
      send(body){resolve({ok:true,json:async()=>body});},
      holdBody(){resolve({ok:true,json:()=>new Promise(()=>{})});},
      fail(){reject(TypeError("offline"));}
    }));
  }
});
vm.runInContext(fs.readFileSync(process.argv[2]||"polyarb/static/app.js","utf8"),sandbox);
const app=(code)=>vm.runInContext(code,sandbox);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
app("render=typeof readFeedback==='function'?readFeedback:()=>{}");
const banner=node("#sourceReadStatus");

(async()=>{
  const first=app("refresh()");
  assert.equal(first,app("refresh(true)"),"manual click must join automatic polling");
  assert.equal(requests.length,1);
  requests[0].send({mode:"live",revision:"one",deployment:{observer:true},run:{id:"run-one"}});
  await first;
  assert.match(banner.textContent,/^已刷新/);
  assert.match(banner.textContent,/日内汇总读取中/);
  assert.doesNotMatch(app("runMetrics(null,null)"),/暂无可归类|台北日期未知/);
  requests[1].send({rounds:1});
  await tick();

  assert.doesNotMatch(banner.textContent,/汇总读取中/);
  assert.match(app("runMetrics(null,{rounds:0})"),/暂无可归类/);
  const stuck=app("refresh(true)");
  assert.match(requests[2].url,/revision=one/);
  const [deadline]=timers;
  deadline();
  await tick();
  assert.match(banner.textContent,/连接超时/,"uncooperative fetch must release the UI at the deadline");
  await stuck;
  assert.equal(app("state.run.id"),"run-one");
  const retry=app("refresh(true)");
  requests[3].send({mode:"live",unchanged:true,revision:"one",source:{stale:true}});
  await retry;
  assert.equal(app("state.source.stale"),true);
  assert.equal(app("readError"),null);
  assert.match(banner.textContent,/^已刷新/);
  requests[4].holdBody();
  await tick();
  for(const timer of [...timers])timer();
  await tick();
  assert.equal(app("dailyError"),"read_timeout");
  assert.equal(app("state.daily.rounds"),1);
  assert.match(banner.textContent,/日内汇总读取失败/);
  app("refreshDaily(true)");
  requests[5].send({rounds:2});
  await tick();
  assert.equal(app("state.daily.rounds"),2);
  assert.equal(app("dailyError"),null);

  node("#sheet").open=true;
  const open=app("refresh()");
  assert.ok(open,"an open evidence dialog must not suppress a source read");
  requests[6].fail();
  await open;
  assert.match(banner.textContent,/读取失败/);
  const live=app("refresh()");
  app("refreshDaily(true)");
  app("switchMode('demo')");
  assert.ok(requests[7].signal.aborted&&requests[8].signal.aborted);
  requests[9].send({mode:"demo",run:{id:"demo"}});
  await live;
  await tick();
  requests[7].send({mode:"live",run:{id:"discard"}});
  requests[8].send({rounds:99});
  await tick();
  assert.equal(app("state.run.id"),"demo");
  assert.equal(app("dailyCache.rounds"),2);
  console.log("PASS: overlapping reads, uncooperative fetch, hanging daily body, network recovery, open details and mode isolation.");
})().catch(error=>{console.error(error);process.exitCode=1;});
