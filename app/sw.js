// Service worker do Seca Roupa: guarda a "casca" da app para abrir sem internet.
// A página e os dados vêm primeiro da rede (para as atualizações chegarem logo);
// os ícones vêm primeiro da cache. A previsão em si fica guardada pela página.
const NOME_CACHE = "seca-roupa-v22";
const FICHEIROS_DA_APP = [
  "./",
  "./index.html",
  "./manifest.webmanifest",
  "./concelhos.json",
  "./icones/app-192.png",
  "./icones/app-512.png",
  "./icones/icone_sol.png",
  "./icones/icone_parcial.png",
  "./icones/icone_nublado.png",
  "./icones/icone_aguaceiros.png",
  "./icones/icone_chuva.png",
  "./icones/icone_trovoada.png",
  "./icones/icone_nevoeiro.png",
  "./icones/icone_neve.png",
  "./icones/icone_lua.png",
  "./icones/icone_lua_parcial.png",
  "./fontes/plus-jakarta-sans-latin-400-normal.woff2",
  "./fontes/plus-jakarta-sans-latin-600-normal.woff2",
  "./fontes/plus-jakarta-sans-latin-700-normal.woff2",
  "./fontes/plus-jakarta-sans-latin-800-normal.woff2",
];

self.addEventListener("install", (evento) => {
  evento.waitUntil(caches.open(NOME_CACHE).then((cache) => cache.addAll(FICHEIROS_DA_APP)));
  self.skipWaiting();
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys().then((nomes) =>
      Promise.all(nomes.filter((nome) => nome !== NOME_CACHE).map((nome) => caches.delete(nome))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (evento) => {
  const endereco = new URL(evento.request.url);
  if (evento.request.method !== "GET" || endereco.origin !== self.location.origin) return;
  const eIcone = endereco.pathname.includes("/icones/");
  if (eIcone) {
    evento.respondWith(caches.match(evento.request).then((guardado) => guardado || fetch(evento.request)));
    return;
  }
  evento.respondWith(
    fetch(evento.request)
      .then((resposta) => {
        const copia = resposta.clone();
        caches.open(NOME_CACHE).then((cache) => cache.put(evento.request, copia));
        return resposta;
      })
      .catch(() => caches.match(evento.request).then((guardado) => guardado || caches.match("./")))
  );
});
