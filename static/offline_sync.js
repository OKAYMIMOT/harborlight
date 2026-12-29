/* Scoped offline replay: never replay another user's or pantry's local queue. */
(function () {
  "use strict";
  const PREFIX = "hl_offline_queue_v2_";
  const READ_PREFIX = "hl_offline_read_v1_";
  const LEGACY = "hl_offline_queue_v1";
  let scope = null;
  let readScope = null;
  let readMapCache = null;
  let readFlushTimer = null;
  let flushing = false;
  function loadReadMap() {
    if (!readScope) return {};
    if (readMapCache && readMapCache._scope === readScope) return readMapCache.map;
    let map = {};
    try {
      const raw = localStorage.getItem(readScope) || sessionStorage.getItem(readScope);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") map = parsed;
      }
    } catch (_) {}
    readMapCache = { _scope: readScope, map };
    return map;
  }
  function scheduleReadFlush() {
    if (readFlushTimer || !readScope) return;
    const targetScope = readScope;
    readFlushTimer = setTimeout(() => {
      readFlushTimer = null;
      if (!readMapCache || readMapCache._scope !== targetScope) return;
      try { localStorage.setItem(targetScope, JSON.stringify(readMapCache.map)); } catch (_) {}
    }, 500);
  }
  function scopeFor(identity) {
    if (!identity?.authenticated || identity.mfa_enrollment_required ||
        identity.user_id == null || identity.org_id == null) return null;
    const user = String(identity.user_id), org = String(identity.org_id);
    return /^\d+$/.test(user) && /^\d+$/.test(org) ? PREFIX + org + "_" + user : null;
  }
  function readScopeFor(identity) {
    if (!identity?.authenticated || identity.mfa_enrollment_required ||
        identity.user_id == null || identity.org_id == null) return null;
    const user = String(identity.user_id), org = String(identity.org_id);
    return /^\d+$/.test(user) && /^\d+$/.test(org) ? READ_PREFIX + org + "_" + user : null;
  }
  function clearReadCache(key = readScope) {
    if (!key || (readMapCache && readMapCache._scope === key)) {
      readMapCache = null;
      if (readFlushTimer) { clearTimeout(readFlushTimer); readFlushTimer = null; }
    }
    try {
      if (key) {
        localStorage.removeItem(key);
        sessionStorage.removeItem(key);
      } else {
        for (const store of [localStorage, sessionStorage]) {
          for (let i = store.length - 1; i >= 0; i--) {
            const k = store.key(i);
            if (k && k.startsWith(READ_PREFIX)) store.removeItem(k);
          }
        }
      }
    } catch (_) {}
  }
  function cacheRead(path, data) {
    if (!readScope || !path || data === undefined) return;
    if (!/^\/(requests|inventory|people|shifts|donors|st-josephs\/|reports\/summary|attention-queue|voice\/config)/.test(path)) return;
    try {
      const map = loadReadMap();
      map[path] = { ts: Date.now(), data };
      scheduleReadFlush();
    } catch (_) {}
  }
  function getCachedRead(path) {
    if (!readScope || !path) return null;
    try {
      const map = loadReadMap();
      return map && map[path] ? map[path].data : null;
    } catch (_) {
      return null;
    }
  }
  function getAllCachedReads() {
    if (!readScope) return {};
    try {
      return { ...loadReadMap() };
    } catch (_) {
      return {};
    }
  }
  function read(key = scope) {
    if (!key) return [];
    const raw = localStorage.getItem(key);
    if (!raw) return [];
    const items = JSON.parse(raw);
    if (!Array.isArray(items)) throw Error("Offline queue needs review.");
    return items;
  }
  function safeRead(key = scope) {try{return read(key)}catch(_){return []}}
  function write(key, items) {
    if (!key) throw Error("Sign in to save offline updates.");
    localStorage.setItem(key, JSON.stringify(items));
    if (scope === key) renderBanner();
  }
  function setScope(identity) {
    const nextRead = readScopeFor(identity);
    if (readScope && readScope !== nextRead) clearReadCache(readScope);
    if (!nextRead) clearReadCache(null);
    scope = scopeFor(identity);
    readScope = nextRead;
    renderBanner();
  }
  function enqueue(path, method, body, idempotencyKey) {
    if (!scope) throw Error("Offline update was not saved. Sign in and retry.");
    if (!idempotencyKey) throw Error("Offline update requires a unique operation ID.");
    const items = read();
    if (!items.some(item=>item.id===idempotencyKey)) items.push({id:idempotencyKey,path,method,body,queued_at:new Date().toISOString()});
    try {write(scope,items)} catch (_) {throw Error("Offline storage unavailable — update was not saved. Retry when connected.")}
    return items.length;
  }
  function renderBanner() {
    const host = document.querySelector(".main-column") || document.body;
    let el = document.getElementById("hl-offline-banner");
    const items = safeRead(), legacy = scope ? safeRead(LEGACY).length : 0;
    if (!scope || (!items.length && !legacy)) {if(el)el.remove();return}
    if (!host) return;
    if (!el) {
      el = document.createElement("div");
      el.id = "hl-offline-banner";
      el.className = "offline-sync-banner";
      el.style.cssText = "margin:10px 16px 0;max-width:720px;align-self:center;width:calc(100% - 32px)";
      host.insertBefore(el,host.firstChild);
    }
    el.replaceChildren();
    const label = document.createElement("span");
    label.setAttribute("role","status");
    label.textContent = items.length + " offline updates awaiting confirmation" +
      (items.some(i=>i.last_error) ? " — sync needs attention." : ".") +
      (legacy ? " Older unassigned updates are retained for manual review, not replayed." : "");
    el.appendChild(label);
    if(items.length){
      const btn=document.createElement("button");
      btn.type="button";btn.className="secondary";btn.id="hl-sync-now-btn";
      btn.style.cssText="min-height:44px;padding:8px 12px;font-size:14px";btn.textContent="Sync Now";
      btn.onclick=()=>flushQueue();el.appendChild(btn);
      if(items.some(i=>i.last_error&&i.last_error!=="network_or_storage")){
        const dropBtn=document.createElement("button");
        dropBtn.type="button";dropBtn.className="secondary";dropBtn.id="hl-discard-conflict-btn";
        dropBtn.style.cssText="min-height:44px;padding:8px 12px;font-size:14px;margin-left:8px";dropBtn.textContent="Discard Failed Item";
        dropBtn.onclick=()=>{
          try{write(scope,read(scope).filter(x=>!x.last_error||x.last_error==="network_or_storage"));}catch(_){}
        };
        el.appendChild(dropBtn);
      }
    }
  }
  function clearCurrentScope() {
    clearReadCache(readScope);
    if (!scope) return;
    try { localStorage.removeItem(scope); } catch (_) {}
    renderBanner();
  }
  async function flushQueue() {
    if (flushing || !scope || navigator.onLine === false) return 0;
    const key=scope;
    let items;
    try {items=read(key)}catch(_){return 0}
    if (!items.length) return 0;
    flushing=true;
    let synced=0;
    try {
      const session=await fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store"});
      if(!session.ok)return 0;
      const identity=await session.json();
      if(scopeFor(identity)!==key||scope!==key||!identity.csrf_token)return 0;
      for(const item of items){
        if(scope!==key)break;
        let status;
        try{
          const r=await fetch("/api"+item.path,{method:item.method,credentials:"same-origin",
            headers:{"Content-Type":"application/json","X-CSRF-Token":identity.csrf_token,"Idempotency-Key":item.id},
            body:item.body});
          status=r.status;
          if(r.ok){
            // Re-read to retain any operations queued during this request.
            write(key,read(key).filter(x=>x.id!==item.id));synced++;continue;
          }
          if(status===401||status===403){
            // Expired or revoked session: lock replay immediately without leaking across users.
            try{write(key,read(key).map(x=>x.id===item.id?{...x,last_error:status}:x))}catch(_){}
            break;
          }
        }catch(_){status="network_or_storage"}
        // Preserve the failed entry and all later operations in order.
        try{write(key,read(key).map(x=>x.id===item.id?{...x,last_error:status}:x))}catch(_){}
        break;
      }
    }catch(_){}finally{flushing=false;if(scope===key)renderBanner()}
    if(synced&&scope===key)window.__hlRefreshView?.();
    return synced;
  }
  window.addEventListener("online",()=>flushQueue());
  if("serviceWorker" in navigator)window.addEventListener("load",()=>{
    navigator.serviceWorker.register("/static/sw.js").catch(()=>{});renderBanner();
  });
  window.HarborlightOffline={setScope,clearCurrentScope,enqueue,flushQueue,cacheRead,getCachedRead,getAllCachedReads,clearReadCache,count:()=>safeRead().length};
})();
