/**
 * Service Worker PWA - Vencatalyst Control de Combustible (Offline-First)
 * - Cachea el App Shell estático completo (CSS local sin CDN, JS, íconos y logo)
 *   para operar sin internet en patio de tanques.
 * - Excluye `/api/` y `/media/` para no interferir con peticiones autenticadas ni subidas.
 */

const CACHE_VERSION = "vencatalyst-gasoil-shell-v4";
const SYNC_TAG = "fuel-sync-queue";

const APP_SHELL_URLS = [
  "/",
  "/index.html",
  "/manifest.json",
  "/assets/css/styles.css?v=20261113b",
  "/assets/js/offline.js?v=20261113b",
  "/assets/js/api.js?v=20261113b",
  "/assets/js/app.js?v=20261113b",
  "/assets/images/logo-vencatalyst.png",
  "/assets/images/icons/icon-192x192.svg",
  "/assets/images/icons/icon-512x512.svg",
];

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => {
      return cache.addAll(APP_SHELL_URLS).catch(() => undefined);
    })
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== CACHE_VERSION)
            .map((oldKey) => caches.delete(oldKey))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  if (
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/media/")
  ) {
    return;
  }

  event.respondWith(
    fetch(request)
      .then((networkResponse) => {
        if (networkResponse && networkResponse.status === 200) {
          const cloned = networkResponse.clone();
          caches.open(CACHE_VERSION).then((cache) => {
            cache.put(request, cloned);
          });
        }
        return networkResponse;
      })
      .catch(async () => {
        const cachedResponse = await caches.match(request);
        if (cachedResponse) {
          return cachedResponse;
        }
        if (request.mode === "navigate") {
          const shellRoot =
            (await caches.match("/index.html")) || (await caches.match("/"));
          if (shellRoot) {
            return shellRoot;
          }
        }
        return new Response("Offline - Sin conexión en patio de tanques", {
          status: 503,
          headers: { "Content-Type": "text/plain; charset=utf-8" },
        });
      })
  );
});

self.addEventListener("sync", (event) => {
  if (event.tag === SYNC_TAG) {
    event.waitUntil(notifyClientsToDrainQueue());
  }
});

async function notifyClientsToDrainQueue() {
  const windowClients = await self.clients.matchAll({
    type: "window",
    includeUncontrolled: true,
  });
  for (const client of windowClients) {
    client.postMessage({
      type: "BACKGROUND_SYNC_TRIGGER",
      tag: SYNC_TAG,
      timestamp: new Date().toISOString(),
    });
  }
}

