// Service worker: installable app + offline reading.
//
// Strategy: NETWORK FIRST for everything (revalidating the HTTP cache), with the
// cache used only as the offline fallback. The earlier cache-first version served
// the old app on the first open after every update, and GitHub Pages' 10-minute
// HTTP cache could stretch that over several reloads.
//
// When shell files change: bump VERSION here and ?v= in index.html.
const VERSION = 'v5';
const SHELL_CACHE = `ainews-shell-${VERSION}`;
const DATA_CACHE = 'ainews-data';
const SHELL = [
  './',
  'index.html',
  'assets/style.css?v=5',
  'assets/app.js?v=5',
  'manifest.webmanifest',
  'assets/icons/icon-192.png',
  'assets/icons/apple-touch-icon.png',
];

self.addEventListener('install', (event) => {
  // cache: 'reload' bypasses the browser HTTP cache so we never precache stale files.
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then((c) => c.addAll(SHELL.map((u) => new Request(u, { cache: 'reload' }))))
      .then(() => self.skipWaiting()),
  );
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

  const isData = url.pathname.endsWith('/data/latest.json');
  const cacheName = isData ? DATA_CACHE : SHELL_CACHE;
  const cacheKey = isData ? req.url.split('?')[0] : req.url;

  event.respondWith(
    // Fetch by URL: navigation requests can't be re-created with init options.
    fetch(req.url, { cache: 'no-cache', credentials: 'same-origin' })
      .then((res) => {
        if (res.ok) {
          const copy = res.clone(); // clone before the page consumes the body
          caches.open(cacheName).then((c) => c.put(cacheKey, copy));
        }
        return res;
      })
      .catch(() => caches.match(cacheKey, { ignoreSearch: !isData })
        .then((hit) => hit || (req.mode === 'navigate' ? caches.match('index.html', { ignoreSearch: true }) : undefined))),
  );
});
