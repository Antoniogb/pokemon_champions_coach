// Pinta el análisis que devuelve la API. Aquí no se calcula nada: si un dato
// no viene del informe, no aparece en la página.
//
// En particular, "no comprobado" se pinta SIEMPRE que lo haya: es la mitad
// honesta del informe, igual que en la CLI.
"use strict";

function nodo(tag, clase, texto) {
  const e = document.createElement(tag);
  if (clase) e.className = clase;
  if (texto !== undefined) e.textContent = texto;
  return e;
}

/**
 * El nombre de una especie, o su id si no se conoce.
 *
 * El informe viaja con ids (`incineroar`) porque es lo que el núcleo usa
 * para identificar, pero en pantalla queda como un volcado de base de datos.
 * El nombre sale del mismo dex que ya tiene la página, que ya viene en el
 * idioma elegido: por eso los informes se traducen sin que el servidor
 * tenga que traducir sus propios informes. Si faltara, se enseña el
 * respaldo (el nombre inglés que manda el informe) y si no, el id.
 */
function nombreDe(id, respaldo) {
  const especie = typeof estado !== "undefined" && estado.porId.get(id);
  return especie ? especie.name : (respaldo || id);
}

function bloque(titulo) {
  const seccion = nodo("div", "bloque");
  seccion.append(nodo("h2", null, titulo));
  return seccion;
}

function listaDe(items, vacio) {
  if (!items.length) return nodo("p", "vacio", vacio);
  const ul = nodo("ul");
  for (const texto of items) ul.append(nodo("li", null, texto));
  return ul;
}

function pendientes(mensajes) {
  if (!mensajes || !mensajes.length) return null;
  const caja = nodo("div", "pendiente");
  caja.append(nodo("strong", null, "No comprobado:"));
  caja.append(listaDe(mensajes, ""));
  return caja;
}

function pintaLegalidad(informe) {
  const seccion = bloque("Legalidad");
  if (informe.violations.length) {
    const ul = nodo("ul");
    for (const v of informe.violations) {
      const li = nodo("li");
      li.append(nodo("span", "etiqueta malo", "infracción"));
      li.append(document.createTextNode(" " + v.message));
      ul.append(li);
    }
    seccion.append(ul);
  } else {
    seccion.append(nodo("p", null, "Sin infracciones conocidas."));
  }
  for (const nota of informe.notes) seccion.append(nodo("p", "vacio", nota));
  const pend = pendientes(informe.unchecked);
  if (pend) seccion.append(pend);
  return seccion;
}

function pintaTipos(informe) {
  const seccion = bloque("Tipos");
  const compartidas = informe.weaknesses.filter((w) => w.members.length >= 2);
  if (compartidas.length) {
    seccion.append(nodo("p", "detalle", "Debilidades compartidas:"));
    const rejilla = nodo("div", "rejilla");
    for (const w of compartidas.slice(0, 8)) {
      const tarjeta = nodo("div", "tarjeta");
      const titulo = nodo("div", "titulo");
      titulo.append(document.createTextNode(w.type_es + " "));
      const cuadruples = w.members.filter((m) => m.multiplier >= 4);
      titulo.append(nodo("span", cuadruples.length ? "etiqueta x4" : "etiqueta alta",
        cuadruples.length ? `x4 · ${w.members.length}` : `${w.members.length} miembros`));
      tarjeta.append(titulo);
      tarjeta.append(nodo("div", "nota", w.members.map((m) => nombreDe(m.species)).join(", ")));
      rejilla.append(tarjeta);
    }
    seccion.append(rejilla);
  } else {
    seccion.append(nodo("p", "vacio", "Ninguna debilidad la comparten dos o más miembros."));
  }
  const sinCubrir = informe.coverage.filter((c) => !c.members.length).map((c) => c.type_es);
  seccion.append(nodo("p", "detalle", sinCubrir.length
    ? `Sin cobertura ofensiva (${sinCubrir.length}): ${sinCubrir.join(", ")}`
    : "Cubres ofensivamente los 18 tipos."));
  const pend = pendientes(informe.unchecked);
  if (pend) seccion.append(pend);
  return seccion;
}

function pintaRoles(informe) {
  const seccion = bloque("Roles");
  const cubiertos = informe.coverage.filter((c) => c.members.length);
  const faltan = informe.coverage.filter((c) => !c.members.length);
  if (cubiertos.length) {
    const ul = nodo("ul");
    for (const c of cubiertos) {
      const li = nodo("li");
      li.append(nodo("span", "etiqueta bueno", "ok"));
      li.append(document.createTextNode(
        ` ${c.name_es}: ${c.members.map((m) => nombreDe(m.species)).join(", ")}`));
      ul.append(li);
    }
    seccion.append(ul);
  }
  if (faltan.length) {
    seccion.append(nodo("p", "detalle", "Te falta:"));
    seccion.append(listaDe(faltan.map((c) => `${c.name_es} — ${c.description}`), ""));
  } else {
    seccion.append(nodo("p", null, "Cubres todos los roles del vocabulario."));
  }
  const pend = pendientes(informe.unchecked);
  if (pend) seccion.append(pend);
  return seccion;
}

