// Keeps the app opening without signal. Forecasts are never cached here.
const C='quiver-3',MINE=/\/(coach(\.html|-icon\.png)|quiver-3d\.js)$/;
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(C).then(c=>c.addAll(['coach.html','coach-icon.png'])))});
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(u.origin!==location.origin||!MINE.test(u.pathname))return;
 // The animation file is big and its address changes with its content: keep one copy and use it first.
 if(u.pathname.endsWith('quiver-3d.js'))return e.respondWith(caches.open(C).then(async c=>{const k=u.pathname+u.search,h=await c.match(k);if(h)return h;const r=await fetch(e.request);if(r.ok){for(const q of await c.keys())if(q.url.includes('quiver-3d.js'))await c.delete(q);await c.put(k,r.clone())}return r}));
 e.respondWith(fetch(e.request).then(r=>{if(r.ok){const k=r.clone();caches.open(C).then(c=>c.put(u.pathname,k))}return r}).catch(()=>caches.match(u.pathname)))});
