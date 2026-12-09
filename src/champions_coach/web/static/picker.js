// Los selectores de Pokémon y de movimiento, a pantalla completa y en tabla,
// al estilo del constructor de VGC Multi Calc.
//
// Un desplegable estrecho vale para elegir un objeto, que es un nombre y poco
// más. Para elegir Pokémon o movimiento hace falta **comparar**: tipos,
// stats, potencia, qué hace. Eso pide una tabla, y una tabla pide la pantalla
// entera.
//
// Se usa `<dialog>` del navegador, que ya trae el modal, el foco atrapado y
// la tecla Escape. Nada de librerías (RNF-07).
"use strict";

const FILAS_MAX = 400;

function normalizaTexto(texto) {
  return texto
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase();
}

/**
 * Abre un selector en tabla.
 *
 * `columnas`  : [{clave, titulo, clase}] — `clave` es solo para la cabecera.
 * `filas`     : [{id, name, tipos, tiposEs, categoria, usage, grupo, celdas,
 *                 extra}]
 *               `celdas` es una función que devuelve los nodos de esa fila.
 *               `extra` es opcional: un texto que se pinta en una segunda
 *               línea debajo, a todo lo ancho. Existe por el móvil, donde una
 *               columna de texto largo no cabe pero el texto sigue haciendo
 *               falta; el CSS decide cuándo se ve.
 * `tipos`     : los 18 tipos, o null para no pintar la barra.
 * `categorias`: físico/especial/estado, o null.
 * `extras`    : filtros propios del que llama, o null. Es una función que
 *               recibe `repinta` y devuelve `{nodos, pasa}`: los controles
 *               que van en su propia barra y el predicado que se suma a
 *               los de aquí. Existe porque filtrar por lo que un Pokémon
 *               **sabe hacer** no se puede resolver con los datos de la
 *               fila: el learnset no viaja en ella.
 */
