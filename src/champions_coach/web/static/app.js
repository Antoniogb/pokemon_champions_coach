// Editor de equipos + análisis en vivo.
//
// La regla de la casa: el editor **solo ofrece lo legal**. Los movimientos
// salen del learnset de esa especie, las habilidades de las que tiene, y los
// SP tienen su tope. Si no se puede elegir, no se puede equivocar uno.
//
// Aquí no se calcula nada: lo que se pinta viene de la API.
"use strict";

const $ = (sel) => document.querySelector(sel);
const STATS = ["hp", "atk", "def", "spa", "spd", "spe"];
const STATS_ES = { hp: "PS", atk: "Atq", def: "Def", spa: "AtEs", spd: "DefEs", spe: "Vel" };

const estado = {
  dex: null,
  porId: new Map(),
  equipo: [],
  seleccion: null,
  opciones: new Map(),   // especie -> lo elegible y su uso, cacheado
  limites: { sp_total: 66, sp_stat: 32, moves: 4, team: 6 },
};

const EJEMPLO = `Incineroar @ Sitrus Berry
Ability: Intimidate
Level: 50
EVs: 31 HP / 15 Def / 20 SpD
Sassy Nature
- Fake Out
- Parting Shot
- Flare Blitz
- Darkest Lariat

Garchomp @ Life Orb
Ability: Rough Skin
Level: 50
EVs: 2 HP / 32 Atk / 32 Spe
Jolly Nature
- Earthquake
- Dragon Claw
- Protect
- Stomping Tantrum`;

function el(tag, clase, texto) {
  const nodo = document.createElement(tag);
  if (clase) nodo.className = clase;
  if (texto !== undefined) nodo.textContent = texto;
  return nodo;
}

function nuevoMiembro(speciesId) {
  const especie = estado.porId.get(speciesId);
  return {
    species: speciesId,
    item: null,
    ability: especie && especie.abilities.length ? especie.abilities[0] : null,
    nature: "serious",
    sp: { hp: 0, atk: 0, def: 0, spa: 0, spd: 0, spe: 0 },
    moves: [],
    level: 50,
    nickname: null,
    gender: null,
  };
}

function totalSp(miembro) {
  return STATS.reduce((suma, s) => suma + (miembro.sp[s] || 0), 0);
}

// --- Huecos ---------------------------------------------------------------

function pintaHuecos() {
  const destino = $("#huecos");
  destino.replaceChildren();
  estado.equipo.forEach((miembro, indice) => {
    const especie = estado.porId.get(miembro.species);
    const hueco = el("div", "hueco" + (indice === estado.seleccion ? " activo" : ""));
    hueco.addEventListener("click", () => seleccionar(indice));

    const quitar = el("button", "quitar", "×");
    quitar.title = "Quitar";
    quitar.addEventListener("click", (ev) => {
      ev.stopPropagation();
      estado.equipo.splice(indice, 1);
      if (estado.seleccion !== null && estado.seleccion >= estado.equipo.length) {
        estado.seleccion = estado.equipo.length ? estado.equipo.length - 1 : null;
      }
      refrescar();
    });
    hueco.append(quitar);

    if (especie) {
      const img = el("img");
      img.src = especie.sprite;
      img.alt = especie.name;
      // Champions se inventa Megas que no existen en el juego principal y
      // Showdown no tiene arte para ellas: 12 de 345. Se cae al nombre.
      img.addEventListener("error", () => img.remove());
      hueco.append(img);
      hueco.append(el("div", "nombre", especie.name));
      const chapas = el("div", "chapas");
      especie.types.forEach((t, i) => chapas.append(chipTipo(t, especie.types_es[i])));
      hueco.append(chapas);
    } else {
      hueco.append(el("div", "nombre", miembro.species));
    }
    destino.append(hueco);
  });

  if (estado.equipo.length < estado.limites.team) {
    const añadir = el("div", "hueco vacio-slot", "+");
    añadir.title = "Añadir un Pokémon";
    añadir.addEventListener("click", () => {
      const primero = estado.dex.species[0];
      estado.equipo.push(nuevoMiembro(primero.id));
      estado.seleccion = estado.equipo.length - 1;
      refrescar();
    });
    destino.append(añadir);
  }
}

