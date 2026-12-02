// Service worker: makes the dashboard installable and readable offline.
// - App shell (HTML/CSS/JS/icons): cache first, refreshed in the background.
// - News data: network first, so you always get today's update when online,
//   with the last good copy as the offline fallback.
// Bump VERSION when you change shell files so old caches are dropped.
const VERSION = 'v2';
const SHELL_CACHE = `ainews-shell-${VERSION}`;
const DATA_CACHE = 'ainews-data';
const SHELL = [
  './',
  'index.html',
  'assets/style.css',
  'assets/app.js',
  'manifest.webmanifest',
  'assets/icons/icon-192.png',
  'assets/icons/apple-touch-icon.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(SHELL_CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith('ainews-shell-') && k !== SHELL_CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== self.location.origin) return;

  if (url.pathname.endsWith('/data/latest.json')) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          // Clone now: once the page reads the body, a later clone() throws.
          if (res.ok) { const copy = res.clone(); caches.open(DATA_CACHE).then((c) => c.put(req.url.split('?')[0], copy)); }
          return res;
        })
        .catch(() => caches.match(req.url.split('?')[0])),
    );
    return;
  }

  // Shell: serve cached copy instantly, update it in the background.
  event.respondWith(
    caches.match(req, { ignoreSearch: true }).then((cached) => {
      const network = fetch(req)
        .then((res) => {
          if (res.ok) { const copy = res.clone(); caches.open(SHELL_CACHE).then((c) => c.put(req, copy)); }
          return res;
        })
        .catch(() => cached);
      return cached || network;
    }),
  );
});
