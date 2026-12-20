/* Yamir Hub Service Worker (Track 2, T2-M3).
 * Security invariant: caches ONLY static PWA shell files; `/api/*` and `/v1/*` are
 * strictly network-only so private health JSON is never stored in CacheStorage.
 */
"use strict";

const CACHE_NAME = "yamir-hub-shell-v49";
const STATIC_SHELL = [
  "/",
  "/manifest.webmanifest",
  "/static/styles.css",
  "/static/atlas-component.css",
  "/static/i18n.js",
  "/static/audio-protocols.js",
  "/static/atlas-data.js",
  "/static/atlas-lab-labels.js",
  "/static/atlas-plates.js",
  "/static/atlas-copy.js",
  "/static/atlas-component.js",
  "/static/atlas-body.png",
  "/static/atlas-body-female.png",
  "/static/atlas-brain.png",
  "/static/app.js",
  "/static/living-sphere.js",
  "/static/icon.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k.startsWith("yamir-hub-shell-") && k !== CACHE_NAME).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Let browser handle native HTTP Range streaming directly for local audio protocols (zero CacheStorage!)
  if (url.pathname.startsWith("/api/v1/audio/")) {
    return;
  }
  // Strictly network-only for all API & ingest endpoints (zero PHI in CacheStorage!)
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/v1/")) {
    event.respondWith(fetch(req, { cache: "no-store" }));
    return;
  }
  event.respondWith(
    fetch(req, { cache: "no-cache" })
      .then((resp) => {
        if (resp && resp.status === 200 && STATIC_SHELL.includes(url.pathname)) {
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
        }
        return resp;
      })
      .catch(() => caches.match(req, { ignoreSearch: true }))
  );
});