// --- Editor ---------------------------------------------------------------

function campo(etiqueta, control) {
  const envoltorio = el("label", "campo");
  envoltorio.append(el("span", null, etiqueta), control);
  return envoltorio;
}

function selector(opciones, valor, alCambiar, vacio) {
  const sel = el("select");
  if (vacio !== undefined) {
    const op = el("option", null, vacio);
    op.value = "";
    sel.append(op);
  }
  for (const o of opciones) {
    const op = el("option", null, o.name);
    op.value = o.id;
    if (o.id === valor) op.selected = true;
    sel.append(op);
  }
  sel.addEventListener("change", () => alCambiar(sel.value || null));
  return sel;
}

const SIN_USO = { moves: [], items: {}, abilities: {}, natures: {}, spreads_seen: 0, fallo: "" };

/**
 * Lo elegible para una especie, cacheado.
 *
 * > [!warning] Si esto falla, se dice
 * > Antes se devolvía la lista vacía y la página se quedaba tan ancha: sin
 * > ningún movimiento que elegir y sin explicar por qué. Pasa de verdad —
 * > basta con que el servidor que esté levantado sea de antes de que existiera
 * > este endpoint—, así que el fallo viaja en los datos y el editor lo pinta.
 */
async function opcionesDe(speciesId) {
  if (estado.opciones.has(speciesId)) return estado.opciones.get(speciesId);
  let datos;
  try {
    const r = await fetch(`/api/species/${encodeURIComponent(speciesId)}/options`);
    datos = r.ok
      ? await r.json()
      : { ...SIN_USO, fallo: `el servidor ha contestado ${r.status} a /options` };
  } catch (e) {
    datos = { ...SIN_USO, fallo: `no he podido hablar con el servidor (${e.message})` };
  }
  estado.opciones.set(speciesId, datos);
  return datos;
}

/**
 * "62.8 %", o nada si de eso no se ha visto ningún uso.
 *
 * Lo que se ha visto poquísimo sale como "<0.1 %" y no como "0.0 %": no es
 * lo mismo que nadie lo lleve que que lo lleven cuatro.
 */
function porcentaje(tasa) {
  if (!tasa) return "";
  return tasa < 0.001 ? "<0.1 %" : `${(tasa * 100).toFixed(1)} %`;
}

/** Para los `<select>`, que no tienen columna aparte donde poner el %. */
function etiquetaConUso(nombre, tasa) {
  return tasa ? `${nombre} · ${porcentaje(tasa)}` : nombre;
}

/**
 * Ordena por uso con ESA especie, dejando detrás lo que nadie ha llevado.
 *
 * Lo que no aparece en las estadísticas no se quita: sigue siendo legal, solo
 * que nadie lo ha jugado. Esconderlo sería la interfaz opinando.
 */
function porUso(opciones, tasas) {
  return opciones
    .map((o) => ({ ...o, usage: tasas[o.id] || null, extra: porcentaje(tasas[o.id]) }))
    .sort((a, b) => (b.usage || 0) - (a.usage || 0) || a.name.localeCompare(b.name));
}

