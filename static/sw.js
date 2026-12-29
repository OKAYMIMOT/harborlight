/* Harborlight Offline-First Service Worker (App Shell Cache Only — Never Caches Recipient PII) */
const CACHE_NAME = "harborlight-shell-20261229lighthouse1";
const SHELL_ASSETS = [
  "/",
  "/static/styles.css?v=20261229polish1",
  "/static/graphite.css?v=20261229sixpillars1",
  "/static/voice_accessibility.css?v=20261229voicefix1",
  "/static/i18n.js?v=20261226b",
  "/static/offline_sync.js?v=20261229sixpillars1",
  "/static/scenic_backgrounds.js?v=20261229polish1",
  "/static/graphite.js?v=20261228phase4",
  "/static/js/core_utils.js?v=20261228phase4",
  "/static/app.js?v=20261229lighthouse1",
  "/static/st_josephs_ui.js?v=20261229sixpillars1",
  "/static/smart_workflows_ui.js?v=20261228pilot1",
  "/static/voice_accessibility.js?v=20261229voicefix3",
  "/static/favicon-64.png",
  "/static/favicon.svg?v=lighthouse-white1",
  "/static/harborlight-logo-256.png?v=lighthouse-white1",
  "/static/harborlight-signin.svg?v=lighthouse-white1",
  "/static/favicon-192.png?v=lighthouse-white1",
  "/static/favicon-512.png?v=lighthouse-white1",
  "/static/manifest.json",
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

