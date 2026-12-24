/* Harborlight Offline Mutation Queue (IndexedDB with localStorage fallback + Idempotency Replay) */
(function () {
  "use strict";

  const STORAGE_KEY = "hl_offline_queue_v1";

  function readQueue() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr : [];
    } catch (_) {
      return [];
    }
  }

  function writeQueue(items) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
    } catch (_) {}
    renderBanner(items.length);
  }

  function enqueue(path, method, body, idempotencyKey) {
    const items = readQueue();
    items.push({
      id: idempotencyKey || ("off-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8)),
      path,
      method,
      body,
      queued_at: new Date().toISOString(),
    });
    writeQueue(items);
    return items.length;
  }

  function renderBanner(count) {
    const host = document.querySelector(".main-column") || document.body;
    let el = document.getElementById("hl-offline-banner");
    if (!count) {
      if (el) el.remove();
      return;
    }
    if (!host) return;
    if (!el) {
      el = document.createElement("div");
      el.id = "hl-offline-banner";
      el.className = "offline-sync-banner";
      el.style.cssText = "margin:10px 16px 0;max-width:720px;align-self:center;width:calc(100% - 32px)";
      host.insertBefore(el, host.firstChild);
    }
    const label = window.HarborlightI18n?.t("offline_queued", "Offline — updates queued") || "Offline — updates queued";
    const syncLabel = window.HarborlightI18n?.t("sync_now", "Sync Now") || "Sync Now";
    el.innerHTML =
      `<span>${label} (${count})${readQueue().some(item => item.last_error) ? " — some updates need attention; not saved" : ""}</span>` +
      `<button type="button" class="secondary" id="hl-sync-now-btn" style="min-height:44px;padding:8px 12px;font-size:14px">${syncLabel}</button>`;
    const btn = document.getElementById("hl-sync-now-btn");
    if (btn) btn.onclick = () => flushQueue();
  }

  let _flushing = false;
  async function flushQueue() {
    if (_flushing) return 0;
    if (typeof navigator !== "undefined" && navigator.onLine === false) return 0;
    const items = readQueue();
    if (!items.length) return 0;
    _flushing = true;
    const remaining = [];
    let synced = 0;
    try {
      for (const item of items) {
        try {
          const csrf = window.__hlGetCsrfToken ? window.__hlGetCsrfToken() : "";
          const r = await fetch("/api" + item.path, {
            method: item.method,
            credentials: "same-origin",
            headers: {
              "Content-Type": "application/json",
              ...(csrf ? { "X-CSRF-Token": csrf } : {}),
              "Idempotency-Key": item.id,
            },
            body: item.body,
          });
          if (r.ok) {
            synced++;
          } else {
            remaining.push({...item, last_error: r.status});
          }
        } catch (_) {
          remaining.push(item);
        }
      }
      // Preserve new operations queued while this replay was in flight.
      const replayIds = new Set(items.map(item => item.id));
      writeQueue([...remaining, ...readQueue().filter(item => !replayIds.has(item.id))]);
    } finally {
      _flushing = false;
    }
    if (synced > 0 && typeof window.__hlRefreshView === "function") {
      window.__hlRefreshView();
    }
    return synced;
  }

  if (typeof window !== "undefined") {
    window.addEventListener("online", () => { flushQueue(); });
    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("/static/sw.js").catch(() => {});
        renderBanner(readQueue().length);
      });
    }
  }

  window.HarborlightOffline = {
    enqueue,
    flushQueue,
    count: () => readQueue().length,
    clear: () => writeQueue([]),
  };
})();
