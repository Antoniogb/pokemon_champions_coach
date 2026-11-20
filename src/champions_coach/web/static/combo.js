// Un buscador con lista desplegable, sin librerías.
//
// Hace falta porque hay 345 especies, 583 objetos y hasta 62 movimientos por
// Pokémon: un `<select>` con eso dentro no hay quien lo use.
//
// Un `<datalist>` habría sido más corto, pero no restringe lo que escribes:
// te deja dejar texto que no es ninguna opción, y entonces el editor dejaría
// de garantizar que solo eliges lo legal, que es su único motivo de ser. Aquí
// si lo que queda escrito no casa con nada, se vuelve a lo que había.
"use strict";

const COMBO_MAX = 60;

// "Pokémon" y "pokemon" tienen que encontrarse igual.
function normaliza(texto) {
  return texto
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase();
}

function creaCombo({
  opciones, valor, alElegir, vacio, permiteVacio = true, tipos = null, categorias = null,
}) {
  const envoltorio = document.createElement("div");
  envoltorio.className = "combo";

  const input = document.createElement("input");
  input.type = "text";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.placeholder = vacio || "Buscar…";

  const lista = document.createElement("div");
  lista.className = "combo-lista";
  lista.hidden = true;

  // El filtro por tipo es una barra fija dentro del desplegable; las filas
  // van aparte para poder repintarlas sin tocar la barra.
  const filas = document.createElement("div");
  filas.className = "combo-filas";

  envoltorio.append(input, lista);

  let elegido = valor || null;
  let resaltado = -1;
  let visibles = [];
  let filtro = null;
  let categoria = null;
  let escrito = false;

  const chapas = new Map();
  if (tipos && tipos.length) {
    const barra = document.createElement("div");
    barra.className = "combo-tipos";
    for (const t of tipos) {
      const chapa = chipTipo(t.id, t.name);
      chapa.classList.add("filtrable");
      // `mousedown` + preventDefault: si dejáramos que el input perdiera el
      // foco, el `blur` cerraría la lista antes de aplicar el filtro.
      chapa.addEventListener("mousedown", (ev) => {
        ev.preventDefault();
        filtro = filtro === t.id ? null : t.id;
        for (const [id, c] of chapas) c.classList.toggle("activa", id === filtro);
        resaltado = -1;
        pintaActual();
      });
      chapas.set(t.id, chapa);
      barra.append(chapa);
    }
    lista.append(barra);
  }

  const botones = new Map();
  if (categorias && categorias.length) {
    const barra = document.createElement("div");
    barra.className = "combo-categorias";
    for (const c of categorias) {
      const boton = document.createElement("span");
      boton.className = `categoria cat-${c.id}`;
      boton.textContent = c.name;
      boton.addEventListener("mousedown", (ev) => {
        ev.preventDefault();
        categoria = categoria === c.id ? null : c.id;
        for (const [id, b] of botones) b.classList.toggle("activa", id === categoria);
        resaltado = -1;
        pintaActual();
      });
      botones.set(c.id, boton);
      barra.append(boton);
    }
    lista.append(barra);
  }
  lista.append(filas);

  const nombreDe = (id) => {
    const o = opciones.find((x) => x.id === id);
    return o ? o.name : "";
  };

  const sincroniza = () => {
    input.value = elegido ? nombreDe(elegido) : "";
  };

  function cierra() {
    lista.hidden = true;
    resaltado = -1;
    escrito = false;
    sincroniza();
  }

  // Mientras no se escriba nada, en la casilla está el nombre de lo ya
  // elegido, que NO es una búsqueda: si contara, filtrar por tipo dejaría la
  // lista vacía ("Incineroar" + tipo Hielo no es nadie).
  function pintaActual() {
    pinta(escrito ? input.value : "");
  }

  function elige(id) {
    elegido = id;
    cierra();
    alElegir(id);
  }

  function pinta(texto) {
    const clave = normaliza(texto.trim());
    let porTipo = filtro
      ? opciones.filter((o) => (o.tipos || []).includes(filtro))
      : opciones;
    if (categoria) porTipo = porTipo.filter((o) => o.categoria === categoria);
    visibles = (clave
      ? porTipo.filter((o) => normaliza(o.name).includes(clave) || o.id.includes(clave))
      : porTipo
    ).slice(0, COMBO_MAX);

    filas.replaceChildren();
    if (permiteVacio && !clave && !filtro && !categoria) {
      const fila = document.createElement("div");
      fila.className = "combo-fila vacia";
      fila.textContent = vacio || "— ninguno —";
      fila.addEventListener("mousedown", (ev) => { ev.preventDefault(); elige(null); });
      filas.append(fila);
    }
    visibles.forEach((o, i) => {
      const fila = document.createElement("div");
      fila.className = "combo-fila" + (i === resaltado ? " resaltada" : "");
      fila.append(nodo("span", "combo-nombre", o.name));
      if (o.tipos && o.tipos.length) {
        const chapas = document.createElement("span");
        chapas.className = "combo-chapas";
        o.tipos.forEach((id, j) => chapas.append(chipTipo(id, (o.tiposEs || [])[j])));
        fila.append(chapas);
      }
      if (o.extra) {
        const extra = document.createElement("span");
        extra.className = "combo-extra";
        extra.textContent = o.extra;
        fila.append(extra);
      }
      fila.addEventListener("mousedown", (ev) => { ev.preventDefault(); elige(o.id); });
      filas.append(fila);
    });
    if (!visibles.length) {
      const fila = document.createElement("div");
      fila.className = "combo-fila vacia";
      fila.textContent = filtro || categoria ? "nada con ese filtro" : "nada que encaje";
      filas.append(fila);
    }
    lista.hidden = false;
  }

  input.addEventListener("focus", () => { input.select(); escrito = false; pintaActual(); });
  input.addEventListener("input", () => { resaltado = -1; escrito = true; pinta(input.value); });
  input.addEventListener("blur", () => setTimeout(cierra, 80));

  input.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      if (lista.hidden) pintaActual();
      const paso = ev.key === "ArrowDown" ? 1 : -1;
      resaltado = Math.max(0, Math.min(visibles.length - 1, resaltado + paso));
      pintaActual();
      lista.querySelector(".resaltada")?.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      if (resaltado >= 0 && visibles[resaltado]) elige(visibles[resaltado].id);
      else if (visibles.length === 1) elige(visibles[0].id);
      else cierra();
    } else if (ev.key === "Escape") {
      cierra();
      input.blur();
    }
  });

  sincroniza();
  return envoltorio;
}
