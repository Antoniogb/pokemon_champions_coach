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
  dano: {
    rival: null,
    rivalSet: null,   // null = usar el set más jugado
    modo: "uno",      // "uno" (cruce) o "meta" (un ataque contra varios)
    movimiento: null, // el ataque del modo meta
    setDelMeta: null, // el último set del meta que nos ha dado el servidor
    top: 12,          // cuántos del meta mirar en la vista "contra el meta"
    weather: "none",
    screen: "none",
    doubles: true,
    critical: false,
  },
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

    // Las infracciones traen el índice del miembro (`member` en el informe),
    // así que se puede señalar el hueco en vez de dejarlo en una lista de
    // texto que hay que ir casando a ojo.
    const fallos = (estado.infracciones || []).filter((v) => v.member === indice);
    if (fallos.length) {
      hueco.classList.add("infractor");
      hueco.title = fallos.map((v) => v.message).join("\n");
    }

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

    const mueve = (destinoIndice) => (ev) => {
      ev.stopPropagation();
      const [sacado] = estado.equipo.splice(indice, 1);
      estado.equipo.splice(destinoIndice, 0, sacado);
      estado.seleccion = destinoIndice;
      refrescar();
    };
    // Las dos flechas siempre, y la que no se puede usar se queda invisible
    // pero ocupando: si no, la que queda se desplaza y bailan los huecos.
    const orden = el("div", "orden");
    for (const [texto, destinoIndice, titulo] of [
      ["‹", indice - 1, "Mover a la izquierda"],
      ["›", indice + 1, "Mover a la derecha"],
    ]) {
      const boton = el("button", "mover", texto);
      boton.title = titulo;
      if (destinoIndice < 0 || destinoIndice >= estado.equipo.length) {
        boton.classList.add("invisible");
      } else {
        boton.addEventListener("click", mueve(destinoIndice));
      }
      orden.append(boton);
    }
    hueco.append(orden);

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
      // Antes metía el primero de la lista (Sneasler) sin preguntar. Ahora
      // abre el selector, que es lo que uno quería hacer de todos modos.
      abreSelectorEspecie(null, (v) => {
        estado.equipo.push(nuevoMiembro(v));
        ponEspecie(estado.equipo.length - 1, v);
      });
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

/**
 * El set más jugado de una especie, o `null` si de esa no hay datos.
 *
 * Lo calcula el servidor con `most_used_set`, el mismo que usa el consejero
 * al sustituir una especie: el botón y el agente no pueden proponer sets
 * distintos. Aquí no se arma ningún set a mano.
 */
async function setMasUsado(speciesId) {
  try {
    const r = await fetch(`/api/species/${encodeURIComponent(speciesId)}/common-set`);
    if (!r.ok) return null;
    const set = await r.json();
    return set && set.moves && set.moves.length ? set : null;
  } catch {
    return null;
  }
}

/**
 * Pone una especie en un hueco, con el set más jugado si lo hay.
 *
 * Cambiar de especie nunca conserva el set del anterior: sus movimientos no
 * son los de este (mismo criterio que `check_change`). Lo que sí hace es
 * dejarlo jugable de salida en vez de vacío.
 */
async function ponEspecie(indice, speciesId) {
  const set = await setMasUsado(speciesId);
  estado.equipo[indice] = set
    ? { ...set, sp: { ...set.sp }, moves: [...set.moves] }
    : nuevoMiembro(speciesId);
  estado.seleccion = indice;
  await refrescar();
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
    // Sin editor no hay panel de daño: que un slider de otro sitio no
    // dispare una petición contra un hueco que ya no está.
    refrescaDano = () => {};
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

  const rellenar = el("button", "secundario relleno", "Set más usado");
  rellenar.type = "button";
  rellenar.title = "Pone el set más jugado de esta especie, el mismo que propone el consejero";
  rellenar.addEventListener("click", async () => {
    const set = await setMasUsado(miembro.species);
    if (!set) {
      // Que no parezca que el botón no hace nada: de esa especie no hay
      // partidas, y eso es un dato, no un fallo.
      rellenar.textContent = "de esta especie no hay datos";
      setTimeout(() => { rellenar.textContent = "Set más usado"; }, 1800);
      return;
    }
    estado.equipo[estado.seleccion] = { ...set, sp: { ...set.sp }, moves: [...set.moves] };
    await refrescar();
  });
  titulo.append(rellenar);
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
    () => abreSelectorEspecie(miembro.species, (v) => ponEspecie(estado.seleccion, v)),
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
  panel.append(pintaDano(miembro));
}

