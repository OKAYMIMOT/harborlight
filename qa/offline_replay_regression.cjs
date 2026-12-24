// Isolated regression for offline replay; no production requests.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const data = new Map();
const window = {addEventListener() {}, __hlGetCsrfToken: () => "test"};
const ctx = {window, navigator:{onLine:true}, localStorage:{
 getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v)
}, document:{querySelector:()=>null,getElementById:()=>null,body:null},fetch:async()=>({ok:false,status:422}),Set};
vm.runInNewContext(fs.readFileSync("static/offline_sync.js","utf8"),ctx);
(async()=>{
 const q=window.HarborlightOffline;
 q.enqueue("/inventory/1/movement","POST","{}","fixture-1");
 assert.equal(await q.flushQueue(),0);
 assert.equal(q.count(),1);
 ctx.fetch=async()=>({ok:false,status:403});
 assert.equal(await q.flushQueue(),0);
 assert.equal(q.count(),1);
 ctx.fetch=async()=>({ok:true,status:200});
 assert.equal(await q.flushQueue(),1);
 assert.equal(q.count(),0);
 console.log("PASS offline rejection retention and confirmed replay");
})().catch(e=>{console.error(e);process.exitCode=1});
