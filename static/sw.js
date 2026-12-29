/* Harborlight Offline-First Service Worker (App Shell Cache Only — Never Caches Recipient PII) */
const CACHE_NAME = "harborlight-shell-v20261228velvet1";
const SHELL_ASSETS = [
  "/",
  "/static/styles.css?v=20261228voiceFix22",
  "/static/graphite.css?v=20261228velvet1",
  "/static/voice_accessibility.css?v=20261228velvet1",
  "/static/voice_accessibility.js?v=20261228velvet1",
  "/static/i18n.js",
  "/static/offline_sync.js?v=20261228voiceOffline1",
  "/static/graphite.js?v=20261228phase4",
  "/static/js/core_utils.js?v=20261228phase4",
  "/static/app.js?v=20261228final2",
  "/static/st_josephs_ui.js?v=20261228phase5",
  "/static/smart_workflows_ui.js?v=20261228phase4",
  "/static/favicon.svg?v=20261228beacon2",
  "/static/harborlight-logo-256.png?v=20261228beacon2",
  "/static/manifest.json",
  "/static/voice_accessibility.css?v=20261228final3",
  "/static/voice_accessibility.js?v=20261228final3",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k.startsWith('harborlight-shell-') && k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/") || (url.pathname !== "/" && !url.pathname.startsWith("/static/"))) {
    return;
  }
  event.respondWith(
    fetch(event.request)
      .then((resp) => {
        if (resp && resp.status === 200 && url.origin === self.location.origin) {
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((c) => c.put(event.request, copy)).catch(() => {});
        }
        return resp;
      })
      .catch(() => caches.match(event.request).then((hit) => hit || (event.request.mode === "navigate" ? caches.match("/") : Response.error())))
  );
});