function seleccionar(indice) {
  estado.seleccion = indice;
  refrescar();
}

// --- Análisis -------------------------------------------------------------

let temporizador = null;

function refrescar() {
  guardaEquipo();
  pintaHuecos();
  const pintado = pintaEditor();
  clearTimeout(temporizador);
  temporizador = setTimeout(analizar, 350);
  return pintado;
}

// --- Guardado en el navegador --------------------------------------------
//
// El equipo vive en `localStorage`, que es de este navegador y de nadie más:
// no se manda a ningún sitio. Es lo que ya hacía la página con el equipo
// pegado —nada salía de aquí— solo que ahora sobrevive a recargar (RNF-08).
//
// Todo va envuelto en try/catch porque en ventana privada, o con el
// almacenamiento bloqueado, leer o escribir **lanza**; y quedarse sin
// guardado es molesto, pero quedarse sin página es otra cosa.

const CLAVE_ACTUAL = "champions-coach:equipo";
const CLAVE_GUARDADOS = "champions-coach:equipos";

function leeJSON(clave, porDefecto) {
  try {
    const texto = localStorage.getItem(clave);
    return texto ? JSON.parse(texto) : porDefecto;
  } catch {
    return porDefecto;
  }
}

function escribeJSON(clave, valor) {
  try {
    localStorage.setItem(clave, JSON.stringify(valor));
    return true;
  } catch {
    return false;
  }
}

function guardaEquipo() {
  escribeJSON(CLAVE_ACTUAL, estado.equipo);
}

function equiposGuardados() {
  const guardados = leeJSON(CLAVE_GUARDADOS, {});
  return guardados && typeof guardados === "object" ? guardados : {};
}

/**
 * Recupera el equipo de la última vez.
 *
 * Se tira lo que ya no exista en el dex: la BD se regenera con cada `pull` y
 * una especie puede dejar de ser legal. Mejor perder un hueco que arrastrar
 * un equipo que el núcleo va a rechazar sin que se entienda por qué.
 */
function recuperaEquipo() {
  const guardado = leeJSON(CLAVE_ACTUAL, []);
  if (!Array.isArray(guardado)) return [];
  const vivos = guardado.filter((m) => m && estado.porId.has(m.species));
  if (vivos.length !== guardado.length) {
    estado.avisoGuardado =
      `Me he dejado ${guardado.length - vivos.length} Pokémon del equipo guardado: ` +
      "ya no están en esta regulación.";
  }
  return vivos.slice(0, estado.limites.team);
}

/**
 * Pinta en rojo los huecos que incumplen algo.
 *
 * Quién incumple lo dice el informe (`member`), no se deduce aquí: la página
 * no decide qué es legal, solo enseña dónde cae lo que ha dicho el núcleo.
 */