async function pintaEditor() {
  const panel = $("#editor");
  if (estado.seleccion === null || !estado.equipo[estado.seleccion]) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const miembro = estado.equipo[estado.seleccion];
  const especie = estado.porId.get(miembro.species);
  panel.replaceChildren();
  const titulo = el("div", "titulo-editor");
  titulo.append(el("h2", null, `Hueco ${estado.seleccion + 1}`));
  if (especie) {
    const chapas = el("div", "chapas");
    especie.types.forEach((t, i) => chapas.append(chipTipo(t, especie.types_es[i])));
    titulo.append(chapas);
  }
  panel.append(titulo);

  // Lo que lleva la gente con ESTA especie: ordena objeto, habilidad,
  // naturaleza y movimientos, y pone el porcentaje al lado.
  const uso = await opcionesDe(miembro.species);
  if (uso.fallo) {
    const aviso = el("div", "pendiente");
    aviso.append(el("strong", null, "No he podido cargar los movimientos:"));
    aviso.append(el("p", null, `${uso.fallo}. Si acabas de actualizar, reinicia el servidor.`));
    panel.append(aviso);
  }

  const campos = el("div", "campos");
  campos.append(campo("Pokémon", campoSelector(
    especie ? especie.name : miembro.species,
    "Elegir Pokémon…",
    () => abreSelectorEspecie(miembro.species, (v) => {
      // Cambiar de especie no conserva el set del anterior: sus movimientos
      // no son los de este. Mismo criterio que `check_change` en el núcleo.
      estado.equipo[estado.seleccion] = nuevoMiembro(v);
      refrescar();
    }),
  )));

  const habilidades = porUso(
    (especie ? especie.abilities : []).map((a) => ({ id: a, name: a })),
    uso.abilities,
  );
  campos.append(campo("Habilidad", selector(
    habilidades.map((a) => ({ id: a.id, name: etiquetaConUso(a.name, a.usage) })),
    miembro.ability,
    (v) => { miembro.ability = v; refrescar(); },
    "— ninguna —",
  )));

  campos.append(campo("Objeto", creaCombo({
    opciones: porUso(estado.dex.items, uso.items),
    valor: miembro.item,
    vacio: "— sin objeto —",
    alElegir: (v) => { miembro.item = v; refrescar(); },
  })));

  const naturalezas = porUso(
    estado.dex.natures.map((n) => ({
      id: n.id,
      name: n.up ? `${n.name} (+${STATS_ES[n.up]} / −${STATS_ES[n.down]})` : `${n.name} (neutra)`,
    })),
    uso.natures,
  );
  campos.append(campo("Naturaleza", selector(
    naturalezas.map((n) => ({ id: n.id, name: etiquetaConUso(n.name, n.usage) })),
    miembro.nature,
    (v) => { miembro.nature = v || "serious"; refrescar(); },
  )));
  panel.append(campos);

  const porNombre = new Map(uso.moves.map((m) => [m.id, m]));
  const caja = el("div", "campos");
  for (let i = 0; i < estado.limites.moves; i++) {
    const elegido = miembro.moves[i] || null;
    const ficha = elegido ? porNombre.get(elegido) : null;
    caja.append(campo(`Movimiento ${i + 1}`, campoSelector(
      ficha ? ficha.name : elegido,
      "— vacío —",
      () => abreSelectorMovimiento(uso.moves, elegido, (v) => {
        const lista = miembro.moves.slice();
        if (v) lista[i] = v; else lista.splice(i, 1);
        miembro.moves = lista.filter(Boolean);
        refrescar();
      }),
    )));
  }
  panel.append(caja);

  panel.append(pintaSp(miembro, especie));
}

function seleccionar(indice) {
  estado.seleccion = indice;
  refrescar();
}

// --- Análisis -------------------------------------------------------------

let temporizador = null;

function refrescar() {
  pintaHuecos();
  const pintado = pintaEditor();
  clearTimeout(temporizador);
  temporizador = setTimeout(analizar, 350);
  return pintado;
}

async function analizar() {
  const destino = $("#resultado");
  if (!estado.equipo.length) {
    destino.replaceChildren();
    return;
  }
  try {
    const r = await fetch("/api/analyze-team", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ team: { regulation: estado.dex.regulation, members: estado.equipo } }),
    });
    if (!r.ok) {
      destino.replaceChildren(el("p", "error", "El equipo todavía no es analizable."));
      return;
    }
    pinta(await r.json());
  } catch (e) {
    destino.replaceChildren(el("p", "error", "Sin servidor: " + e.message));
  }
}

// --- Importar / exportar --------------------------------------------------

