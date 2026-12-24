// No production network; verify rejection retention, scope isolation and storage errors.
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const data=new Map();const window={addEventListener(){}};
let identity={authenticated:true,user_id:1,org_id:10,csrf_token:"qa"};
let status=422, mutationCount=0, storageFails=false;
const ctx={window,navigator:{onLine:true},localStorage:{
 getItem:k=>data.get(k)||null,setItem:(k,v)=>{if(storageFails)throw Error("quota");data.set(k,v)}
},document:{querySelector:()=>null,getElementById:()=>null,body:null},
fetch:async url=>url==="/api/auth/me"?{ok:true,json:async()=>identity}:(mutationCount++,{ok:status===200,status})};
vm.runInNewContext(fs.readFileSync("static/offline_sync.js","utf8"),ctx);
(async()=>{
 const q=window.HarborlightOffline;
 assert.throws(()=>q.enqueue("/inventory/1/movement","POST","{}","a"),/Sign in|not saved/);
 q.setScope(identity);q.enqueue("/inventory/1/movement","POST","{}","a");
 q.enqueue("/inventory/1/movement","POST","{}","b");
 assert.equal(await q.flushQueue(),0);assert.equal(q.count(),2);assert.equal(mutationCount,1);
 status=403;assert.equal(await q.flushQueue(),0);assert.equal(q.count(),2);
 const other={authenticated:true,user_id:2,org_id:10,csrf_token:"other"};
 q.setScope(other);assert.equal(q.count(),0);
 q.setScope(identity);identity=other;assert.equal(await q.flushQueue(),0);assert.equal(q.count(),2);
 identity={authenticated:true,user_id:1,org_id:10,csrf_token:"new"};q.setScope(identity);
 status=200;assert.equal(await q.flushQueue(),2);assert.equal(q.count(),0);
 storageFails=true;assert.throws(()=>q.enqueue("/inventory/1/movement","POST","{}","c"),/not saved/);
 console.log("PASS offline rejection retention, ordered replay, scope isolation and storage failure");
})().catch(e=>{console.error(e);process.exitCode=1});
