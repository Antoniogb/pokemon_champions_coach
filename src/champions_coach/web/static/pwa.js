// Registro del service worker y botón de "Actualizar datos". RNF-07: sin
// red, la app tiene que abrir.
//
// Solo se registra en contexto seguro — HTTPS o localhost. Abriendo por IP
// desde el móvil (http://192.168.x.x:8000) el navegador lo prohíbe, y eso
// no es un fallo: el icono y la pantalla completa funcionan igual, lo único
// que no hay es modo sin conexión.
"use strict";

// Las cachés que son "esta versión de la app": el esqueleto y los megas de
// código y BD. `pyodide` y `sprites` no están aquí porque no cambian al
// desplegar y volver a bajarlos serían 20 MB tirados a la basura.
const CACHES_DE_LA_APP = ["app-", "pesado-"];

async function tiraLoGuardado() {
  const nombres = await caches.keys();
  await Promise.all(
    nombres
      .filter((n) => CACHES_DE_LA_APP.some((prefijo) => n.startsWith(prefijo)))
      .map((n) => caches.delete(n)),
  );
}

// Qué hace de verdad el botón: tirar lo guardado y volver a pedirle a
// GitHub el service worker. Si el despliegue trajo datos nuevos, `sw.js`
// viene con otra `VERSION` y al recargar se baja todo otra vez. Si no hay
// nada nuevo, se vuelve a bajar lo mismo y no pasa nada.
//
// Lo que el botón NO puede hacer es lanzar el despliegue. Eso vive en
// GitHub Actions, y dispararlo desde aquí pediría un token; en un sitio
// público el token sería público. Por eso el workflow se ejecuta solo una
// vez por semana (ver `.github/workflows/pages.yml`).
function ponBoton(registro) {
  const boton = document.getElementById("actualizar");
  if (!boton) return;
  boton.hidden = false;
  boton.addEventListener("click", async () => {
    const antes = boton.textContent;
    boton.disabled = true;
    boton.textContent = "Actualizando…";
    try {
      await tiraLoGuardado();
      // `update()` se salta la caché HTTP para `sw.js`; recargar, no.
      await registro.update();
    } catch (error) {
      console.warn("No he podido actualizar:", error);
      boton.textContent = antes;
      boton.disabled = false;
      return;
    }
    location.reload();
  });
}

if ("serviceWorker" in navigator && window.isSecureContext) {
  window.addEventListener("load", () => {
    // Relativa, no `/sw.js`: en GitHub Pages el sitio cuelga de
    // `/nombre-del-repo/` y la absoluta apunta a la raiz del dominio, que
    // es de otro. Asi el scope sale bien en los dos sitios.
    navigator.serviceWorker
      .register("sw.js")
      .then(ponBoton)
      .catch((error) => {
        console.warn("Sin modo offline:", error);
      });
  });
}