async function cargarPaste(texto) {
  const error = $("#error-paste");
  error.hidden = true;
  const r = await fetch("/api/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ paste: texto }),
  });
  const datos = await r.json();
  if (!r.ok) {
    const d = datos.detail;
    error.textContent = typeof d === "object" && d && d.mensaje
      ? `Línea ${d.linea}: ${d.mensaje}`
      : JSON.stringify(d);
    error.hidden = false;
    return false;
  }
  estado.equipo = datos.team.members.map((m) => ({ ...m, sp: { ...m.sp } }));
  estado.seleccion = null;
  pintaHuecos();
  pinta(datos);
  return true;
}

async function copiarPaste() {
  const r = await fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ team: { regulation: estado.dex.regulation, members: estado.equipo } }),
  });
  if (!r.ok) return;
  const { paste } = await r.json();
  await navigator.clipboard.writeText(paste);
  const boton = $("#exportar");
  boton.textContent = "¡Copiado!";
  setTimeout(() => { boton.textContent = "Copiar paste"; }, 1400);
}

// --- Arranque -------------------------------------------------------------

/**
 * Lo que esta página necesita que le dé `/api/dex`.
 *
 * > [!warning] Los estáticos y el Python no se actualizan a la vez
 * > El servidor lee el HTML, el CSS y el JS **del disco en cada petición**,
 * > pero el Python se cargó al arrancar. Así que basta con no reiniciar para
 * > tener la página nueva hablando con una API vieja: desaparecen los
 * > movimientos, desaparece el filtro por tipo... y nada falla a la vista.
 * > Por eso se comprueba al arrancar y se dice en grande.
 */
const CAMPOS_DEX = ["species", "items", "natures", "types", "categories", "limits", "formula"];

function avisaDeServidorViejo(faltan) {
  const aviso = el("div", "desfasado");
  aviso.append(el("strong", null, "El servidor que tienes levantado es más viejo que esta página."));
  aviso.append(el("p", null,
    `Le falta: ${faltan.join(", ")}. Ciérralo y vuelve a abrirlo con ` +
    "`python -m champions_coach web`. Mientras tanto faltarán cosas en el editor."));
  document.querySelector("main").prepend(aviso);
}

async function arrancar() {
  const r = await fetch("/api/dex");
  estado.dex = await r.json();

  const faltan = CAMPOS_DEX.filter((c) => estado.dex[c] === undefined);
  if (faltan.length) {
    avisaDeServidorViejo(faltan);
    // Valores vacíos para que la página siga pintando lo que sí tiene.
    for (const campo of faltan) estado.dex[campo] = campo === "limits" ? {} : [];
  }

  estado.limites = estado.dex.limits;
  for (const especie of estado.dex.species) estado.porId.set(especie.id, especie);

  const salud = await (await fetch("/api/health")).json();
  const uso = salud.has_usage
    ? `${salud.usage.month} · ${Number(salud.usage.battles).toLocaleString("es")} combates`
    : "sin estadísticas de uso";
  $("#estado").textContent =
    `Regulación ${salud.regulation} · ${salud.species} especies · ${uso}`;

  pintaHuecos();
}

$("#importar").addEventListener("click", () => $("#dlg-importar").showModal());
$("#cerrar-importar").addEventListener("click", () => $("#dlg-importar").close());
$("#cargar").addEventListener("click", async () => {
  if (await cargarPaste($("#paste").value)) $("#dlg-importar").close();
});
$("#ejemplo").addEventListener("click", () => {
  $("#paste").value = EJEMPLO;
  $("#dlg-importar").showModal();
});
$("#exportar").addEventListener("click", copiarPaste);

arrancar();


// --- Stat Points ----------------------------------------------------------

/** Lo máximo que puede valer una stat sin pasarse del total. */
function topeDe(miembro, stat) {
  const otros = totalSp(miembro) - (miembro.sp[stat] || 0);
  return Math.max(0, Math.min(estado.limites.sp_stat, estado.limites.sp_total - otros));
}