function marcaInfractores(legalidad) {
  estado.infracciones = (legalidad && legalidad.violations) || [];
  pintaHuecos();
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
    const datos = await r.json();
    pinta(datos);
    marcaInfractores(datos.legality);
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
  guardaEquipo();
  pinta(datos);
  marcaInfractores(datos.legality);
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

  pintaGuardados();
  estado.equipo = recuperaEquipo();
  if (estado.avisoGuardado) {
    const aviso = el("div", "pendiente");
    aviso.append(el("strong", null, "Al recuperar el equipo:"));
    aviso.append(el("p", null, estado.avisoGuardado));
    document.querySelector("main").prepend(aviso);
  }
  if (estado.equipo.length) {
    estado.seleccion = 0;
    refrescar();
  } else {
    pintaHuecos();
  }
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

// --- Equipos guardados ----------------------------------------------------

function pintaGuardados(seleccionado) {
  const sel = $("#equipos");
  const nombres = Object.keys(equiposGuardados()).sort((a, b) => a.localeCompare(b));
  sel.replaceChildren();
  const vacio = el("option", null, nombres.length ? "— equipos guardados —" : "— nada guardado —");
  vacio.value = "";
  sel.append(vacio);
  for (const nombre of nombres) {
    const op = el("option", null, nombre);
    op.value = nombre;
    if (nombre === seleccionado) op.selected = true;
    sel.append(op);
  }
  $("#borrar-equipo").disabled = !sel.value;
}

$("#guardar").addEventListener("click", () => {
  if (!estado.equipo.length) return;
  const nombre = (prompt("¿Con qué nombre lo guardo?") || "").trim();
  if (!nombre) return;
  const guardados = equiposGuardados();
  guardados[nombre] = estado.equipo;
  if (!escribeJSON(CLAVE_GUARDADOS, guardados)) {
    alert("Este navegador no me deja guardar (¿ventana privada?).");
    return;
  }
  pintaGuardados(nombre);
});

$("#equipos").addEventListener("change", () => {
  const nombre = $("#equipos").value;
  $("#borrar-equipo").disabled = !nombre;
  if (!nombre) return;
  const guardado = equiposGuardados()[nombre];
  if (!Array.isArray(guardado)) return;
  // Copia, para que editar el equipo cargado no toque el guardado hasta que
  // lo vuelvas a guardar tú.
  estado.equipo = JSON.parse(JSON.stringify(guardado));
  estado.seleccion = estado.equipo.length ? 0 : null;
  refrescar();
});

$("#borrar-equipo").addEventListener("click", () => {
  const nombre = $("#equipos").value;
  if (!nombre || !confirm(`¿Borro "${nombre}"? Esto no se deshace.`)) return;
  const guardados = equiposGuardados();
  delete guardados[nombre];
  escribeJSON(CLAVE_GUARDADOS, guardados);
  pintaGuardados();
});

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

/**
 * Las seis filas de SP de un set.
 *
 * `alCambiar` existe porque esto sirve para dos cosas: los SP de tu equipo
 * (que rehacen el análisis) y los del rival en la calculadora (que solo
 * rehacen el daño). La rejilla y el tope de 66 son los mismos.
 */
function pintaSp(miembro, especie, alCambiar) {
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
      // Mover SP es justo cuando uno quiere ver el daño cambiar ("¿aguanta
      // con 32 en PS?"), así que el panel se repinta también. Con espera:
      // arrastrando un slider salen decenas de eventos.
      temporizador = setTimeout(
        alCambiar || (() => { pintaHuecos(); analizar(); refrescaDano(); }),
        350,
      );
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

// --- Daño (RF-18 en la web) ----------------------------------------------
//
// El cruce contra un rival, en las dos direcciones: en dobles "le quito el
// 80 %" no se lee sin saber que "me quita el 95 %". El set del rival lo pone
// el servidor (el más jugado) y se enseña entero: un número de daño sin
// decir contra qué set es un número que engaña.

let fichaDano = 0;

/**
 * Repinta **solo** los números del panel de daño.
 *
 * La pone `pintaDano` cada vez que se dibuja el editor. Existe para que
 * mover un slider de SP no tenga que reconstruir medio editor: eso perdería
 * el arrastre y el foco justo cuando estás afinando.
 */
let refrescaDano = () => {};

function pintaDano(miembro) {
  const caja = el("section", "dano");

  const cabecera = el("div", "dano-cabecera");
  cabecera.append(el("h3", null, "Daño"));

  cabecera.append(selectorModo());

  const rival = estado.dano.rival || (estado.dex.species[0] && estado.dex.species[0].id);
  const nombreRival = (estado.porId.get(rival) || {}).name || rival;
  if (estado.dano.modo === "uno") {
    cabecera.append(campoSelector(`contra ${nombreRival}`, "contra…", () =>
      abreSelectorEspecie(rival, (v) => {
        // Cambiar de rival tira el set a medida: era de otra especie.
        estado.dano.rival = v;
        estado.dano.rivalSet = null;
        refrescar();
      }),
    ));
  } else {
    cabecera.append(selectorAtaque(miembro));
    cabecera.append(selector(
      [
        { id: "12", name: "los 12 más usados" },
        { id: "30", name: "los 30 más usados" },
        { id: "100", name: "los 100 más usados" },
        { id: "300", name: "todos los que se juegan" },
      ],
      String(estado.dano.top),
      (v) => { estado.dano.top = Number(v) || 12; refrescar(); },
    ));
  }

  const mandos = el("div", "dano-mandos");
  mandos.append(selector(
    [
      { id: "none", name: "sin clima" },
      { id: "sun", name: "Sol" },
      { id: "rain", name: "Lluvia" },
      { id: "sand", name: "Tormenta de arena" },
      { id: "snow", name: "Nieve" },
    ],
    estado.dano.weather,
    (v) => { estado.dano.weather = v || "none"; refrescar(); },
  ));
  mandos.append(selector(
    [
      { id: "none", name: "sin pantalla" },
      { id: "reflect", name: "Reflejo" },
      { id: "lightscreen", name: "Pantalla Luz" },
      { id: "auroraveil", name: "Velo Aurora" },
    ],
    estado.dano.screen,
    (v) => { estado.dano.screen = v || "none"; refrescar(); },
  ));
  mandos.append(interruptor("Crítico", estado.dano.critical, (v) => {
    estado.dano.critical = v;
    refrescar();
  }));
  mandos.append(interruptor("Dobles", estado.dano.doubles, (v) => {
    estado.dano.doubles = v;
    refrescar();
  }));
  cabecera.append(mandos);
  caja.append(cabecera);

  // Los resultados y el editor del rival van **separados a propósito**: los
  // números se repintan solos cada vez que cambia algo, y si el editor
  // estuviera dentro se reconstruiría debajo del dedo mientras arrastras su
  // slider, que es la peor manera de perder un arrastre.
  const resultados = el("div", "dano-cuerpo");
  resultados.append(el("p", "vacio", "calculando…"));
  caja.append(resultados);
  if (estado.dano.modo === "uno") caja.append(editorRival(rival));

  refrescaDano = () => {
    // El testigo evita que una respuesta vieja pise a una nueva: al mover un
    // slider salen varias peticiones y no tienen por qué volver en orden.
    const mio = ++fichaDano;
    const peticion = estado.dano.modo === "uno"
      ? Promise.all([calculaDano(miembro, rival), opcionesDe(rival)]).then(
          ([datos]) => [pintaCruce(datos), datos],
        )
      : calculaContraElMeta(miembro).then((datos) => [pintaContraElMeta(datos), datos]);
    peticion.then(([nodos, datos]) => {
      if (mio !== fichaDano) return;
      resultados.replaceChildren();
      if (!datos) {
        resultados.append(el("p", "vacio", "no he podido calcular el daño"));
        return;
      }
      for (const n of nodos) resultados.append(n);
    });
  };
  refrescaDano();
  return caja;
}

function interruptor(etiqueta, valor, alCambiar) {
  const envoltorio = el("label", "interruptor");
  const casilla = el("input");
  casilla.type = "checkbox";
  casilla.checked = !!valor;
  casilla.addEventListener("change", () => alCambiar(casilla.checked));
  envoltorio.append(casilla, el("span", null, etiqueta));
  return envoltorio;
}

async function calculaDano(miembro, rival) {
  if (!miembro.moves.length || !rival) return null;
  try {
    const r = await fetch("/api/matchup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        member: miembro,
        rival,
        rival_set: estado.dano.rivalSet,
        field: {
          weather: estado.dano.weather,
          screen: estado.dano.screen,
          doubles: estado.dano.doubles,
          critical: estado.dano.critical,
        },
      }),
    });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

function tablaDano(titulo, golpes) {
  const bloque = el("div", "dano-bloque");
  bloque.append(el("h4", null, titulo));
  if (!golpes.length) {
    bloque.append(el("p", "vacio", "ningún movimiento que haga daño"));
    return bloque;
  }
  const tabla = el("table", "tabla-dano");
  const cuerpo = el("tbody");
  for (const g of golpes) {
    const fila = el("tr");
    const tdNombre = celda();
    tdNombre.append(el("span", null, g.move_name));
    fila.append(tdNombre);
    const tdTipo = celda();
    tdTipo.append(chipTipo(g.type, g.type_es));
    fila.append(tdTipo);
    if (g.immune) {
      const td = celda("no le entra", "suave");
      td.colSpan = 3;
      fila.append(td);
    } else {
      fila.append(celda(`${g.min}-${g.max}`, "num"));
      fila.append(celda(`${g.min_percent} - ${g.max_percent} %`, "num fuerte"));
      fila.append(celda(g.summary, "suave"));
    }
    // Lo que ha contado, al alcance del ratón: la cuenta no es una caja negra.
    fila.title = g.applied.join("\n");
    cuerpo.append(fila);
  }
  tabla.append(cuerpo);
  bloque.append(tabla);
  return bloque;
}

function pieDano(datos) {
  const pie = el("div", "dano-pie");
  if (!datos.rival_has_stats) {
    pie.append(el("p", "aviso", `De ${datos.rival_name} no hay partidas: va sin set, así que `
      + "solo cuentan sus stats base."));
    return pie;
  }
  // El servidor dice qué set ha usado de verdad; decirlo mal es peor que no
  // decirlo, porque el número parece respaldado por el meta y no lo está.
  const origen = datos.using_meta_set ? "el set más jugado" : "el set que has puesto";
  pie.append(el("p", "suave", `Calculado contra ${origen}: ${datos.rival_summary}`));
  if (datos.unmodelled.length) {
    const lista = el("ul", "aviso");
    for (const a of datos.unmodelled) lista.append(el("li", null, a));
    pie.append(lista);
  }
  return pie;
}


// --- Los dos modos del panel de daño -------------------------------------

function selectorModo() {
  const grupo = el("div", "modos");
  for (const [id, etiqueta] of [["uno", "Contra uno"], ["meta", "Contra el meta"]]) {
    const boton = el("button", "modo" + (estado.dano.modo === id ? " activo" : ""), etiqueta);
    boton.type = "button";
    boton.addEventListener("click", () => {
      estado.dano.modo = id;
      refrescar();
    });
    grupo.append(boton);
  }
  return grupo;
}

/** En el modo meta se elige UN ataque: el de la pregunta "¿a quién tumbo?". */
function selectorAtaque(miembro) {
  const opciones = miembro.moves.map((id) => {
    const ficha = (estado.opciones.get(miembro.species) || SIN_USO).moves.find((m) => m.id === id);
    return { id, name: ficha ? ficha.name : id, categoria: ficha && ficha.category };
  }).filter((o) => o.categoria !== "status");

  if (!opciones.length) return el("span", "vacio", "este Pokémon no tiene ataques que hagan daño");
  if (!opciones.some((o) => o.id === estado.dano.movimiento)) {
    estado.dano.movimiento = opciones[0].id;
  }
  return selector(opciones, estado.dano.movimiento, (v) => {
    estado.dano.movimiento = v;
    refrescar();
  });
}

function pintaCruce(datos) {
  if (!datos) return [];
  // El set del meta se guarda para cuando pulses "A medida": es de donde se
  // parte, y así no hace falta otra petición.
  if (datos.using_meta_set) estado.dano.setDelMeta = datos.rival_set;
  return [
    tablaDano(`Le haces a ${datos.rival_name}`, datos.outgoing),
    tablaDano(`${datos.rival_name} te hace`, datos.incoming),
    pieDano(datos),
  ];
}

/**
 * El set del rival: el más jugado, o uno a medida.
 *
 * Al pasar a "a medida" se parte **del más jugado**, no de uno vacío: es el
 * punto de partida que uno quiere tocar, y además evita calcular contra un
 * rival sin objeto ni naturaleza sin darse cuenta.
 */
function editorRival(rival) {
  const caja = el("div", "rival-set");
  const barra = el("div", "rival-barra");
  barra.append(el("span", "suave", "Set del rival:"));

  for (const [aMedida, etiqueta] of [[false, "El más jugado"], [true, "A medida"]]) {
    const activo = !!estado.dano.rivalSet === aMedida;
    const boton = el("button", "modo" + (activo ? " activo" : ""), etiqueta);
    boton.type = "button";
    boton.addEventListener("click", async () => {
      estado.dano.rivalSet = aMedida ? await setDePartida(rival) : null;
      refrescar();
    });
    barra.append(boton);
  }
  caja.append(barra);

  if (!estado.dano.rivalSet) return caja;

  const suyo = estado.dano.rivalSet;
  const especie = estado.porId.get(rival);
  // Tocar el set del rival repinta los números, no el editor: si se
  // reconstruyera, se perdería el arrastre del slider a medio camino.
  const recalcula = () => refrescaDano();

  const campos = el("div", "campos");
  campos.append(campo("Habilidad", selector(
    (especie ? especie.abilities : []).map((a, i) => ({
      id: a,
      name: (especie.ability_names || especie.abilities)[i],
    })),
    suyo.ability,
    (v) => { suyo.ability = v; recalcula(); },
    "— ninguna —",
  )));
  campos.append(campo("Objeto", creaCombo({
    opciones: estado.dex.items,
    valor: suyo.item,
    vacio: "— sin objeto —",
    alElegir: (v) => { suyo.item = v; recalcula(); },
  })));
  campos.append(campo("Naturaleza", selector(
    estado.dex.natures.map((n) => ({
      id: n.id,
      name: n.up ? `${n.name} (+${STATS_ES[n.up]} / −${STATS_ES[n.down]})` : `${n.name} (neutra)`,
    })),
    suyo.nature,
    (v) => { suyo.nature = v || "serious"; recalcula(); },
  )));
  caja.append(campos);

  const movimientos = el("div", "campos");
  const aprendidos = (estado.opciones.get(rival) || SIN_USO).moves;
  for (let i = 0; i < estado.limites.moves; i++) {
    const elegido = suyo.moves[i] || null;
    const ficha = aprendidos.find((m) => m.id === elegido);
    movimientos.append(campo(`Movimiento ${i + 1}`, campoSelector(
      ficha ? ficha.name : elegido,
      "— vacío —",
      () => abreSelectorMovimiento(aprendidos, elegido, (v) => {
        const lista = suyo.moves.slice();
        if (v) lista[i] = v; else lista.splice(i, 1);
        suyo.moves = lista.filter(Boolean);
        recalcula();
      }),
    )));
  }
  caja.append(movimientos);
  if (especie) caja.append(pintaSp(suyo, especie, recalcula));
  return caja;
}

function pintaContraElMeta(datos) {
  if (!datos) return [];
  const bloque = el("div", "dano-bloque meta");
  const titulo = el("h4");
  titulo.append(document.createTextNode(`${datos.move_name} contra el meta`));
  titulo.append(chipTipo(datos.type, datos.type_es));
  bloque.append(titulo);

  const tabla = el("table", "tabla-dano");
  const cuerpo = el("tbody");
  for (const t of datos.targets) {
    const fila = el("tr");
    const tdNombre = celda();
    const img = el("img", "mini");
    img.src = t.sprite;
    img.alt = "";
    img.loading = "lazy";
    img.addEventListener("error", () => img.remove());
    tdNombre.append(img, el("span", null, t.name));
    fila.append(tdNombre);

    const tdTipos = celda();
    const chapas = el("div", "chapas");
    t.types.forEach((x, i) => chapas.append(chipTipo(x, t.types_es[i])));
    tdTipos.append(chapas);
    fila.append(tdTipos);

    if (t.immune) {
      const td = celda("no le entra", "suave");
      td.colSpan = 3;
      fila.append(td);
      // Cuánto se juega: con cien filas, es lo que dice a quién hacer caso.
      fila.append(celda(porcentaje(t.usage), "num suave uso"));
    } else {
      fila.append(celda(`${t.min}-${t.max}`, "num"));
      fila.append(barraDano(t.max_percent));
      fila.append(celda(t.summary, "suave"));
      fila.append(celda(porcentaje(t.usage), "num suave uso"));
    }
    if (!t.has_stats) fila.title = "de este no hay partidas: va sin set";
    cuerpo.append(fila);
  }
  tabla.append(cuerpo);
  bloque.append(tabla);

  const pie = el("div", "dano-pie");
  pie.append(el("p", "suave", "Cada uno con su set más jugado. Ordenados por lo que se llevan."));
  if (datos.unmodelled.length) {
    const lista = el("ul", "aviso");
    for (const a of datos.unmodelled.slice(0, 6)) lista.append(el("li", null, a));
    pie.append(lista);
  }
  return [bloque, pie];
}

/** El porcentaje como barra: comparar doce números a ojo no se puede. */
function barraDano(porcentaje) {
  const td = celda(null, "barra");
  const marco = el("div", "barra-marco");
  const relleno = el("div", "barra-relleno");
  relleno.style.width = `${Math.min(100, porcentaje)}%`;
  if (porcentaje >= 100) relleno.classList.add("tumba");
  else if (porcentaje >= 50) relleno.classList.add("media");
  marco.append(relleno);
  td.append(marco, el("span", "barra-texto", `${porcentaje} %`));
  return td;
}

async function calculaContraElMeta(miembro) {
  if (!estado.dano.movimiento) return null;
  try {
    const r = await fetch("/api/meta-damage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        member: miembro,
        move: estado.dano.movimiento,
        top: estado.dano.top,
        field: {
          weather: estado.dano.weather,
          screen: estado.dano.screen,
          doubles: estado.dano.doubles,
          critical: estado.dano.critical,
        },
      }),
    });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

/**
 * El set del que parte "A medida": el más jugado de esa especie.
 *
 * Se parte de él y no de uno vacío para no acabar calculando contra un rival
 * sin objeto ni naturaleza sin darse cuenta. Si ya lo tenemos de la última
 * respuesta se reutiliza; si no, se pide.
 */
async function setDePartida(rival) {
  const guardado = estado.dano.setDelMeta;
  if (guardado && guardado.species === rival) return JSON.parse(JSON.stringify(guardado));
  const delMeta = await setMasUsado(rival);
  return delMeta || { species: rival, item: null, ability: null, nature: "serious",
    sp: { hp: 0, atk: 0, def: 0, spa: 0, spd: 0, spe: 0 }, moves: [], level: 50 };
}
