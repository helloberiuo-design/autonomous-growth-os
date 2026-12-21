const CACHE = "growthos-v2";
self.addEventListener("install", (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["/", "/static/styles.css", "/static/app.js", "/manifest.json"])).catch(() => {})));
self.addEventListener("fetch", (e) => { if (!e.request.url.includes("/api/")) e.respondWith(fetch(e.request).catch(() => caches.match(e.request))); });