function statFinal(base, sp, efecto) {
  // Misma cuenta que `sp.py`, con las constantes que manda el servidor: a
  // nivel 50 con IV 31 la formula se reduce a `base + offset + sp`, y la
  // naturaleza es un entero x11/10 o x9/10. Las constantes NO se escriben
  // aqui: vienen de las funciones de Python.
  const f = estado.dex.formula;
  if (efecto === "hp") return base + f.hp_offset + sp;
  const bruto = base + f.stat_offset + sp;
  if (efecto > 0) return Math.floor((bruto * f.nature_up[0]) / f.nature_up[1]);
  if (efecto < 0) return Math.floor((bruto * f.nature_down[0]) / f.nature_down[1]);
  return bruto;
}

function efectoNaturaleza(nature, stat) {
  const n = estado.dex.natures.find((x) => x.id === nature);
  if (!n || stat === "hp") return 0;
  if (n.up === stat) return 1;
  if (n.down === stat) return -1;
  return 0;
}

function pintaSp(miembro, especie) {
  const caja = el("div", "sp-caja");
  const rejilla = el("div", "sp");
  const aviso = el("p", "restantes");

  const refrescaAviso = () => {
    const restan = estado.limites.sp_total - totalSp(miembro);
    const bst = especie ? STATS.reduce((a, s) => a + especie.base_stats[s], 0) : 0;
    aviso.textContent =
      `Te quedan ${restan} SP de ${estado.limites.sp_total}` +
      (especie ? `  ·  Suma de stats base: ${bst}` : "");
    aviso.classList.toggle("agotado", restan === 0);
  };

  for (const stat of STATS) {
    const base = especie ? especie.base_stats[stat] : 0;
    const efecto = stat === "hp" ? "hp" : efectoNaturaleza(miembro.nature, stat);

    const fila = el("div", "sp-fila");
    fila.append(el("span", "sp-nombre", STATS_ES[stat]));
    fila.append(el("span", "sp-base", String(base)));

    const numero = el("input", "sp-num");
    numero.type = "number";
    numero.min = "0";
    numero.max = String(estado.limites.sp_stat);
    numero.value = String(miembro.sp[stat] || 0);

    const rango = el("input", "sp-rango");
    rango.type = "range";
    rango.min = "0";
    rango.max = String(estado.limites.sp_stat);
    rango.value = String(miembro.sp[stat] || 0);

    const clase = efecto === 1 ? "sp-final sube" : efecto === -1 ? "sp-final baja" : "sp-final";
    const final = el("span", clase);
    const pintaFinal = () => {
      const v = statFinal(base, miembro.sp[stat] || 0, efecto);
      final.textContent = (efecto === 1 ? "+" : efecto === -1 ? "−" : "") + v;
    };

    // Los 66 SP son un presupuesto, no seis topes sueltos: si no caben, se
    // recorta a lo que quede en vez de dejar un equipo ilegal. Es lo mismo
    // que hace el teambuilder de Showdown.
    const aplica = (bruto) => {
      const v = Math.max(0, Math.min(topeDe(miembro, stat), Number(bruto) || 0));
      miembro.sp[stat] = v;
      rango.value = String(v);
      numero.value = String(v);
      pintaFinal();
      refrescaAviso();
      clearTimeout(temporizador);
      temporizador = setTimeout(() => { pintaHuecos(); analizar(); }, 350);
    };

    rango.addEventListener("input", () => aplica(rango.value));
    numero.addEventListener("change", () => aplica(numero.value));

    pintaFinal();
    fila.append(numero, rango, final);
    rejilla.append(fila);
  }

  refrescaAviso();
  caja.append(el("div", "sp-cabecera"), rejilla, aviso);
  const cab = caja.querySelector(".sp-cabecera");
  for (const titulo of ["", "Base", "SP", "", "Final"]) cab.append(el("span", null, titulo));
  return caja;
}

