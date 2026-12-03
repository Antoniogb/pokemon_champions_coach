// Service worker: solo existe para que la app abra sin red.
//
// **Siempre primero la red.** La API se sirve con `no-store` a propósito
// (ver `api.py`): el problema de tener la página vieja y el Python nuevo ya
// ha pasado varias veces y es silencioso. Una caché que se adelantara a la
// red lo traería de vuelta, y peor, porque sobreviviría a recargar. Así que
// aquí la caché es solo la red de seguridad: si hay conexión, mandan los
// ficheros del servidor; si no la hay, se tira de lo último que se vio.
//
// `/api/` no se toca en absoluto. Sin servidor no hay análisis, y fingir que
// sí con respuestas viejas sería mentir sobre el equipo que tienes delante.
"use strict";

const VERSION = "v1";
const CACHE_APP = `app-${VERSION}`;
const CACHE_SPRITES = `sprites-${VERSION}`;
const CACHE_PESADO = `pesado-${VERSION}`;
// Python y sus librerias NO llevan version del despliegue a proposito: son
// 20 MB y no cambian al desplegar, solo al cambiar la version fijada en
// `estatico.js`. Como la URL ya lleva esa version, una actualizacion
// simplemente guarda entradas nuevas en vez de volver a bajarlo todo.
const CACHE_PYODIDE = "pyodide";
const SPRITES_HOST = "play.pokemonshowdown.com";
const PYODIDE_HOST = "cdn.jsdelivr.net";

// Lo pone a `true` el build de la version sin servidor (`web/build.py`).
// Ahi no hay `/api/`: Python corre en la propia pagina, y lo que hay que
// guardar son los megas que tarda en bajar la primera vez.
const SIN_SERVIDOR = false;

const PESADOS = ["app.zip", "champions.sqlite"];

// Lo mínimo para que la app pinte algo estando sin red.
const ESQUELETO = [
  "./",
  "static/app.css",
  "static/app.js",
  "static/combo.js",
  "static/picker.js",
  "static/render.js",
  "static/manifest.json",
  "static/icon-192.png",
];
// Relativas al scope, por lo mismo que en `pwa.js`: en un servidor propio
// el scope es `/` y salen igual; en Pages, `/nombre-del-repo/`.

self.addEventListener("install", (evento) => {
  // `reload` para saltarse la caché HTTP del navegador al precachear.
  const peticiones = ESQUELETO.map((url) => new Request(url, { cache: "reload" }));
  evento.waitUntil(
    caches
      .open(CACHE_APP)
      // Uno a uno: con `addAll`, un solo 404 tira el install entero y te
      // quedas sin service worker sin enterarte.
      .then((cache) =>
        Promise.all(
          peticiones.map((req) => cache.add(req).catch(() => undefined)),
        ),
      )
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (evento) => {
  const vigentes = [CACHE_APP, CACHE_SPRITES, CACHE_PESADO, CACHE_PYODIDE];
  evento.waitUntil(
    caches
      .keys()
      .then((nombres) =>
        Promise.all(
          nombres.filter((n) => !vigentes.includes(n)).map((n) => caches.delete(n)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evento) => {
  const peticion = evento.request;
  if (peticion.method !== "GET") return;

  const url = new URL(peticion.url);

  // Los sprites son inmutables y vienen de fuera: esos sí, caché primero.
  // Es lo único que de verdad se gana teniéndolo guardado.
  if (url.hostname === SPRITES_HOST) {
    evento.respondWith(primeroDeCache(peticion, CACHE_SPRITES));
    return;
  }

  // Python y sus librerías: unos 20 MB que no cambian mientras no se cambie
  // la versión fijada en `estatico.js`. Bajarlos en cada apertura sería
  // absurdo, y sin ellos guardados no hay modo sin conexión que valga.
  if (SIN_SERVIDOR && url.hostname === PYODIDE_HOST) {
    evento.respondWith(primeroDeCache(peticion, CACHE_PYODIDE));
    return;
  }

  if (url.origin !== self.location.origin) return;

  // El código y la BD cambian solo al desplegar, y al desplegar cambia
  // `VERSION` y esta caché se tira entera. Así que aquí no hace falta ir a
  // la red a preguntar por 8,6 MB cada vez que se abre la app.
  if (SIN_SERVIDOR && PESADOS.some((n) => url.pathname.endsWith("/" + n))) {
    // `recargar`: cuando no esta guardado hay que bajarlo de verdad, sin la
    // cache HTTP del navegador de por medio. Pages sirve con `max-age=600`,
    // asi que sin esto el boton de "Actualizar datos" podria traerse la BD
    // de hace diez minutos, que es justo la que acabas de tirar.
    evento.respondWith(primeroDeCache(peticion, CACHE_PESADO, true));
    return;
  }

  if (url.pathname.startsWith("/api/")) return;

  evento.respondWith(redPrimero(peticion));
});

async function redPrimero(peticion) {
  try {
    const respuesta = await fetch(peticion);
    if (respuesta && respuesta.ok) {
      const copia = respuesta.clone();
      caches.open(CACHE_APP).then((cache) => cache.put(peticion, copia));
    }
    return respuesta;
  } catch (error) {
    const guardada = await caches.match(peticion);
    if (guardada) return guardada;
    // Navegar a cualquier ruta sin red debe dar la página, no un error.
    if (peticion.mode === "navigate") {
      const inicio = await caches.match(new URL("./", self.registration.scope).href);
      if (inicio) return inicio;
    }
    throw error;
  }
}

async function primeroDeCache(peticion, nombre, recargar = false) {
  const guardado = await caches.match(peticion);
  if (guardado) return guardado;
  const respuesta = await fetch(
    recargar ? new Request(peticion, { cache: "reload" }) : peticion,
  );
  // Las de fuera son opacas (otro origen sin CORS); se guardan igual.
  if (respuesta) {
    const copia = respuesta.clone();
    caches.open(nombre).then((cache) => cache.put(peticion, copia));
  }
  return respuesta;
}