function pintaMeta(informe, team) {
  const seccion = bloque("Meta");
  if (informe.source) seccion.append(nodo("p", "detalle", informe.source));
  const ul = nodo("ul");
  for (const encaje of informe.members) {
    const nombre = nombreDe(team.members[encaje.member].species);
    const li = nodo("li");
    if (encaje.usage === null) {
      li.append(document.createTextNode(`${nombre}: no aparece en las estadísticas`));
    } else {
      li.append(document.createTextNode(
        `${nombre} — puesto ${encaje.rank}, ${(encaje.usage * 100).toFixed(1)} % de uso`));
      const sinVer = encaje.fits.filter((f) => f.rate === null && !f.below_threshold);
      if (sinVer.length) {
        li.append(nodo("div", "nota", "No se ve nunca: " + sinVer.map((f) => f.value).join(", ")));
      }
    }
    ul.append(li);
  }
  seccion.append(ul);

  const sinRespuesta = informe.threats.filter((t) => !(t.can_hit && t.can_wall));
  if (sinRespuesta.length) {
    seccion.append(nodo("p", "detalle", "Amenazas sin respuesta clara:"));
    const rejilla = nodo("div", "rejilla");
    for (const t of sinRespuesta.slice(0, 8)) {
      const tarjeta = nodo("div", "tarjeta");
      tarjeta.append(nodo("div", "titulo",
        `${t.rank}. ${nombreDe(t.species, t.name)} (${(t.usage * 100).toFixed(1)} %)`));
      tarjeta.append(nodo("div", "nota", t.reason));
      rejilla.append(tarjeta);
    }
    seccion.append(rejilla);
  }
  const pend = pendientes(informe.unchecked);
  if (pend) seccion.append(pend);
  return seccion;
}

function pintaCandidatos(listas, nombres) {
  if (!listas.length) return null;
  const seccion = bloque("Candidatos para los huecos");
  seccion.append(nodo("p", "detalle",
    "Legales en esta regulación, con el dato que los justifica."));
  for (const lista of listas) {
    seccion.append(nodo("p", "detalle", lista.role_es));
    const rejilla = nodo("div", "rejilla");
    for (const c of lista.candidates) {
      const tarjeta = nodo("div", "tarjeta");
      const titulo = nodo("div", "titulo");
      titulo.append(document.createTextNode(nombreDe(c.species_id, c.name) + " "));
      titulo.append(nodo("span",
        c.popularity === "raro" ? "etiqueta neutra" : "etiqueta bueno",
        nombres[c.popularity] || c.popularity));
      tarjeta.append(titulo);
      tarjeta.append(nodo("div", "nota", c.why));
      rejilla.append(tarjeta);
    }
    seccion.append(rejilla);
  }
  return seccion;
}

function pintaAvisos(avisos) {
  if (!avisos || !avisos.length) return null;
  const caja = nodo("div", "bloque");
  const pend = nodo("div", "pendiente");
  pend.append(nodo("strong", null, "Al leer el paste:"));
  pend.append(listaDe(avisos, ""));
  caja.append(pend);
  return caja;
}

// eslint-disable-next-line no-unused-vars
function pinta(datos) {
  const destino = document.querySelector("#resultado");
  destino.replaceChildren();
  const avisos = pintaAvisos(datos.warnings);
  if (avisos) destino.append(avisos);
  destino.append(pintaLegalidad(datos.legality));
  destino.append(pintaTipos(datos.types));
  destino.append(pintaRoles(datos.roles));
  destino.append(pintaMeta(datos.meta, datos.team));
  const candidatos = pintaCandidatos(datos.candidates, datos.popularity_names);
  if (candidatos) destino.append(candidatos);
}

// --- Chapas de tipo -------------------------------------------------------
//
// El color va por clase (`.tipo-fire`), no escrito aquí: la paleta vive en
// la hoja de estilos. El nombre en español lo manda el servidor desde
// `TYPE_NAMES_ES`, que es la misma lista que usa el informe de tipos.
function chipTipo(id, nombre) {
  const chip = nodo("span", `tipo tipo-${id}`, nombre || id);
  chip.dataset.tipo = id;
  return chip;
}
