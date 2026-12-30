// THEA's service worker: shows notifications, and an offline page when the server can't be reached.
// It never caches API answers or app pages, so nothing personal is left behind in the browser cache.

const CACHE = 'thea-offline-v1'
const OFFLINE = '/offline.html'

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.add(new Request(OFFLINE, { cache: 'reload' })))
      .then(() => self.skipWaiting()),
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', (event) => {
  if (event.request.mode !== 'navigate') return
  event.respondWith(fetch(event.request).catch(() => caches.match(OFFLINE)))
})

self.addEventListener('push', (event) => {
  let note = {}
  try {
    note = event.data ? event.data.json() : {}
  } catch {
    // Not one of ours. Still show something: browsers revoke push for silent messages.
  }
  event.waitUntil(
    self.registration.showNotification(note.title || 'THEA', {
      body: note.body || '',
      tag: note.tag || 'thea',
      icon: '/icon-192.png',
      badge: '/badge.png',
      data: { url: note.url || '/' },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const target = new URL(event.notification.data?.url || '/', self.location.origin)
  const url = target.origin === self.location.origin ? target.href : self.location.origin
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async (windows) => {
      for (const client of windows) {
        try {
          // Reloading the page she's asking on is what brings the waiting approval into view.
          const moved = await client.navigate(url)
          return (moved || client).focus()
        } catch {
          // A window this worker doesn't control can't be moved; try the next, or open a new one.
        }
      }
      return self.clients.openWindow(url)
    }),
  )
})
