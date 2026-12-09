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

// --- Idioma de los nombres ---------------------------------------------
//
// Los datos (dataset de Champions, mod de Showdown, Smogon) vienen en
// ingles y solo en ingles. La BD guarda ademas el nombre en espanol de
// cada cosa, y el servidor elige uno u otro segun el `idioma` que le
// mande cada peticion. Aqui solo se recuerda cual.
//
// El paste se queda en ingles pase lo que pase: es `/api/export` quien lo
// decide, no esta pagina. Showdown no importa un paste con `Rayo`.

const CLAVE_IDIOMA = "champions-coach:idioma";

function leeIdioma() {
  try {
    const guardado = localStorage.getItem(CLAVE_IDIOMA);
    return guardado === "en" ? "en" : "es";
  } catch {
    return "es";
  }
}

/** Mete el idioma en el cuerpo de un POST. */
function conIdioma(cuerpo) {
  return { ...cuerpo, idioma: estado.idioma };
}

/**
 * El nombre de un movimiento cualquiera, lo aprenda quien lo aprenda.
 *
 * La lista de movimientos del editor es la de la especie, así que uno que
 * no aprenda —traído en un paste y por tanto ilegal— no estaba en ninguna
 * lista y se pintaba con su identificador. Esto es para esos.
 */
function nombreMovimiento(id) {
  if (!id) return id;
  return estado.nombresMov.get(id) || id;
}

/** Mete el idioma en la query de un GET. */
function urlConIdioma(url) {
  return `${url}${url.includes("?") ? "&" : "?"}idioma=${estado.idioma}`;
}

const estado = {
  dex: null,
  nombresMov: new Map(),   // movimiento -> nombre, todos los del roster
  // Idioma de los NOMBRES del juego, no de la pagina: la pagina va en
  // espanol siempre. Se lee antes que nada porque la primera peticion,
  // la del dex, ya lo necesita. Por defecto espanol, que es quien usa
  // esto; quien prefiera los nombres de Showdown pone "en".
  idioma: leeIdioma(),
  porId: new Map(),
  equipo: [],
  seleccion: null,
  opciones: new Map(),   // especie -> lo elegible y su uso, cacheado
  limites: { sp_total: 66, sp_stat: 32, moves: 4, team: 6 },
  pestana: "editor",
  preview: {
    rivales: [],
    vista: "rejilla",
    dano: { miembro: 0, direccion: "outgoing", movimiento: null },
  },
  velocidad: { top: 20, stage: 0, tailwind: false, paralysed: false, trickRoom: false },
  dano: {
    rival: null,
    rivalSet: null,   // null = usar el set más jugado
    modo: "uno",      // "uno" (cruce) o "meta" (un ataque contra varios)
    movimiento: null, // el ataque del modo meta
    setDelMeta: null, // el último set del meta que nos ha dado el servidor
    top: 12,          // cuántos del meta mirar en la vista "contra el meta"
    direccion: "outgoing", // "outgoing" (le haces) o "incoming" (te hacen)
    weather: "none",
    screen: "none",
    doubles: true,
    critical: false,
    boosts: null,      // "atk:-1" y compañía; null = sin subidas
    rivalBoosts: null,
    status: null,      // "brn", "psn"…; null = sano
    rivalStatus: null,
    slowStart: true,   // Inicio Lento solo dura cinco turnos
  },
};

/**
 * Las subidas y bajadas que ofrece el panel de daño, una por lado.
 *
 * Una sola a la vez cubre lo que de verdad mueve el número (Intimidación, una
 * Danza Espada, un Chirrido) sin llenar la barra de mandos. El API acepta las
 * cuatro stats a la vez, así que ampliarlo es solo cosa de la página.
 */
const SUBIDAS = [
  { id: "todo:2", name: "+2 a todo (Comandar)" },
  { id: "atk:-1", name: "−1 Ataque (Intimidación)" },
  { id: "atk:-2", name: "−2 Ataque" },
  { id: "atk:1", name: "+1 Ataque" },
  { id: "atk:2", name: "+2 Ataque" },
  { id: "spa:-1", name: "−1 At. Especial" },
  { id: "spa:1", name: "+1 At. Especial" },
  { id: "spa:2", name: "+2 At. Especial" },
  { id: "def:-1", name: "−1 Defensa" },
  { id: "def:1", name: "+1 Defensa" },
  { id: "def:2", name: "+2 Defensa" },
  { id: "spd:-1", name: "−1 Def. Especial" },
  { id: "spd:1", name: "+1 Def. Especial" },
  { id: "spd:2", name: "+2 Def. Especial" },
];

/**
 * Los estados no volátiles que cambian el número.
 *
 * Parálisis, sueño y congelación no están: no tocan el daño por sí solos y
 * para Agallas o Escama Especial da igual cuál sea, así que meterlos solo
 * añadiría opciones que no cambian nada visible.
 */
const ESTADOS = [
  { id: "brn", name: "Quemado" },
  { id: "psn", name: "Envenenado" },
  { id: "tox", name: "Muy envenenado" },
];

/**
 * `"atk:-1"` -> `{ atk: -1 }`. Lo que no se nombra vale cero en el servidor.
 *
 * `"todo:2"` es Comandar: Dondozo con Tatsugiri al lado se lleva +2 en todo
 * de golpe, que es la única subida del juego que no cabe en una sola stat.
 */
function subidas(clave) {
  if (!clave) return {};
  const [stat, etapa] = clave.split(":");
  const valor = Number(etapa);
  if (stat === "todo") return { atk: valor, def: valor, spa: valor, spd: valor };
  return { [stat]: valor };
}

/** Si alguno de los dos lados puede llevar Inicio Lento. */
function hayInicioLento(miembro, rivalId) {
  const tiene = (id) => {
    const especie = estado.porId.get(id);
    return !!especie && especie.abilities.includes("slowstart");
  };
  if (miembro && (miembro.ability === "slowstart" || tiene(miembro.species))) return true;
  return estado.dano.modo === "uno" && !!rivalId && tiene(rivalId);
}

/**
 * Marca un mando que está puesto.
 *
 * Seis desplegables grises con "sin algo" escrito se leen como ruido, y un
 * "+2 Ataque" que se quedó de hace dos cálculos cambia todos los números sin
 * que se note. Así lo que no está por defecto se ve de un vistazo.
 */
function marca(control, puesto) {
  if (puesto) control.classList.add("puesto");
  return control;
}

/**
 * Un grupo de mandos con su dueño delante.
 *
 * La barra plana no decía de quién era cada desplegable hasta que lo abrías:
 * seis cajas iguales, todas con "sin algo". En tres grupos —la mesa, tú, el
 * rival— el dueño se lee sin tocar nada, y las opciones de dentro se quedan
 * cortas en vez de repetir "Tú:" trece veces.
 */
function grupoMandos(etiqueta, controles) {
  const caja = el("div", "grupo-mandos");
  caja.append(el("span", "quien", etiqueta));
  for (const control of controles) if (control) caja.append(control);
  return caja;
}

/** El estado de un lado. De quién es lo dice su grupo. */
function selectorEstado(quien) {
  const campo_ = quien === "mio" ? "status" : "rivalStatus";
  return marca(
    selector(
      ESTADOS,
      estado.dano[campo_],
      (v) => { estado.dano[campo_] = v; refrescar(); },
      "sin estado",
    ),
    !!estado.dano[campo_],
  );
}

/** Las subidas de un lado. */
function selectorSubidas(quien) {
  const campo_ = quien === "mio" ? "boosts" : "rivalBoosts";
  return marca(
    selector(
      SUBIDAS,
      estado.dano[campo_],
      (v) => { estado.dano[campo_] = v; refrescar(); },
      "sin subidas",
    ),
    !!estado.dano[campo_],
  );
}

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
    // Con la Mega puesta el hueco se pinta como la Mega —sprite, nombre y
    // tipos—, que es con lo que se está calculando. El equipo y el paste
    // siguen siendo la base: esto es solo lo que se ve.
    const megaDelHueco = miembro.mega ? megaPosible(miembro) : null;
    const especie = megaDelHueco || estado.porId.get(miembro.species);
    const hueco = el("div", "hueco" + (indice === estado.seleccion ? " activo" : ""));
    if (megaDelHueco) hueco.classList.add("megado");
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

