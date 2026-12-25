"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const requests = [];
const nodes = new Map();
const timers = new Set();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {textContent: "", open: false, style: {}});
  return nodes.get(id);
}
const sandbox = vm.createContext({
  URLSearchParams, AbortController,
  setTimeout(fn){timers.add(fn);return fn;}, clearTimeout(fn){timers.delete(fn);},
  setInterval: () => 0,
  window: {addEventListener() {}},
  document: {querySelector: node, querySelectorAll: () => [], addEventListener() {}},
  location: {search: "?mode=live"},
  fetch(url, {signal} = {}) {
    return new Promise((resolve, reject) => requests.push({
      url, signal,
      send(body) { resolve({ok: true, json: async () => body}); },
      fail() { reject(TypeError("offline")); }
    }));
  }
});
vm.runInContext(fs.readFileSync(process.argv[2] || "polyarb/static/app.js", "utf8"), sandbox);
const evalInApp = (code) => vm.runInContext(code, sandbox);
evalInApp("render = typeof readFeedback === 'function' ? readFeedback : () => {}; refreshDaily = async () => {}");
(async () => {
  const automatic = evalInApp("refresh()");
  const manual = evalInApp("refresh(true)");
  assert.equal(automatic, manual, "manual action must join the in-flight polling request");
  assert.equal(requests.length, 1);
  assert.equal(node("#sourceReadStatus").textContent, "正在读取研究库…");
  requests[0].send({mode:"live", revision:"one", deployment:{observer:true}, run:{id:"run-one"}});
  await manual;
  assert.match(node("#sourceReadStatus").textContent, /^已刷新/);

  const failed = evalInApp("refresh(true)");
  assert.match(requests[1].url, /revision=one/);
  requests[1].fail();
  await failed;
  assert.match(node("#sourceReadStatus").textContent, /读取失败/);
  const recovery = evalInApp("refresh()");
  requests[2].send({mode:"live", unchanged:true, revision:"one", source:{stale:true}});
  await recovery;
  assert.equal(evalInApp("state.run.id"), "run-one");
  assert.equal(evalInApp("state.source.stale"), true);
  assert.equal(evalInApp("readError"), null);

  const hanging = evalInApp("refresh(true)");
  assert.ok(requests[3].signal);
  // Simulate the abort event triggering the same network rejection as fetch.
  requests[3].signal.addEventListener("abort",()=>requests[3].fail());
  assert.equal(timers.size,1);
  Array.from(timers)[0]();
  await hanging;
  assert.match(node("#sourceReadStatus").textContent, /连接超时/);

  const oldMode = evalInApp("refresh()");
  evalInApp("mode = 'demo'; state = null; activeRead = null");
  const newMode = evalInApp("refresh()");
  requests[5].send({mode:"demo", run:{id:"demo"}});
  await newMode;
  requests[4].send({mode:"live", run:{id:"discard"}});
  await oldMode;
  assert.equal(evalInApp("state.run.id"), "demo");
  console.log("PASS: shared reads, retry recovery and source mode isolation.");
})().catch(error => { console.error(error); process.exitCode=1; });