/** Lo máximo que puede valer una stat sin pasarse del total. */
function topeDe(miembro, stat) {
  const otros = totalSp(miembro) - (miembro.sp[stat] || 0);
  return Math.max(0, Math.min(estado.limites.sp_stat, estado.limites.sp_total - otros));
}

// --- Los dos selectores en tabla (estilo VGC Multi Calc) ------------------

/**
 * Lista de especies, con tipos, habilidades, stats base y total.
 *
 * Agrupada en "Meta" y "El resto": las que alguien ha jugado primero, el
 * resto detrás. Ninguna se esconde; las 345 siguen ahí.
 */
function abreSelectorEspecie(valor, alElegir) {
  const filas = estado.dex.species.map((e) => ({
    id: e.id,
    name: e.name,
    tipos: e.types,
    grupo: e.usage ? "Meta" : "El resto",
    celdas: () => {
      const tdNombre = celda();
      const img = el("img", "mini");
      img.src = e.sprite;
      img.alt = "";
      img.loading = "lazy";
      img.addEventListener("error", () => img.remove());
      tdNombre.append(img, el("span", null, e.name));

      const tdTipos = celda();
      const chapas = el("div", "chapas");
      e.types.forEach((t, i) => chapas.append(chipTipo(t, e.types_es[i])));
      tdTipos.append(chapas);

      const total = STATS.reduce((a, s) => a + e.base_stats[s], 0);
      return [
        tdNombre,
        tdTipos,
        celda((e.ability_names || e.abilities).join(", "), "suave"),
        ...STATS.map((s) => celda(e.base_stats[s], "num")),
        celda(total, "num fuerte"),
        celda(porcentaje(e.usage), "num suave"),
      ];
    },
  }));

  abreSelector({
    titulo: "Pokémon",
    columnas: [
      { titulo: "Nombre" },
      { titulo: "Tipos" },
      { titulo: "Habilidades" },
      ...STATS.map((s) => ({ titulo: STATS_ES[s], clase: "num" })),
      { titulo: "Total", clase: "num" },
      { titulo: "Uso", clase: "num" },
    ],
    filas,
    tipos: estado.dex.types,
    valor,
    alElegir,
  });
}

/** Lista de movimientos de ESA especie: categoría, tipo, potencia, qué hace. */
function abreSelectorMovimiento(movimientos, valor, alElegir) {
  const filas = movimientos.map((m) => ({
    id: m.id,
    name: m.name,
    tipos: m.type ? [m.type] : [],
    categoria: m.category,
    grupo: m.usage ? "Lo que se juega" : "El resto que aprende",
    celdas: () => {
      const tdTipo = celda();
      if (m.type) tdTipo.append(chipTipo(m.type, m.type_es));
      const tdCat = celda();
      // Clase propia: la del filtro es `categoria`, y mezclarlas hacía que
      // "la categoría activa" fuesen también las 45 de las filas.
      tdCat.append(el("span", `chapa-cat cat-${m.category}`, m.category_es));
      return [
        celda(m.name),
        tdCat,
        tdTipo,
        // Potencia 0 en un movimiento de estado no es "pega 0": es que no pega.
        celda(m.power || "—", "num"),
        celda(m.accuracy === null ? "—" : `${m.accuracy} %`, "num"),
        celda(m.pp === null ? "—" : m.pp, "num"),
        celda(m.target_es, "suave"),
        celda(m.short_desc, "suave desc"),
        celda(porcentaje(m.usage), "num suave"),
      ];
    },
  }));

  abreSelector({
    titulo: "movimiento",
    columnas: [
      { titulo: "Nombre" },
      { titulo: "Cat." },
      { titulo: "Tipo" },
      { titulo: "Pot.", clase: "num" },
      { titulo: "Prec.", clase: "num" },
      { titulo: "PP", clase: "num" },
      { titulo: "Objetivo" },
      { titulo: "Qué hace" },
      { titulo: "Uso", clase: "num" },
    ],
    filas,
    tipos: estado.dex.types,
    categorias: estado.dex.categories,
    valor,
    alElegir,
  });
}
