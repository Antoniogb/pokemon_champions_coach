// Modo sin servidor: Python corre en el propio móvil.
//
// Lo único que hace este fichero es **cambiar el cable**. `app.js` sigue
// llamando a `fetch("/api/...")` exactamente igual que cuando hay un uvicorn
// detrás; aquí se intercepta esa llamada y se le entrega a la misma app de
// FastAPI, montada dentro de Pyodide. Por eso `app.js` no tiene ni una línea
// distinta entre las dos versiones, y por eso no hay dos implementaciones de
// nada: el cálculo sigue siendo el de `api.py`.
//
// La versión de Pyodide va fijada a propósito. La rama 314 (CPython 3.14)
// todavía no trae los paquetes —falla al cargar `sqlite3`, y no solo en
// iOS—, así que hasta que los tenga, aquí no se toca.
"use strict";

(() => {
  const VERSION = "0.29.5";
  const CDN = `https://cdn.jsdelivr.net/pyodide/v${VERSION}/full/`;
  const red = window.fetch.bind(window);

  // --- el cartel de "espera, que esto arranca" ---------------------------

  const cartel = document.createElement("div");
  cartel.id = "arrancando";
  cartel.innerHTML =
    '<div class="caja"><strong>Preparando Champions Coach</strong>' +
    '<p id="arrancando-paso">…</p>' +
    '<p class="pie">La primera vez tarda un poco y necesita conexión. ' +
    "Después abre sin red.</p></div>";
  const estilo = document.createElement("style");
  estilo.textContent = `
    #arrancando { position:fixed; inset:0; z-index:99; display:grid; place-items:center;
      background:var(--fondo,#11141a); padding:1.5rem; text-align:center; }
    #arrancando .caja { max-width:28rem; }
    #arrancando p { color:var(--suave,#9aa4b5); font-size:.9rem; margin:.6rem 0 0; }
    #arrancando .pie { font-size:.8rem; opacity:.75; margin-top:1.2rem; }
    #arrancando.mal strong { color:var(--malo,#ff6b6b); }`;
  document.head.append(estilo);
  document.addEventListener("DOMContentLoaded", () => document.body.prepend(cartel));

  const decir = (texto) => {
    // Dentro del div, no del documento: hasta `DOMContentLoaded` el cartel
    // todavia no esta puesto y `getElementById` no lo encontraria.
    const p = cartel.querySelector("#arrancando-paso");
    if (p) p.textContent = texto;
  };

  // --- arranque -----------------------------------------------------------

  let puente = null;

  const listo = (async () => {
    decir("arrancando Python…");
    const { loadPyodide } = await import(CDN + "pyodide.mjs");
    const py = await loadPyodide({ indexURL: CDN });

    decir("cargando las librerías…");
    await py.loadPackage(["micropip", "sqlite3"]);
    const micropip = py.pyimport("micropip");
    await micropip.install("fastapi");

    decir("cargando la app…");
    const zip = await (await red("app.zip")).arrayBuffer();
    py.unpackArchive(zip, "zip", { extractDir: "/" });

    decir("cargando la base de datos…");
    const bd = new Uint8Array(await (await red("champions.sqlite")).arrayBuffer());
    py.FS.mkdirTree("/datos/data");
    py.FS.writeFile("/datos/data/champions.sqlite", bd);

    decir("montando…");
    puente = await py.runPythonAsync(`
import os, sys
sys.path.insert(0, "/paquete")
os.chdir("/datos")
from champions_coach.web.navegador import Navegador
Navegador("config.toml")
`);
    cartel.remove();
  })();

  listo.catch((error) => {
    cartel.className = "mal";
    decir(String((error && error.message) || error));
    console.error(error);
  });

  // --- el cambiazo --------------------------------------------------------

  window.fetch = async (recurso, opciones = {}) => {
    // Pyodide llama a `fetch` con lo que le apetece —cadena, URL, Request—
    // y descargar Python pasa por aqui. Si esto revienta, no arranca nada.
    const crudo = String((recurso && recurso.url) || recurso || "");
    let ruta = crudo;
    if (/^https?:/i.test(crudo)) {
      const u = new URL(crudo);
      if (u.origin !== location.origin) return red(recurso, opciones);
      ruta = u.pathname + u.search;
    }
    if (!ruta.startsWith("/api/")) return red(recurso, opciones);

    await listo;
    const metodo = (opciones.method || recurso.method || "GET").toUpperCase();
    const cuerpo = opciones.body ?? null;

    const par = await puente.pedir(metodo, ruta, cuerpo);
    const [estado, texto] = par.toJs();
    par.destroy();

    return new Response(texto, {
      status: estado,
      headers: { "content-type": "application/json" },
    });
  };
})();
