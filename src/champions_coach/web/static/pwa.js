// Registro del service worker. RNF-07: sin red, la app tiene que abrir.
//
// Solo se registra en contexto seguro — HTTPS o localhost. Abriendo por IP
// desde el móvil (http://192.168.x.x:8000) el navegador lo prohíbe, y eso
// no es un fallo: el icono y la pantalla completa funcionan igual, lo único
// que no hay es modo sin conexión.
"use strict";

if ("serviceWorker" in navigator && window.isSecureContext) {
  window.addEventListener("load", () => {
    // Relativa, no `/sw.js`: en GitHub Pages el sitio cuelga de
    // `/nombre-del-repo/` y la absoluta apunta a la raiz del dominio, que
    // es de otro. Asi el scope sale bien en los dos sitios.
    navigator.serviceWorker.register("sw.js").catch((error) => {
      console.warn("Sin modo offline:", error);
    });
  });
}