function campo(etiqueta, ...controles) {
  const envoltorio = el("label", "campo");
  envoltorio.append(el("span", null, etiqueta), ...controles);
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
    const r = await fetch(urlConIdioma(`/api/species/${encodeURIComponent(speciesId)}/options`));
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

/** La habilidad que más se lleva con esta especie, de entre las suyas. */
async function habilidadMasUsada(especieId) {
  const especie = estado.porId.get(especieId);
  if (!especie || !especie.abilities.length) return null;
  const uso = (await opcionesDe(especieId)).abilities || {};
  // Aquí solo se mira el uso y se devuelve el id, así que el nombre da igual.
  const opciones = especie.abilities.map((a) => ({ id: a, name: a }));
  return porUso(opciones, uso)[0].id;
}

/**
 * Una Mega puesta a pelo pasa a ser su base, con la piedra y el botón.
 *
 * Elegir Garchomp-Mega en el selector —o traerlo en un paste— es decir
 * "quiero este bicho megaevolucionado", no "quiero registrar Garchomp-Mega":
 * eso último no es un equipo legal, en la hoja va Garchomp con Garchompite.
 * Se guarda así, y el hueco sale ya megaevolucionado, que es lo que pedías.
 *
 * La habilidad hay que mirarla: la de la Mega no es legal en la base (Sand
 * Force no la tiene Garchomp), así que si no vale se pone la más jugada.
 */
async function comoMega(miembro) {
  const elegida = estado.porId.get(miembro.species);
  if (!elegida || !elegida.mega_of || !elegida.required_item) return miembro;
  const base = estado.porId.get(elegida.mega_of);
  if (!base) return miembro;
  return {
    ...miembro,
    species: base.id,
    item: elegida.required_item,
    mega: true,
    ability: base.abilities.includes(miembro.ability)
      ? miembro.ability
      : await habilidadMasUsada(base.id),
  };
}

function normalizaMegas(miembros) {
  return Promise.all(miembros.map(comoMega));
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
  const miembro = set
    ? { ...set, sp: { ...set.sp }, moves: [...set.moves] }
    : nuevoMiembro(speciesId);
  estado.equipo[indice] = await comoMega(miembro);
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
    // Sin hueco elegido el panel no se esconde: `pintaPestanas` acaba de
    // dejar ahí el "elige un Pokémon", y esconderlo dejaba la pestaña en
    // blanco —se veía al importar un paste, que no elige hueco—.
    panel.hidden = false;
    // Sin editor no hay panel de daño: que un slider de otro sitio no
    // dispare una petición contra un hueco que ya no está.
    refrescaDano = () => {};
    return;
  }
  panel.hidden = false;
  const miembro = estado.equipo[estado.seleccion];
  const especie = estado.porId.get(miembro.species);
  // `especie` es lo que se guarda y se exporta; `mostrada` es con lo que se
  // calcula. Son la misma salvo con la Mega puesta, y ahí los tipos y las
  // stats base que se enseñan tienen que ser las de la Mega o el panel
  // estaría contando una cosa distinta de la que usa la calculadora.
  const megaActiva = miembro.mega ? megaPosible(miembro) : null;
  const mostrada = megaActiva || especie;
  panel.replaceChildren();
  const titulo = el("div", "titulo-editor");
  // El nombre delante y el hueco detrás, en pequeño: "Hueco 3" no dice cuál
  // de los seis estabas tocando, y el nombre sí.
  titulo.append(el("h2", null, mostrada ? mostrada.name : miembro.species));
  titulo.append(el("span", "numero-hueco", `hueco ${estado.seleccion + 1}`));
  if (mostrada) {
    const chapas = el("div", "chapas");
    mostrada.types.forEach((t, i) => chapas.append(chipTipo(t, mostrada.types_es[i])));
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

  // El nombre sale de `ability_names`, que el servidor manda ya en el idioma
  // elegido. Antes se enseñaba el identificador pelado (`intimidate`).
  const habilidades = porUso(
    (especie ? especie.abilities : []).map((a, i) => ({
      id: a,
      name: (especie.ability_names || especie.abilities)[i] || a,
    })),
    uso.abilities,
  );
  const selHabilidad = selector(
    habilidades.map((a) => ({ id: a.id, name: etiquetaConUso(a.name, a.usage) })),
    miembro.ability,
    (v) => { miembro.ability = v; refrescar(); },
    "— ninguna —",
  );
  const campoHabilidad = campo("Habilidad", selHabilidad);
  if (megaActiva) {
    // La Mega trae la suya puesta —Garchomp-Mega es Sand Force, no Rough
    // Skin—, así que lo que se guarda y lo que se calcula no coinciden.
    // Mejor decirlo que dejar que se note en los números.
    const suya = megaActiva.ability_names[0] || megaActiva.abilities[0] || "—";
    campoHabilidad.append(el("small", "nota-mega", `Al calcular: ${suya}`));
  }
  campos.append(campoHabilidad);

  campos.append(campo("Objeto", creaCombo({
    opciones: porUso(estado.dex.items, uso.items),
    valor: miembro.item,
    vacio: "— sin objeto —",
    alElegir: (v) => { miembro.item = v; refrescar(); },
  })));

  const mega = megaPosible(miembro);
  if (mega) {
    const boton = el("button", "secundario mega", mega.name);
    boton.type = "button";
    boton.setAttribute("aria-pressed", miembro.mega ? "true" : "false");
    boton.title = "Calcula con las stats y los tipos de la Mega. El equipo "
      + "y el paste siguen siendo la forma base, que es la que se registra.";
    boton.prepend(miniSprite(mega.sprite));
    boton.addEventListener("click", () => { miembro.mega = !miembro.mega; refrescar(); });
    campos.append(campo("Mega-evolución", boton));
  } else {
    if (miembro.mega) {
      // Le han quitado la piedra o cambiado de especie: la Mega ya no puede
      // ser, y dejar la marca puesta calcularía con otra cosa sin decirlo.
      miembro.mega = false;
    }
    // Tiene Mega pero no lleva la piedra. Saber *cuál* es la piedra obliga
    // a buscarla entre 300 objetos, así que el botón la pone de una vez.
    const suyas = megasDeEspecie(miembro.species);
    if (suyas.length) {
      const botones = suyas.map((suya) => {
        const piedra = nombreObjeto(suya.required_item);
        const boton = el("button", "secundario mega", `${suya.name} · ${piedra}`);
        boton.type = "button";
        boton.title = `${suya.name} necesita ${piedra}. Al pulsar se la pone en `
          + "el hueco, en lugar del objeto que lleve ahora.";
        boton.prepend(miniSprite(suya.sprite));
        boton.addEventListener("click", () => {
          miembro.item = suya.required_item;
          miembro.mega = true;
          refrescar();
        });
        return boton;
      });
      campos.append(campo("Mega-evolución", ...botones));
    }
  }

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
      ficha ? ficha.name : nombreMovimiento(elegido),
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

  panel.append(pintaSp(miembro, mostrada));
}

/**
 * El panel de daño, en su propia pestaña.
 *
 * Vive aparte del editor porque son dos cosas distintas: una es montar el
 * Pokémon y la otra es ver qué le hace al rival. Juntas obligaban a bajar
 * media pantalla cada vez.
 */
async function pintaPanelDano() {
  const panel = $("#panel-dano");
  panel.replaceChildren();
  if (estado.seleccion === null || !estado.equipo[estado.seleccion]) {
    panel.append(el("p", "vacio", "Elige un Pokémon de tu equipo para ver su daño."));
    refrescaDano = () => {};
    return;
  }
  const miembro = estado.equipo[estado.seleccion];
  // Hacen falta sus movimientos con nombre antes de pintar el selector de
  // ataque del modo meta; si no, saldrían identificadores crudos.
  await opcionesDe(miembro.species);
  panel.append(el("h2", null, `Daño de ${nombreDeMiembro(miembro)}`));
  panel.append(pintaDano(miembro));
}

/** El nombre para mostrar de un miembro, con su identificador de reserva. */
function nombreDeMiembro(miembro) {
  const especie = estado.porId.get(miembro.species);
  return especie ? especie.name : miembro.species;
}

function seleccionar(indice) {
  estado.seleccion = indice;
  // Pulsar un Pokémon es pedir editarlo, así que la pestaña va detrás.
  estado.pestana = "editor";
  refrescar();
}

// --- Análisis -------------------------------------------------------------

let temporizador = null;

function refrescar() {
  guardaEquipo();
  pintaHuecos();
  pintaPestanas();
  // Solo se pinta lo que se ve: las demás pestañas piden datos al servidor
  // y no tiene sentido calcular el daño contra cien del meta para dejarlo
  // escondido detrás de otra pestaña.
  let pintado = Promise.resolve();
  if (estado.pestana === "editor") pintado = pintaEditor();
  if (estado.pestana === "dano") pintado = pintaPanelDano();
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

/** La Mega a la que puede pasar este hueco, o `null`.
 *
 * Hacen falta las dos cosas: que la especie del hueco sea la base de una
 * Mega y que lleve puesta justo su piedra. Garchompita en Garchomp sí;
 * Garchompita en otro, no, y Garchomp sin piedra tampoco.
 */
function megaPosible(miembro) {
  if (!miembro || !miembro.item) return null;
  return estado.dex.species.find(
    (e) => e.mega_of === miembro.species && e.required_item === miembro.item,
  ) || null;
}

/** Las Megas de esta especie, lleve o no la piedra puesta.
 *
 * Es `megaPosible` sin mirar el objeto: sirve para ofrecer la piedra a quien
 * todavía no la lleva. Son varias más veces de las que uno diría: Charizard
 * y Raichu tienen X e Y, y Absol, Garchomp y Lucario tienen su Mega y su
 * Mega Z, cada una con su piedra. Se ofrecen todas.
 */
function megasDeEspecie(especieId) {
  return estado.dex.species
    .filter((e) => e.mega_of === especieId && e.required_item)
    .sort((a, b) => a.name.localeCompare(b.name));
}

function nombreObjeto(objetoId) {
  const objeto = (estado.dex.items || []).find((o) => o.id === objetoId);
  return objeto ? objeto.name : objetoId;
}

/** El sprite pequeño que va dentro del botón de Mega. */
function miniSprite(url) {
  const img = el("img", "mini");
  img.src = url;
  img.alt = "";
  img.loading = "lazy";
  img.addEventListener("error", () => img.remove());
  return img;
}

/** El equipo tal y como hay que calcularlo, con las Megas ya puestas.
 *
 * El hueco se queda en la forma base, que es la que se registra y la que
 * sale en el paste; lo que cambia son los números con los que se calcula.
 * La habilidad va con la forma —Mega Garchomp tiene Sand Force, no Rough
 * Skin—, así que se cambia también o saldría como ilegal.
 *
 * Los movimientos no hace falta tocarlos: las 87 Megas aprenden
 * exactamente lo mismo que su base, comprobado contra la BD.
 */
function conMega(miembro) {
  const mega = miembro && miembro.mega ? megaPosible(miembro) : null;
  if (!mega) return miembro;
  return { ...miembro, species: mega.id, ability: mega.abilities[0] || miembro.ability };
}

function equipoParaCalculos() {
  return estado.equipo.map(conMega);
}

async function analizar() {
  const destino = $("#resultado");
  if (!estado.equipo.length) {
    destino.replaceChildren();
    $("#velocidades").hidden = true;
    return;
  }
  try {
    const r = await fetch("/api/analyze-team", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(conIdioma({
        team: { regulation: estado.dex.regulation, members: equipoParaCalculos() },
      })),
    });
    if (!r.ok) {
      destino.replaceChildren(el("p", "error", "El equipo todavía no es analizable."));
      return;
    }
    const datos = await r.json();
    // El análisis se hace siempre, mire uno la pestaña que mire: de él salen
    // los huecos en rojo, que están a la vista todo el rato.
    pinta(datos);
    marcaInfractores(datos.legality);
    if (estado.pestana === "velocidades") pintaVelocidades();
    if (estado.pestana === "preview") pintaPreview();
    if (estado.pestana === "guia") pintaGuia();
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
    body: JSON.stringify(conIdioma({ paste: texto })),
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
  const crudos = datos.team.members.map((m) => ({ ...m, sp: { ...m.sp } }));
  estado.equipo = await normalizaMegas(crudos);
  // Abierto el primero, como al cargar un equipo guardado. Dejarlo en nada
  // mandaba a la pestaña del editor un "elige un Pokémon" justo después de
  // haber elegido seis.
  estado.seleccion = estado.equipo.length ? 0 : null;
  guardaEquipo();
  // Si el paste traía Megas, el informe que acaba de contestar el servidor
  // es de otro equipo que este: se vuelve a pedir en vez de enseñar aquel.
  if (estado.equipo.some((m, i) => m.species !== crudos[i].species)) {
    await refrescar();
    return true;
  }
  pinta(datos);
  marcaInfractores(datos.legality);
  // El informe ya está pintado con la respuesta que acabamos de recibir, pero
  // los huecos y el editor no. Sin esto la pestaña del editor se queda con el
  // "elige un Pokémon" que escribió `pintaPestanas` cuando aún no había
  // ninguno, justo después de haber pegado seis. Se repinta a mano en vez de
  // llamar a `refrescar()` para no pedir el mismo análisis dos veces.
  pintaHuecos();
  pintaPestanas();
  if (estado.pestana === "editor") await pintaEditor();
  if (estado.pestana === "dano") await pintaPanelDano();
  return true;
}

async function copiarPaste() {
  const r = await fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // Sin idioma a proposito: el paste sale siempre en ingles.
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
const CAMPOS_DEX = [
  "species", "items", "natures", "types", "categories", "limits", "formula", "move_names",
];

/**
 * Lo que esta página necesita que la API entienda.
 *
 * Los campos de arriba solo pillan al servidor viejo cuando le falta algo en
 * la *respuesta*. Un campo de *entrada* nuevo no se nota: Pydantic se traga
 * lo que no conoce y contesta tan tranquilo con lo de antes. Pasó con
 * `rivals`: las sub-pestañas del team preview pedían los seis del rival y el
 * servidor de la sesión anterior devolvía el meta, sin error por ningún
 * lado. Esta lista va contra `CAPACIDADES` de `api.py`.
 */
const CAPACIDADES = ["rivals", "preview-leads", "team-guide", "learners"];

function avisaDeServidorViejo(faltan) {
  const aviso = el("div", "desfasado");
  aviso.append(el("strong", null, "El servidor que tienes levantado es más viejo que esta página."));
  aviso.append(el("p", null,
    `Le falta: ${faltan.join(", ")}. Ciérralo y vuelve a abrirlo con ` +
    "`python -m champions_coach web`. Mientras tanto la página te enseñará " +
    "cosas que no son."));
  document.querySelector("main").prepend(aviso);
}

// Smogon publica el uso por formato, y el formato lleva dentro la
// regulación: `gen9championsvgc2026regmd`. De ahí se saca de qué regulación
// son las estadísticas, para poder decirlo cuando no son las de la activa.
function regulacionDelUso(formato) {
  const trozo = /reg([a-z0-9]+)$/.exec(String(formato || ""));
  if (!trozo) return "";
  const id = trozo[1].toUpperCase();
  return id.length === 2 ? `${id[0]}-${id[1]}` : id;
}

function enEspanol(iso) {
  if (!iso) return "?";
  const [ano, mes, dia] = String(iso).split("-");
  return `${dia}/${mes}/${ano}`;
}

async function arrancar() {
  const r = await fetch(urlConIdioma("/api/dex"));
  estado.dex = await r.json();

  const faltan = CAMPOS_DEX.filter((c) => estado.dex[c] === undefined);
  const sinCapacidad = CAPACIDADES.filter((c) => !(estado.dex.features || []).includes(c));
  if (faltan.length || sinCapacidad.length) {
    avisaDeServidorViejo([...faltan, ...sinCapacidad]);
    // Valores vacíos para que la página siga pintando lo que sí tiene.
    for (const campo of faltan) estado.dex[campo] = campo === "limits" ? {} : [];
  }

  estado.limites = estado.dex.limits;
  for (const especie of estado.dex.species) estado.porId.set(especie.id, especie);
  estado.nombresMov = new Map(Object.entries(estado.dex.move_names || {}));

  const salud = await (await fetch("/api/health")).json();
  // Las estadísticas van un mes por detrás y, al estrenar regulación, una
  // regulación entera por detrás: Smogon no publica el primer mes de M-D
  // hasta que M-D lleva un mes. Mientras tanto son las de M-C, de otro
  // roster, y eso cambia cuánto se puede fiar uno de ellas.
  const usoDe = regulacionDelUso(salud.usage && salud.usage.format);
  const otraRegulacion =
    usoDe && usoDe.toLowerCase() !== String(salud.regulation).toLowerCase();
  const uso = salud.has_usage
    ? `${salud.usage.month}${otraRegulacion ? ` de ${usoDe}` : ""} · ` +
      `${Number(salud.usage.battles).toLocaleString("es")} combates`
    : "sin estadísticas de uso";
  const linea = $("#estado");
  linea.textContent =
    `Regulación ${salud.regulation} · ${salud.species} especies · ${uso}`;
  // Caducada no es un error: los datos siguen siendo los de esa regulación
  // y los cálculos valen. Lo que ya no vale es la legalidad, así que se
  // dice y se deja que decida quien mira.
  // El roster puede ir por detrás de las reglas: pasa los días que van
  // desde que sale una regulación hasta que publican su delta.
  const roster = String(salud.roster_regulation || "");
  if (roster && roster.toLowerCase() !== String(salud.regulation).toLowerCase()) {
    linea.textContent += ` · roster todavía de ${roster.toUpperCase()}`;
  }
  // Y puede ir por delante: el mod de Showdown tiene el roster nuevo desde
  // el día uno, así que de ahí salen las altas mientras el delta no está.
  if (String(salud.roster_source || "").includes("pokemon-showdown")) {
    linea.textContent += " · roster de Showdown";
  }
  linea.classList.toggle("caducada", Boolean(salud.expired));
  if (salud.expired) {
    linea.textContent += ` · ⚠ caducó el ${enEspanol(salud.valid_until)}`;
  }

  pintaGuardados();
  estado.equipo = await normalizaMegas(recuperaEquipo());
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

// Cambiar de idioma recarga la página entera a propósito. El dex, las
// opciones cacheadas por especie y cada panel ya pintado llevan nombres
// dentro; repintarlos a mano es una lista que se queda corta sola y el
// fallo sería silencioso (media página en un idioma y media en otro). El
// equipo vive en localStorage, así que recargar no pierde nada.
const selectorIdioma = $("#idioma");
selectorIdioma.value = estado.idioma;
selectorIdioma.addEventListener("change", () => {
  try {
    localStorage.setItem(CLAVE_IDIOMA, selectorIdioma.value);
  } catch {
    // Ventana privada: no se puede recordar, así que al recargar volverá
    // al idioma de antes. Es eso o no dejar cambiarlo.
  }
  location.reload();
});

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

$("#equipos").addEventListener("change", async () => {
  const nombre = $("#equipos").value;
  $("#borrar-equipo").disabled = !nombre;
  if (!nombre) return;
  const guardado = equiposGuardados()[nombre];
  if (!Array.isArray(guardado)) return;
  // Copia, para que editar el equipo cargado no toque el guardado hasta que
  // lo vuelvas a guardar tú.
  estado.equipo = await normalizaMegas(JSON.parse(JSON.stringify(guardado)));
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

arrancar().then(pintaPestanas);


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
      // Con el daño en otra pestaña, `refrescaDano` no hace nada: al volver
      // a ella se repinta entera. Sigue aquí porque el set del rival SÍ se
      // toca con el panel delante.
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
const cacheAprenden = new Map();

/**
 * Quiénes aprenden un movimiento, como conjunto de identificadores.
 *
 * Va al servidor porque el learnset no está aquí: son 23.000 parejas y
 * mandarlas con el dex para filtrar una tabla sería cargar medio mega en
 * cada visita. Se cachea, que la respuesta no cambia mientras la página
 * esté abierta.
 *
 * `null` si no se ha podido preguntar: entonces no se filtra, y el
 * contador de la cabecera lo delata porque sigue diciendo 377.
 */
async function quienAprende(movimiento) {
  if (cacheAprenden.has(movimiento)) return cacheAprenden.get(movimiento);
  try {
    const r = await fetch(urlConIdioma(`/api/learners/${encodeURIComponent(movimiento)}`));
    if (!r.ok) return null;
    const datos = await r.json();
    const conjunto = new Set(datos.species);
    cacheAprenden.set(movimiento, conjunto);
    return conjunto;
  } catch {
    return null;
  }
}

/** Id -> nombre de todas las habilidades del roster, sin repetir. */
function habilidadesDelRoster() {
  const vistas = new Map();
  for (const e of estado.dex.species) {
    e.abilities.forEach((id, i) => {
      if (!vistas.has(id)) vistas.set(id, (e.ability_names || e.abilities)[i] || id);
    });
  }
  return [...vistas].map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name, "es"));
}

/**
 * Buscar un Pokémon por lo que sabe hacer, no por cómo se llama.
 *
 * Un equipo no se monta pensando «quiero a Incineroar», se monta pensando
 * «quiero algo con Sorpresa». El nombre es el final de la búsqueda, no el
 * principio, y hasta ahora el selector solo dejaba empezar por ahí.
 *
 * La habilidad se filtra aquí mismo: ya viene en la ficha de cada especie.
 * El movimiento hay que preguntarlo.
 */
function filtrosDeEspecie(repinta) {
  let aprenden = null;    // Set de ids, o null = sin filtro
  let habilidad = null;   // id, o null

  const movimientos = [...estado.nombresMov]
    .map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name, "es"));

  const comboMov = creaCombo({
    opciones: movimientos,
    valor: null,
    vacio: "Que aprenda…",
    alElegir: async (v) => {
      aprenden = v ? await quienAprende(v) : null;
      repinta();
    },
  });

  const comboHab = creaCombo({
    opciones: habilidadesDelRoster(),
    valor: null,
    vacio: "Con la habilidad…",
    alElegir: (v) => {
      habilidad = v || null;
      repinta();
    },
  });

  return {
    nodos: [comboMov, comboHab],
    pasa: (f) => {
      if (aprenden && !aprenden.has(f.id)) return false;
      if (habilidad && !(f.abilities || []).includes(habilidad)) return false;
      return true;
    },
  };
}

function abreSelectorEspecie(valor, alElegir) {
  const filas = estado.dex.species.map((e) => ({
    id: e.id,
    name: e.name,
    tipos: e.types,
    abilities: e.abilities,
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
      // `movil-no`: lo que se esconde en una pantalla estrecha. Elegir por
      // nombre, tipo y uso cabe; once columnas de stats, no.
      return [
        tdNombre,
        tdTipos,
        celda((e.ability_names || e.abilities).join(", "), "suave movil-no"),
        ...STATS.map((s) => celda(e.base_stats[s], "num movil-no")),
        celda(total, "num fuerte movil-no"),
        celda(porcentaje(e.usage), "num suave"),
      ];
    },
  }));

  abreSelector({
    titulo: "Pokémon",
    extras: filtrosDeEspecie,
    columnas: [
      { titulo: "Nombre" },
      { titulo: "Tipos" },
      { titulo: "Habilidades", clase: "movil-no" },
      ...STATS.map((s) => ({ titulo: STATS_ES[s], clase: "num movil-no" })),
      { titulo: "Total", clase: "num movil-no" },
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
    // En el móvil la columna "Qué hace" no cabe, pero es justo lo que hay
    // que leer en un movimiento de estado. Baja a su propia línea.
    extra: () => m.short_desc,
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
        celda(m.accuracy === null ? "—" : `${m.accuracy} %`, "num movil-no"),
        celda(m.pp === null ? "—" : m.pp, "num movil-no"),
        celda(m.target_es, "suave movil-no"),
        celda(m.short_desc, "suave desc movil-no"),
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
      { titulo: "Prec.", clase: "num movil-no" },
      { titulo: "PP", clase: "num movil-no" },
      { titulo: "Objetivo", clase: "movil-no" },
      { titulo: "Qué hace", clase: "movil-no" },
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

  // Sin título: el de la pestaña ya dice "Daño de <quien sea>".
  const cabecera = el("div", "dano-cabecera");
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
    cabecera.append(botonera(
      [["outgoing", "Le haces"], ["incoming", "Te hacen"]],
      estado.dano.direccion,
      (v) => { estado.dano.direccion = v; refrescar(); },
    ));
    // En "te hacen" no se elige movimiento: lo que importa es con cuál te
    // pega más fuerte cada uno, y eso lo decide su set, no tú.
    if (estado.dano.direccion === "outgoing") cabecera.append(selectorAtaque(miembro));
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

  const mandos = el("div", "dano-mandos por-lados");
  const clima = marca(
    selector(
      [
        { id: "none", name: "sin clima" },
        { id: "sun", name: "Sol" },
        { id: "rain", name: "Lluvia" },
        { id: "sand", name: "Tormenta de arena" },
        { id: "snow", name: "Nieve" },
      ],
      estado.dano.weather,
      (v) => { estado.dano.weather = v || "none"; refrescar(); },
    ),
    estado.dano.weather !== "none",
  );
  const pantalla = marca(
    selector(
      [
        { id: "none", name: "sin pantalla" },
        { id: "reflect", name: "Reflejo" },
        { id: "lightscreen", name: "Pantalla Luz" },
        { id: "auroraveil", name: "Velo Aurora" },
      ],
      estado.dano.screen,
      (v) => { estado.dano.screen = v || "none"; refrescar(); },
    ),
    estado.dano.screen !== "none",
  );
  // Inicio Lento solo cuando hay alguien que la lleve: un interruptor que no
  // hace nada en el 99 % de los cálculos es ruido en una barra ya llena.
  const lento = hayInicioLento(miembro, rival)
    ? interruptor("Inicio Lento", estado.dano.slowStart, (v) => {
      estado.dano.slowStart = v;
      refrescar();
    })
    : null;
  mandos.append(grupoMandos("Mesa", [
    clima,
    pantalla,
    interruptor("Dobles", estado.dano.doubles, (v) => {
      estado.dano.doubles = v;
      refrescar();
    }),
    interruptor("Crítico", estado.dano.critical, (v) => {
      estado.dano.critical = v;
      refrescar();
    }),
    lento,
  ]));
  mandos.append(grupoMandos("Tú", [selectorSubidas("mio"), selectorEstado("mio")]));
  mandos.append(grupoMandos("Rival", [selectorSubidas("suyo"), selectorEstado("suyo")]));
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
      body: JSON.stringify(conIdioma({
        member: conMega(miembro),
        rival,
        rival_set: estado.dano.rivalSet,
        boosts: subidas(estado.dano.boosts),
        rival_boosts: subidas(estado.dano.rivalBoosts),
        status: estado.dano.status || "none",
        rival_status: estado.dano.rivalStatus || "none",
        slow_start: estado.dano.slowStart,
        field: {
          weather: estado.dano.weather,
          screen: estado.dano.screen,
          doubles: estado.dano.doubles,
          critical: estado.dano.critical,
        },
      })),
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

/** Un grupo de botones donde solo uno está activo. */
function botonera(opciones, activo, alElegir) {
  const grupo = el("div", "modos");
  for (const [id, etiqueta] of opciones) {
    const boton = el("button", "modo" + (activo === id ? " activo" : ""), etiqueta);
    boton.type = "button";
    boton.addEventListener("click", () => alElegir(id));
    grupo.append(boton);
  }
  return grupo;
}

function selectorModo() {
  return botonera(
    [["uno", "Contra uno"], ["meta", "Contra el meta"]],
    estado.dano.modo,
    (v) => { estado.dano.modo = v; refrescar(); },
  );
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
    duelistaVelocidad(datos),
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
      ficha ? ficha.name : nombreMovimiento(elegido),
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

function pintaContraElMeta(datos, contra, conUso) {
  if (!datos) return [];
  const quienes = contra || "el meta";
  // El uso solo dice algo cuando las filas las ha elegido el meta: entre cien
  // es lo que te dice a quién hacer caso, y entre los seis que has puesto tú
  // no responde a nada.
  const uso = conUso !== false;
  const entrante = datos.direction === "incoming";
  const bloque = el("div", "dano-bloque meta");
  const titulo = el("h4");
  if (entrante) {
    titulo.append(document.createTextNode(`Lo que te hace ${quienes}`));
  } else {
    titulo.append(document.createTextNode(`${datos.move_name} contra ${quienes}`));
    titulo.append(chipTipo(datos.type, datos.type_es));
  }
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

    if (entrante) {
      // Con qué te pega: en la que entra es media respuesta.
      const tdMov = celda();
      tdMov.append(el("span", null, t.move_name), chipTipo(t.move_type, t.move_type_es));
      tdMov.className = "mov";
      fila.append(tdMov);
    }

    if (t.immune) {
      const td = celda("no le entra", "suave");
      td.colSpan = 3;
      fila.append(td);
      if (uso) fila.append(celda(porcentaje(t.usage), "num suave uso"));
    } else {
      fila.append(celda(`${t.min}-${t.max}`, "num"));
      fila.append(barraDano(t.max_percent));
      fila.append(celda(resumenCorto(t), "suave ko"));
      if (uso) fila.append(celda(porcentaje(t.usage), "num suave uso"));
    }
    // La frase entera, al pasar el ratón: en la tabla no cabe sin comerse
    // la barra, que es justo lo que sirve para comparar cien filas.
    fila.title = t.summary;
    if (!t.has_stats) fila.title += " · de este no hay partidas: va sin set";
    cuerpo.append(fila);
  }
  tabla.append(cuerpo);
  bloque.append(tabla);

  const pie = el("div", "dano-pie");
  pie.append(el("p", "suave", entrante
    ? "Cada uno con su set más jugado y su mejor golpe contra ti. Los que no "
      + "llevan ningún ataque no salen: no te hacen daño."
    : "Cada uno con su set más jugado. Ordenados por lo que se llevan."));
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

/**
 * El mismo golpe contra muchos.
 *
 * `opciones` deja al team preview pedir lo suyo (sus seis, su dirección, su
 * ataque) sin tocar el estado del panel de daño: son dos preguntas distintas
 * y cada una se acuerda de lo suyo. Las condiciones del campo sí son
 * comunes, porque el clima es uno.
 */
async function calculaContraElMeta(miembro, opciones) {
  const o = opciones || {};
  const direccion = o.direccion || estado.dano.direccion;
  const movimiento = "movimiento" in o ? o.movimiento : estado.dano.movimiento;
  if (direccion === "outgoing" && !movimiento) return null;
  try {
    const r = await fetch("/api/meta-damage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(conIdioma({
        member: conMega(miembro),
        direction: direccion,
        move: movimiento,
        rivals: o.rivales,
        top: estado.dano.top,
        boosts: subidas(estado.dano.boosts),
        rival_boosts: subidas(estado.dano.rivalBoosts),
        status: estado.dano.status || "none",
        rival_status: estado.dano.rivalStatus || "none",
        slow_start: estado.dano.slowStart,
        field: {
          weather: estado.dano.weather,
          screen: estado.dano.screen,
          doubles: estado.dano.doubles,
          critical: estado.dano.critical,
        },
      })),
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

/**
 * El desenlace en dos palabras: "OHKO", "OHKO 12 %", "2 golpes".
 *
 * La frase larga ("lo tumba de un golpe el 12.5 % de las veces") está bien
 * para una fila; en una tabla de cien se come el ancho de la barra, que es
 * lo único que deja comparar de un vistazo. La frase entera sigue estando
 * en el `title` de la fila.
 */
function resumenCorto(t) {
  if (t.immune) return "nada";
  if (!t.hits) return "no mata";
  if (t.ohko_chance >= 100) return "OHKO";
  if (t.ohko_chance > 0) return `OHKO ${Math.round(t.ohko_chance)} %`;
  return `${t.hits} golpes`;
}

// --- Tabla de velocidades (RF-19) ----------------------------------------
//
// En dobles el orden de ataque decide combates enteros, y la pregunta no es
// "¿cuánta Velocidad llevo?" sino "¿a quién le gano y por cuánto". Por eso
// va tu equipo y el meta en la MISMA lista, no en dos tablas.

let fichaVelocidad = 0;

async function pintaVelocidades() {
  const seccion = $("#velocidades");
  if (!estado.equipo.length) {
    seccion.hidden = true;
    return;
  }
  seccion.hidden = false;

  const mio = ++fichaVelocidad;
  const datos = await pideVelocidades();
  if (mio !== fichaVelocidad) return;

  seccion.replaceChildren();
  const cabecera = el("div", "cabecera-seccion");
  cabecera.append(el("h2", null, "Velocidades"));

  const mandos = el("div", "dano-mandos");
  mandos.append(selector(
    [
      { id: "0", name: "sin subidas" },
      { id: "1", name: "+1 Velocidad" },
      { id: "2", name: "+2 Velocidad" },
      { id: "-1", name: "−1 Velocidad" },
    ],
    String(estado.velocidad.stage),
    (v) => { estado.velocidad.stage = Number(v) || 0; pintaVelocidades(); },
  ));
  mandos.append(interruptor("Viento Afín", estado.velocidad.tailwind, (v) => {
    estado.velocidad.tailwind = v;
    pintaVelocidades();
  }));
  mandos.append(interruptor("Paralizado", estado.velocidad.paralysed, (v) => {
    estado.velocidad.paralysed = v;
    pintaVelocidades();
  }));
  mandos.append(interruptor("Espacio Raro", estado.velocidad.trickRoom, (v) => {
    estado.velocidad.trickRoom = v;
    pintaVelocidades();
  }));
  mandos.append(selector(
    [
      { id: "20", name: "con los 20 del meta" },
      { id: "50", name: "con los 50 del meta" },
      { id: "0", name: "solo mi equipo" },
    ],
    String(estado.velocidad.top),
    (v) => { estado.velocidad.top = Number(v); pintaVelocidades(); },
  ));
  cabecera.append(mandos);
  seccion.append(cabecera);

  if (!datos) {
    seccion.append(el("p", "vacio", "no he podido calcular las velocidades"));
    return;
  }

  if (datos.trick_room) {
    seccion.append(el("p", "suave", "Con Espacio Raro mueve antes el más lento: la lista va al revés."));
  }

  seccion.append(tablaVelocidad(datos, true));
}

/**
 * La tabla de quién mueve antes.
 *
 * Vive aparte de `pintaVelocidades` porque la pintan dos sitios: su pestaña
 * (contra el meta) y la del team preview (contra los seis que has puesto).
 * Es la misma tabla; lo único que cambia es contra quién.
 */
function tablaVelocidad(datos, conUso) {
  const tabla = el("table", "tabla-velocidad");
  const cuerpo = el("tbody");
  for (const fila of datos.rows) {
    const tr = el("tr", fila.mine ? "mio" : "");
    const tdNombre = celda();
    const img = el("img", "mini");
    img.src = fila.sprite;
    img.alt = "";
    img.loading = "lazy";
    img.addEventListener("error", () => img.remove());
    tdNombre.append(img, el("span", null, fila.name));
    if (fila.mine) tdNombre.append(el("span", "etiqueta-mio", "tuyo"));
    tr.append(tdNombre);

    tr.append(celda(fila.speed, "num fuerte"));
    // De dónde sale ese número, si no es el del set a secas.
    const detalle = fila.applied.length ? `${fila.base_speed} · ${fila.applied.join(" · ")}` : "";
    tr.append(celda(detalle, "suave"));
    tr.append(celda(fila.tied_with.length ? `empata con ${fila.tied_with.join(", ")}` : "", "empate"));
    tr.append(celda(fila.caveats.join(" · "), "suave aviso-velocidad"));
    if (conUso !== false) tr.append(celda(porcentaje(fila.usage), "num suave uso"));
    cuerpo.append(tr);
  }
  tabla.append(cuerpo);
  return tabla;
}

/** `rivales` manda una lista concreta; sin ella, el meta. */
async function pideVelocidades(rivales) {
  try {
    const r = await fetch("/api/speeds", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(conIdioma({
        team: { regulation: estado.dex.regulation, members: equipoParaCalculos() },
        rivals: rivales,
        top: estado.velocidad.top,
        stage: estado.velocidad.stage,
        tailwind: estado.velocidad.tailwind,
        paralysed: estado.velocidad.paralysed,
        trick_room: estado.velocidad.trickRoom,
      })),
    });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

/**
 * Quién mueve antes, arriba del cruce.
 *
 * En dobles esto decide el combate tanto como el daño: da igual que le
 * quites el 95 % si te tumba antes. Por eso va sobre las dos tablas y no
 * escondido en una esquina.
 */
function duelistaVelocidad(datos) {
  const v = datos.speed;
  const caja = el("div", "duelo-velocidad");

  const verdicto = el("p", "verdicto");
  if (v.faster === "tie") {
    verdicto.classList.add("empate");
    verdicto.textContent = `Empatáis a ${v.mine.speed} de Velocidad: quién va antes se decide a cara o cruz.`;
  } else if (v.faster === "mine") {
    verdicto.classList.add("ganas");
    verdicto.textContent = `Vas antes por ${v.difference} de Velocidad.`;
  } else {
    verdicto.classList.add("pierdes");
    verdicto.textContent = `Va antes ${datos.rival_name}, por ${v.difference} de Velocidad.`;
  }
  caja.append(verdicto);

  const detalle = el("div", "duelo-lados");
  for (const [etiqueta, lado] of [["Tú", v.mine], [datos.rival_name, v.rival]]) {
    const bloque = el("div", "duelo-lado");
    bloque.append(el("span", "duelo-nombre", etiqueta));
    bloque.append(el("span", "duelo-cifra", String(lado.speed)));
    if (lado.applied.length) {
      bloque.append(el("span", "suave", `${lado.base_speed} · ${lado.applied.join(" · ")}`));
    }
    for (const aviso of lado.caveats) bloque.append(el("span", "aviso-velocidad", aviso));
    detalle.append(bloque);
  }
  caja.append(detalle);
  return caja;
}

// --- Team preview: qué cuatro llevar (RF-21) -----------------------------
//
// En VGC enseñas seis y juegas cuatro, y esa decisión se toma en un minuto
// mirando los seis del rival. Esto cuenta golpes y Velocidad; **no simula el
// combate**, así que la rejilla entera se enseña al lado del resultado: el
// resumen es un resumen de algo que se puede mirar.

let fichaPreview = 0;

async function pintaPreview() {
  const seccion = $("#preview");
  seccion.replaceChildren();

  const cabecera = el("div", "cabecera-seccion");
  cabecera.append(el("h2", null, "Team preview"));
  if (estado.preview.rivales.length) {
    const acciones = el("div", "acciones");
    const limpiar = el("button", "secundario", "Vaciar");
    limpiar.type = "button";
    limpiar.addEventListener("click", () => {
      estado.preview.rivales = [];
      pintaPreview();
    });
    acciones.append(limpiar);
    cabecera.append(acciones);
  }
  seccion.append(cabecera);

  // Los huecos del rival, con el mismo selector en tabla de siempre.
  const huecos = el("div", "preview-rivales");
  estado.preview.rivales.forEach((id, i) => {
    const especie = estado.porId.get(id);
    const hueco = el("div", "hueco");
    const quitar = el("button", "quitar", "\u00d7");
    quitar.title = "Quitar";
    quitar.addEventListener("click", (ev) => {
      ev.stopPropagation();
      estado.preview.rivales.splice(i, 1);
      pintaPreview();
    });
    hueco.append(quitar);
    if (especie) {
      const img = el("img");
      img.src = especie.sprite;
      img.alt = especie.name;
      img.addEventListener("error", () => img.remove());
      hueco.append(img, el("div", "nombre", especie.name));
    }
    hueco.addEventListener("click", () => abreSelectorEspecie(id, (v) => {
      estado.preview.rivales[i] = v;
      pintaPreview();
    }));
    huecos.append(hueco);
  });
  if (estado.preview.rivales.length < 6) {
    const mas = el("div", "hueco vacio-slot", "+");
    mas.title = "Añadir un Pokémon del rival";
    mas.addEventListener("click", () => abreSelectorEspecie(null, (v) => {
      estado.preview.rivales.push(v);
      pintaPreview();
    }));
    huecos.append(mas);
  }
  seccion.append(huecos);

  if (!estado.preview.rivales.length) {
    seccion.append(el("p", "vacio", "Pon los Pokémon del rival y te digo cuáles cuatro llevar."));
    return;
  }
  if (!estado.equipo.length) {
    seccion.append(el("p", "vacio", "Monta tu equipo primero."));
    return;
  }

  // Tres preguntas sobre los mismos seis: quién gana el cruce, cuánto le
  // quito y quién va antes. Los huecos de arriba se quedan fuera de las
  // sub-pestañas porque son la entrada de las tres.
  seccion.append(botonera(
    [["rejilla", "Rejilla"], ["dano", "Daño"], ["velocidades", "Velocidades"]],
    estado.preview.vista,
    (v) => { estado.preview.vista = v; pintaPreview(); },
  ));

  const cuerpo = el("div", "preview-cuerpo");
  cuerpo.append(el("p", "vacio", "calculando…"));
  seccion.append(cuerpo);

  const mio = ++fichaPreview;
  if (estado.preview.vista === "dano") await cuerpoDanoPreview(cuerpo, mio);
  else if (estado.preview.vista === "velocidades") await cuerpoVelocidadesPreview(cuerpo, mio);
  else await cuerpoRejillaPreview(cuerpo, mio);
}

async function cuerpoRejillaPreview(cuerpo, mio) {
  const datos = await pidePreview();
  if (mio !== fichaPreview) return;
  cuerpo.replaceChildren();
  if (!datos) {
    cuerpo.append(el("p", "vacio", "no he podido calcular el team preview"));
    return;
  }
  cuerpo.append(guiaAperturas(datos));
  cuerpo.append(rejillaPreview(datos));
  cuerpo.append(el("p", "suave",
    "Cuenta golpes y Velocidad: no simula el combate. No hay cambios, ni Protección, "
    + "ni el compañero de al lado, que en dobles es media partida. Sirve para descartar "
    + "lo que no funciona, no para decidir por ti."));
}

/**
 * El daño de uno de los tuyos contra los seis que ha puesto el rival.
 *
 * Es la misma tabla del modo meta, pero contra su equipo en vez de contra
 * los más jugados: aquí ya sabes a quién te enfrentas, y la pregunta deja de
 * ser "¿a cuántos del meta?" para ser "¿a cuántos de estos?".
 */
async function cuerpoDanoPreview(cuerpo, mio) {
  const indice = Math.min(estado.preview.dano.miembro, estado.equipo.length - 1);
  estado.preview.dano.miembro = indice;
  const miembro = estado.equipo[indice];

  // Los nombres de los movimientos hacen falta para el selector de ataque.
  await opcionesDe(miembro.species);
  if (mio !== fichaPreview) return;

  cuerpo.replaceChildren();
  cuerpo.append(mandosDanoPreview(miembro));
  const resultados = el("div", "dano-cuerpo");
  resultados.append(el("p", "vacio", "calculando…"));
  cuerpo.append(resultados);

  const datos = await calculaContraElMeta(miembro, {
    rivales: estado.preview.rivales,
    direccion: estado.preview.dano.direccion,
    movimiento: estado.preview.dano.movimiento,
  });
  if (mio !== fichaPreview) return;
  resultados.replaceChildren();
  if (!datos) {
    resultados.append(el("p", "vacio", "no he podido calcular el daño"));
    return;
  }
  for (const n of pintaContraElMeta(datos, "su equipo", false)) resultados.append(n);
}

function mandosDanoPreview(miembro) {
  const mandos = el("div", "dano-mandos");

  mandos.append(selector(
    estado.equipo.map((m, i) => ({
      id: String(i),
      name: (estado.porId.get(m.species) || {}).name || m.species,
    })),
    String(estado.preview.dano.miembro),
    (v) => {
      estado.preview.dano.miembro = Number(v) || 0;
      estado.preview.dano.movimiento = null;
      pintaPreview();
    },
  ));

  mandos.append(botonera(
    [["outgoing", "Lo que hago"], ["incoming", "Lo que me hacen"]],
    estado.preview.dano.direccion,
    (v) => { estado.preview.dano.direccion = v; pintaPreview(); },
  ));

  if (estado.preview.dano.direccion === "outgoing") {
    const opciones = miembro.moves.map((id) => {
      const ficha = (estado.opciones.get(miembro.species) || SIN_USO).moves.find((m) => m.id === id);
      return { id, name: ficha ? ficha.name : id, categoria: ficha && ficha.category };
    }).filter((o) => o.categoria !== "status");

    if (!opciones.length) {
      mandos.append(el("span", "vacio", "este Pokémon no tiene ataques que hagan daño"));
    } else {
      if (!opciones.some((o) => o.id === estado.preview.dano.movimiento)) {
        estado.preview.dano.movimiento = opciones[0].id;
      }
      mandos.append(selector(opciones, estado.preview.dano.movimiento, (v) => {
        estado.preview.dano.movimiento = v;
        pintaPreview();
      }));
    }
  }

  // El clima y las pantallas son los del panel de daño a propósito: el clima
  // es uno, y tenerlo en dos sitios con dos valores distintos sería mentir.
  mandos.append(selector(
    [
      { id: "none", name: "sin clima" },
      { id: "sun", name: "Sol" },
      { id: "rain", name: "Lluvia" },
      { id: "sand", name: "Tormenta de arena" },
      { id: "snow", name: "Nieve" },
    ],
    estado.dano.weather,
    (v) => { estado.dano.weather = v || "none"; pintaPreview(); },
  ));
  mandos.append(interruptor("Crítico", estado.dano.critical, (v) => {
    estado.dano.critical = v;
    pintaPreview();
  }));
  return mandos;
}

/** Quién mueve antes: tu equipo y sus seis en la misma lista. */
async function cuerpoVelocidadesPreview(cuerpo, mio) {
  cuerpo.replaceChildren();
  cuerpo.append(mandosVelocidadPreview());
  const resultados = el("div", "dano-cuerpo");
  resultados.append(el("p", "vacio", "calculando…"));
  cuerpo.append(resultados);

  const datos = await pideVelocidades(estado.preview.rivales);
  if (mio !== fichaPreview) return;
  resultados.replaceChildren();
  if (!datos) {
    resultados.append(el("p", "vacio", "no he podido calcular las velocidades"));
    return;
  }
  if (datos.trick_room) {
    resultados.append(el("p", "suave",
      "Con Espacio Raro mueve antes el más lento: la lista va al revés."));
  }
  // Sin la columna de uso: estos seis los has elegido tú, no el meta.
  resultados.append(tablaVelocidad(datos, false));
}

function mandosVelocidadPreview() {
  const mandos = el("div", "dano-mandos");
  mandos.append(selector(
    [
      { id: "0", name: "sin subidas" },
      { id: "1", name: "+1 Velocidad" },
      { id: "2", name: "+2 Velocidad" },
      { id: "-1", name: "−1 Velocidad" },
    ],
    String(estado.velocidad.stage),
    (v) => { estado.velocidad.stage = Number(v) || 0; pintaPreview(); },
  ));
  mandos.append(interruptor("Viento Afín", estado.velocidad.tailwind, (v) => {
    estado.velocidad.tailwind = v;
    pintaPreview();
  }));
  mandos.append(interruptor("Paralizado", estado.velocidad.paralysed, (v) => {
    estado.velocidad.paralysed = v;
    pintaPreview();
  }));
  mandos.append(interruptor("Espacio Raro", estado.velocidad.trickRoom, (v) => {
    estado.velocidad.trickRoom = v;
    pintaPreview();
  }));
  return mandos;
}

const VEREDICTOS = { gano: "ganas", pierdo: "pierdes", justo: "justo" };

function rejillaPreview(datos) {
  const tabla = el("table", "tabla-preview");
  const detalle = el("div", "detalle-cruce vacio",
    "Toca una casilla para ver el cruce entero.");

  const cabecera = el("tr");
  cabecera.append(el("th", null, ""));
  for (const suyo of datos.theirs) {
    const th = el("th");
    const img = el("img", "mini");
    img.src = suyo.sprite;
    img.alt = suyo.name;
    img.title = suyo.name;
    img.addEventListener("error", () => {
      img.remove();
      th.append(el("span", null, suyo.name));
    });
    th.append(img);
    cabecera.append(th);
  }
  cabecera.append(el("th", null, "Balance"));
  const thead = el("thead");
  thead.append(cabecera);
  tabla.append(thead);

  const cuerpo = el("tbody");
  for (const mio of datos.mine) {
    const tr = el("tr", mio.bring ? "llevar" : "");
    const tdNombre = el("td", "preview-nombre");
    const img = el("img", "mini");
    img.src = mio.sprite;
    img.alt = "";
    img.addEventListener("error", () => img.remove());
    tdNombre.append(img, el("span", null, mio.name));
    if (mio.bring) tdNombre.append(el("span", "etiqueta-mio", "llevar"));
    tr.append(tdNombre);

    for (const suyo of datos.theirs) {
      // El rival viene como especie entera (`id`), no como una fila del
      // ranking (`species`): confundirlos dejaba la rejilla en blanco.
      const cruce = datos.pairs.find((c) => c.mine === mio.species && c.theirs === suyo.id);
      const td = el("td", "celda-cruce " + (cruce ? VEREDICTOS[cruce.verdict] : ""));
      if (cruce) {
        td.textContent = cruce.outgoing ? `${Math.round(cruce.outgoing.percent)}%` : "—";
        // El color es el resumen; el detalle entero, aparte. Con ratón, al
        // pasar por encima. Sin ratón —que es como se usa esto en el iPad—
        // tocando, porque un `title` en táctil no lo ve nadie.
        const texto = detalleCruce(cruce, mio.name, suyo.name);
        td.title = texto;
        td.tabIndex = 0;
        const mostrar = () => {
          for (const otra of tabla.querySelectorAll(".celda-cruce.elegida")) {
            otra.classList.remove("elegida");
          }
          td.classList.add("elegida");
          detalle.textContent = texto;
          detalle.classList.remove("vacio");
        };
        td.addEventListener("click", mostrar);
        td.addEventListener("keydown", (evento) => {
          if (evento.key === "Enter" || evento.key === " ") {
            evento.preventDefault();
            mostrar();
          }
        });
      }
      tr.append(td);
    }
    tr.append(celda(`${mio.wins}-${mio.losses}`, "num fuerte"));
    cuerpo.append(tr);
  }
  tabla.append(cuerpo);

  // Seis columnas de datos no caben en un móvil y no tienen por qué: la
  // tabla se desplaza de lado y el detalle se queda quieto debajo.
  const caja = el("div");
  const scroll = el("div", "tabla-scroll");
  scroll.append(tabla);
  caja.append(scroll, detalle);
  return caja;
}

function detalleCruce(cruce, miNombre, suNombre) {
  const golpes = (g) => (g
    ? `${g.move_name} ${g.percent} % (${g.hits ? g.hits + " golpes" : "no tumba"})`
    : "no le hace nada");
  let velocidad;
  if (cruce.my_speed === cruce.their_speed) {
    velocidad = `empatáis a ${cruce.my_speed} de Velocidad`;
  } else if (cruce.my_speed > cruce.their_speed) {
    velocidad = `vas antes (${cruce.my_speed} a ${cruce.their_speed})`;
  } else {
    velocidad = `va antes él (${cruce.their_speed} a ${cruce.my_speed})`;
  }
  return `${miNombre} -> ${golpes(cruce.outgoing)}\n`
    + `${suNombre} -> ${golpes(cruce.incoming)}\n${velocidad}`;
}

async function pidePreview() {
  try {
    const r = await fetch("/api/team-preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(conIdioma({
        team: { regulation: estado.dex.regulation, members: equipoParaCalculos() },
        rivals: estado.preview.rivales,
      })),
    });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

// --- Pestañas -------------------------------------------------------------
//
// Todo esto vivía en una sola página de 4500 píxeles y había que bajar a
// buscarlo. Son cuatro herramientas distintas sobre el mismo equipo, así que
// van en pestañas y se pinta solo la que se mira.

const PESTANAS = [
  { id: "editor", etiqueta: "Editor", seccion: "#editor" },
  { id: "dano", etiqueta: "Daño", seccion: "#panel-dano" },
  { id: "guia", etiqueta: "Guía", seccion: "#guia" },
  { id: "preview", etiqueta: "Team preview", seccion: "#preview" },
  { id: "velocidades", etiqueta: "Velocidades", seccion: "#velocidades" },
  { id: "informes", etiqueta: "Informes", seccion: "#resultado" },
];

function pintaPestanas() {
  const barra = $("#pestanas");
  barra.replaceChildren();
  for (const p of PESTANAS) {
    const boton = el("button", "pestana" + (estado.pestana === p.id ? " activa" : ""), p.etiqueta);
    boton.type = "button";
    boton.addEventListener("click", () => muestraPestana(p.id));
    barra.append(boton);
  }
  for (const p of PESTANAS) {
    const seccion = document.querySelector(p.seccion);
    if (seccion) seccion.hidden = estado.pestana !== p.id;
  }
  // El editor se esconde solo cuando no hay hueco elegido, y entonces su
  // pestaña se quedaría en blanco sin explicar por qué.
  const sinHueco = estado.seleccion === null || !estado.equipo.length;
  if (sinHueco && (estado.pestana === "editor" || estado.pestana === "dano")) {
    const seccion = $(estado.pestana === "editor" ? "#editor" : "#panel-dano");
    seccion.hidden = false;
    seccion.replaceChildren(
      el("p", "vacio", "Elige un Pokémon de tu equipo arriba para verlo aquí."),
    );
  }
}

function muestraPestana(id) {
  estado.pestana = id;
  pintaPestanas();
  if (id === "editor") pintaEditor();
  if (id === "dano") pintaPanelDano();
  if (id === "guia") pintaGuia();
  if (id === "preview") pintaPreview();
  if (id === "velocidades") pintaVelocidades();
  // Los informes ya están pintados: los deja `analizar`, que corre siempre.
}

// --- Guía de aperturas ---------------------------------------------------
//
// Los cuatro que llevas no se eligen de uno en uno: sales de dos en dos, y
// una pareja puede cubrir lo que ninguno de los dos cubre solo. Esto lee la
// misma rejilla por parejas. Sigue sin ser un 2 contra 2 de verdad: son dos
// cruces de uno contra uno puestos al lado, sin Protección ni redirección ni
// ataques que pegan a los dos.

function guiaAperturas(datos) {
  const bloque = el("div", "aperturas");
  if (!datos.leads || !datos.leads.length) return bloque;

  bloque.append(el("h3", null, "Por dónde salir"));

  const quien = new Map();
  for (const m of datos.mine) quien.set(m.species, m);
  for (const s of datos.theirs) quien.set(s.id, { name: s.name, sprite: s.sprite });
  const nombres = (ids) => ids.map((x) => (quien.get(x) || {}).name || x).join(", ");

  for (const [i, a] of datos.leads.entries()) {
    const ficha = el("div", "apertura" + (i === 0 ? " mejor" : ""));

    const cabeza = el("div", "apertura-pareja");
    for (const id of a.pair) {
      const uno = quien.get(id) || { name: id };
      const img = el("img", "mini");
      img.src = uno.sprite || "";
      img.alt = "";
      img.addEventListener("error", () => img.remove());
      cabeza.append(img, el("span", "apertura-nombre", uno.name));
    }
    if (i === 0) cabeza.append(el("span", "etiqueta-mio", "la mejor parada"));
    ficha.append(cabeza);

    const motivos = el("ul", "apertura-motivos");
    if (a.covered.length) {
      motivos.append(el("li", "bien", `Cubrís a ${nombres(a.covered)}`));
    } else {
      motivos.append(el("li", "mal", "No gana ningún cruce"));
    }
    if (a.threats.length) {
      const peligro = a.threats.filter((x) => a.danger.includes(x));
      const resto = a.threats.filter((x) => !a.danger.includes(x));
      if (peligro.length) {
        motivos.append(el("li", "mal",
          `Os gana a los dos y sale antes: ${nombres(peligro)}`));
      }
      if (resto.length) {
        motivos.append(el("li", "aviso", `Os gana a los dos: ${nombres(resto)}`));
      }
    }
    if (a.outsped.length) {
      motivos.append(el("li", "suave", `Más rápidos que los dos: ${nombres(a.outsped)}`));
    }
    ficha.append(motivos);
    bloque.append(ficha);
  }

  bloque.append(el("p", "suave",
    "Cubrir es que uno de los dos gane el cruce; la amenaza es la que os gana "
    + "a los dos, y pesa el doble porque decide el turno uno. Son dos cruces de "
    + "uno contra uno, no un 2 contra 2: no hay Protección, ni redirección, ni "
    + "ataques que pegan a los dos."));
  return bloque;
}

// --- Guía de uso del equipo (RF-24) --------------------------------------
//
// Los informes miran el equipo como un bloque; esto lo mira **de dos en
// dos**, que es como se juega en dobles. Dos Pokémon que por separado están
// bien pueden compartir debilidad y caerse juntos al primer ataque, y eso no
// se ve en ninguna otra pestaña.
//
// No es un plan de partida: sabe de tipos, de Velocidad y de los roles que
// declara cada set, y no sabe de secuencias.

let fichaGuia = 0;

async function pintaGuia() {
  const seccion = $("#guia");
  if (!estado.equipo.length) {
    seccion.replaceChildren(
      el("p", "vacio", "Monta tu equipo y te digo cómo se usa."),
    );
    return;
  }
  if (!seccion.childElementCount) seccion.append(el("p", "vacio", "calculando…"));

  const mio = ++fichaGuia;
  const datos = await pideGuia();
  if (mio !== fichaGuia) return;
  seccion.replaceChildren();
  if (!datos) {
    seccion.append(el("p", "vacio", "no he podido calcular la guía"));
    return;
  }

  seccion.append(el("h2", null, "Cómo se usa este equipo"));
  const nucleo = bloqueNucleo(datos);
  if (nucleo) seccion.append(nucleo);
  seccion.append(bloqueMiembros(datos));
  if (datos.pairs.length) seccion.append(bloqueParejas(datos));
  const falta = bloqueFalta(datos);
  if (falta) seccion.append(falta);
  if (datos.unchecked.length) {
    const avisos = el("ul", "guia-pendientes");
    for (const x of datos.unchecked) avisos.append(el("li", null, x));
    seccion.append(el("h3", null, "Lo que no he podido mirar"), avisos);
  }
  seccion.append(el("p", "suave",
    "Esto sabe de tipos, de Velocidad y de los roles que declara cada set. "
    + "No sabe de secuencias: no entiende que protejas un turno para colocar "
    + "algo, ni que sacrifiques uno para que entre otro. El plan lo pones tú."));
}

/** El nombre en español de un tipo, de la misma lista que usa el informe. */
function nombreTipo(id) {
  const encontrado = (estado.dex.types || []).find((t) => t.id === id);
  return encontrado ? encontrado.name : id;
}

function chips(tipos) {
  const caja = el("span", "guia-chips");
  for (const t of tipos) caja.append(chipTipo(t, nombreTipo(t)));
  return caja;
}

function bloqueNucleo(datos) {
  if (!datos.core) return null;
  const [a, b] = datos.core;
  const p = datos.pairs.find((x) => x.a === a && x.b === b);
  if (!p) return null;
  const caja = el("div", "guia-nucleo");
  caja.append(el("span", "etiqueta-mio", "núcleo"));
  caja.append(el("strong", null, `${p.name_a} + ${p.name_b}`));
  const tapadas = p.a_covers_b.length + p.b_covers_a.length;
  let dicho = `se tapan ${tapadas} debilidad${tapadas === 1 ? "" : "es"}`;
  dicho += p.shared.length
    ? `, pero comparten ${p.shared.map(nombreTipo).join(", ")}`
    : " y no comparten ninguna";
  if (p.together !== null) dicho += `; juntos el ${porcentaje(p.together)}`;
  caja.append(el("span", "suave", dicho));
  return caja;
}

function bloqueMiembros(datos) {
  const caja = el("div", "guia-miembros");
  caja.append(el("h3", null, "Uno por uno"));
  for (const m of datos.members) {
    const ficha = el("div", "guia-ficha");

    const cabeza = el("div", "guia-cabeza");
    const img = el("img", "mini");
    img.src = m.sprite;
    img.alt = "";
    img.addEventListener("error", () => img.remove());
    cabeza.append(img, el("strong", null, m.name), chips(m.types));
    cabeza.append(el("span", "num", `${m.speed} Vel`));
    ficha.append(cabeza);

    if (m.roles_es.length) {
      ficha.append(linea("Hace de", m.roles_es.join(", "), "suave"));
    }
    if (m.switch_into.length) {
      const nombres = m.switch_into.map(
        (t) => nombreTipo(t) + (m.immune_to.includes(t) ? " (inmune)" : ""),
      );
      ficha.append(linea("Le puedes meter a", nombres.join(", "), "bien"));
    }
    if (m.weak_to.length) {
      // El x4 va pegado al tipo: es lo que te mata de un golpe, no una nota.
      const nombres = m.weak_to.map(
        (t) => nombreTipo(t) + (m.quad_to.includes(t) ? " x4" : ""),
      );
      ficha.append(linea("Le entra", nombres.join(", "), "mal"));
    }
    if (m.threatens.length) {
      ficha.append(linea("Pega fuerte a", m.threatens.map(nombreTipo).join(", "), ""));
    } else {
      ficha.append(linea("Pega fuerte a", "nada, con los ataques que lleva", "aviso"));
    }
    caja.append(ficha);
  }
  return caja;
}

function linea(etiqueta, texto, clase) {
  const fila = el("div", "guia-linea");
  fila.append(el("span", "guia-etiqueta", etiqueta));
  fila.append(el("span", clase, texto));
  return fila;
}

function bloqueParejas(datos) {
  const caja = el("div", "guia-parejas");
  caja.append(el("h3", null, "De dos en dos"));
  for (const p of datos.pairs) {
    const ficha = el("div", "guia-pareja" + (p.shared.length ? " comparten" : ""));

    const cabeza = el("div", "guia-cabeza");
    for (const [nombre, sprite] of [[p.name_a, p.sprite_a], [p.name_b, p.sprite_b]]) {
      const img = el("img", "mini");
      img.src = sprite;
      img.alt = "";
      img.addEventListener("error", () => img.remove());
      cabeza.append(img, el("span", "apertura-nombre", nombre));
    }
    if (p.together !== null) {
      cabeza.append(el("span", "suave", `juntos el ${porcentaje(p.together)}`));
    }
    ficha.append(cabeza);

    if (p.b_covers_a.length) {
      ficha.append(linea(
        `${p.name_b} entra a`,
        `${p.b_covers_a.map(nombreTipo).join(", ")} — lo que le duele a ${p.name_a}`,
        "bien",
      ));
    }
    if (p.a_covers_b.length) {
      ficha.append(linea(
        `${p.name_a} entra a`,
        `${p.a_covers_b.map(nombreTipo).join(", ")} — lo que le duele a ${p.name_b}`,
        "bien",
      ));
    }
    if (p.shared.length) {
      // Decir "x4" sin decir a quién no sirve de nada: casi siempre le entra
      // x4 a uno solo, y es a ese al que no puedes dejar delante.
      const uno = datos.members.find((m) => m.member === p.a);
      const otro = datos.members.find((m) => m.member === p.b);
      const nombres = p.shared.map((t) => {
        const cuadruple = [uno, otro]
          .filter((m) => m && m.quad_to.includes(t))
          .map((m) => m.name);
        return nombreTipo(t) + (cuadruple.length ? ` (x4 a ${cuadruple.join(" y ")})` : "");
      });
      ficha.append(linea("Los dos caen a", nombres.join(", "), "mal"));
    }
    if (!p.a_covers_b.length && !p.b_covers_a.length && !p.shared.length) {
      ficha.append(el("div", "suave", "Ni se tapan ni comparten: van a lo suyo."));
    }
    caja.append(ficha);
  }
  return caja;
}

function bloqueFalta(datos) {
  if (!datos.missing_roles.length && !datos.uncovered.length) return null;
  const caja = el("div", "guia-falta");
  caja.append(el("h3", null, "Lo que te falta jugar"));
  if (datos.missing_roles.length) {
    caja.append(linea("Sin cubrir", datos.missing_roles.join(", "), "aviso"));
  }
  if (datos.uncovered.length) {
    caja.append(linea(
      "Nadie pega fuerte a",
      datos.uncovered.map(nombreTipo).join(", "),
      "aviso",
    ));
  }
  return caja;
}

async function pideGuia() {
  try {
    const r = await fetch("/api/team-guide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(conIdioma({
        team: { regulation: estado.dex.regulation, members: equipoParaCalculos() },
      })),
    });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
