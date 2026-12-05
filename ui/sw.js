// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2026 Topse-
// locAIdash service worker.
// Cache-safe by design: only the static, non-personal files below are cached.
// Pages, API answers and everything behind the login always go to the network
// and are never stored by this worker.
"use strict";
const CACHE = "locaidash-static-v3";
const STATIC = ["/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png",
                "/icons/maskable-512.png", "/icons/apple-touch-icon.png", "/offline.html"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(STATIC)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (STATIC.includes(url.pathname)) {
    e.respondWith(caches.match(url.pathname).then(r => r || fetch(req)));
    return;
  }
  if (req.mode === "navigate") {
    // network only; the static offline page is shown when the PC is not reachable
    e.respondWith(fetch(req).catch(() => caches.match("/offline.html")));
  }
  // everything else: browser default (network, no caching by this worker)
});
