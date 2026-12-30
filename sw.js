const CACHE = "pvfundi-4";
self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(["./", "manifest.json", "icon.svg", "icon-192.png", "file-worker.js"])));
  self.skipWaiting();
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(all => Promise.all(all.filter(k => k.startsWith("pvfundi-") && k !== CACHE).map(k => caches.delete(k)))));
});
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(fetch(e.request).then(r => {
    const copy = r.clone();
    if (r.ok) e.waitUntil(caches.open(CACHE).then(c => c.put(e.request, copy)));
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true })));
});