function abreSelector({
  titulo, columnas, filas, tipos = null, categorias = null, valor = null, alElegir,
  extras = null,
}) {
  const dlg = document.createElement("dialog");
  dlg.className = "selector";

  const cabecera = document.createElement("div");
  cabecera.className = "selector-cabecera";

  const busca = document.createElement("input");
  busca.type = "search";
  busca.placeholder = `Buscar ${titulo.toLowerCase()}…`;
  busca.autocomplete = "off";
  busca.spellcheck = false;

  const cerrar = document.createElement("button");
  cerrar.type = "button";
  cerrar.className = "secundario";
  cerrar.textContent = "Cerrar";
  cerrar.addEventListener("click", () => cierra());

  const cuenta = document.createElement("span");
  cuenta.className = "selector-cuenta";

  cabecera.append(busca, cuenta, cerrar);
  dlg.append(cabecera);

  let filtroTipo = null;
  let filtroCat = null;

  const chapas = new Map();
  if (tipos) {
    const barra = document.createElement("div");
    barra.className = "selector-filtros";
    for (const t of tipos) {
      const chapa = chipTipo(t.id, t.name);
      chapa.classList.add("filtrable");
      chapa.addEventListener("click", () => {
        filtroTipo = filtroTipo === t.id ? null : t.id;
        for (const [id, c] of chapas) c.classList.toggle("activa", id === filtroTipo);
        pinta();
      });
      chapas.set(t.id, chapa);
      barra.append(chapa);
    }
    dlg.append(barra);
  }

  const botones = new Map();
  if (categorias) {
    const barra = document.createElement("div");
    barra.className = "selector-filtros categorias";
    for (const c of categorias) {
      const boton = document.createElement("button");
      boton.type = "button";
      boton.className = `categoria cat-${c.id}`;
      boton.textContent = c.name;
      boton.addEventListener("click", () => {
        filtroCat = filtroCat === c.id ? null : c.id;
        for (const [id, b] of botones) b.classList.toggle("activa", id === filtroCat);
        pinta();
      });
      botones.set(c.id, boton);
      barra.append(boton);
    }
    dlg.append(barra);
  }

  let pasaExtra = () => true;
  if (extras) {
    const barra = document.createElement("div");
    barra.className = "selector-filtros propios";
    // `pinta` está declarada más abajo: la flecha la llama cuando toca, no
    // ahora, así que el hoisting de la función la tiene lista a tiempo.
    const api = extras(() => pinta());
    if (api.pasa) pasaExtra = api.pasa;
    barra.append(...api.nodos);
    dlg.append(barra);
  }

  const envoltorio = document.createElement("div");
  envoltorio.className = "selector-tabla";
  const tabla = document.createElement("table");
  const thead = document.createElement("thead");
  const trCab = document.createElement("tr");
  for (const col of columnas) {
    const th = document.createElement("th");
    th.textContent = col.titulo;
    if (col.clase) th.className = col.clase;
    trCab.append(th);
  }
  thead.append(trCab);
  const tbody = document.createElement("tbody");
  tabla.append(thead, tbody);
  envoltorio.append(tabla);
  dlg.append(envoltorio);

  let visibles = [];
  let resaltado = 0;

  // `showModal` y el foco del buscador arrastran la página hasta donde está
  // el <dialog>, que se añade al final del body: abrías el selector de un
  // movimiento y al cerrarlo aparecías 2000px más abajo, en el pie. Se
  // guarda dónde estabas y se vuelve ahí.
  const alturaPrevia = window.scrollY;

  function cierra() {
    dlg.close();
    dlg.remove();
    window.scrollTo({ top: alturaPrevia });
  }

  function elige(id) {
    cierra();
    alElegir(id);
  }

  function pinta() {
    const clave = normalizaTexto(busca.value.trim());
    visibles = filas.filter((f) => {
      if (filtroTipo && !(f.tipos || []).includes(filtroTipo)) return false;
      if (filtroCat && f.categoria !== filtroCat) return false;
      if (!pasaExtra(f)) return false;
      if (!clave) return true;
      return normalizaTexto(f.name).includes(clave) || f.id.includes(clave);
    });
    if (resaltado >= visibles.length) resaltado = Math.max(0, visibles.length - 1);

    cuenta.textContent = visibles.length === filas.length
      ? `${filas.length}`
      : `${visibles.length} de ${filas.length}`;

    tbody.replaceChildren();
    if (!visibles.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = columnas.length;
      td.className = "vacio";
      td.textContent = "nada que encaje";
      tr.append(td);
      tbody.append(tr);
      return;
    }

    let grupo = null;
    visibles.slice(0, FILAS_MAX).forEach((f, i) => {
      // Separador tipo "Meta" / "El resto", como en el suyo: lo que se juega
      // primero y lo demás después, sin esconder nada.
      if (f.grupo && f.grupo !== grupo) {
        grupo = f.grupo;
        const tr = document.createElement("tr");
        tr.className = "grupo";
        const td = document.createElement("td");
        td.colSpan = columnas.length;
        td.textContent = grupo;
        tr.append(td);
        tbody.append(tr);
      }
      const marcas = (f.id === valor ? "elegida " : "") + (i === resaltado ? "resaltada" : "");
      const tr = document.createElement("tr");
      tr.className = marcas;
      for (const celda of f.celdas()) tr.append(celda);
      tr.addEventListener("click", () => elige(f.id));
      tbody.append(tr);

      // La segunda línea va en su propia fila, no dentro de la primera: así
      // las columnas de arriba siguen cuadrando entre sí. Se pinta siempre y
      // el CSS la esconde donde sobra; lleva las mismas marcas que su fila y
      // se elige igual al tocarla, que si no parecen dos cosas distintas.
      const texto = f.extra && f.extra();
      if (texto) {
        tr.classList.add("con-extra");
        const trExtra = document.createElement("tr");
        trExtra.className = `extra ${marcas}`;
        const td = document.createElement("td");
        td.colSpan = columnas.length;
        td.textContent = texto;
        trExtra.append(td);
        trExtra.addEventListener("click", () => elige(f.id));
        tbody.append(trExtra);
      }
    });
    tbody.querySelector(".resaltada")?.scrollIntoView({ block: "nearest" });
  }

  busca.addEventListener("input", () => { resaltado = 0; pinta(); });
  busca.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      resaltado = Math.max(
        0,
        Math.min(visibles.length - 1, resaltado + (ev.key === "ArrowDown" ? 1 : -1)),
      );
      pinta();
    } else if (ev.key === "Enter" && visibles[resaltado]) {
      ev.preventDefault();
      elige(visibles[resaltado].id);
    }
  });

  // Escape lo cierra por su cuenta, así que la vuelta al sitio va aquí.
  dlg.addEventListener("close", () => {
    dlg.remove();
    window.scrollTo({ top: alturaPrevia });
  });
  // Por si alguno se quedó atrás: el selector es de usar y tirar, no se
  // acumulan en el documento.
  document.querySelectorAll("dialog.selector").forEach((viejo) => viejo.remove());
  document.body.append(dlg);
  pinta();
  dlg.showModal();
  busca.focus({ preventScroll: true });
  window.scrollTo({ top: alturaPrevia });
}

/** La casilla del editor: enseña lo elegido y abre el selector al pulsarla. */
function campoSelector(texto, vacio, alPulsar) {
  const boton = document.createElement("button");
  boton.type = "button";
  boton.className = "como-campo" + (texto ? "" : " vacio");
  boton.textContent = texto || vacio;
  boton.addEventListener("click", alPulsar);
  return boton;
}

function celda(texto, clase) {
  const td = document.createElement("td");
  if (clase) td.className = clase;
  if (texto !== undefined && texto !== null) td.textContent = texto;
  return td;
}
