/**
 * Service Worker PWA - Telemetría e Inventario de Gasoil (Offline-First)
 *
 * Responsabilidades (Fase 3):
 * 1. Cachear la App Shell (`APP_SHELL_CACHE`) para operación sin red en el área de tanques.
 * 2. Estrategia Network-First con fallback a caché para navegación y recursos estáticos.
 * 3. Escuchar el evento `sync` de la API Background Sync (`fuel-sync-queue`) para
 *    despertar el motor de sincronización con Exponential Backoff cuando retorne la red.
 */

const CACHE_VERSION = "gasoil-pwa-shell-v1";
const SYNC_TAG = "fuel-sync-queue";

const APP_SHELL_URLS = [
  "/",
  "/manifest.json",
  "/icons/icon-192x192.svg",
  "/icons/icon-512x512.svg",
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

  // Las peticiones al API van directo a red (el cliente maneja IndexedDB y caché offline)
  if (url.pathname.startsWith("/api/")) {
    return;
  }

  event.respondWith(
    fetch(request)
      .then((networkResponse) => {
        if (
          networkResponse &&
          networkResponse.status === 200 &&
          url.origin === self.location.origin
        ) {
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
          const shellRoot = await caches.match("/");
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
