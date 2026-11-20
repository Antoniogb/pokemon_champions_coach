"""Comprobar que una respuesta no se ha inventado nada. RF-11 / RNF-02.

> [!warning] Por qué existe esto
> El system prompt dice "no recomiendes nada que no te haya devuelto una
> herramienta". Se lo salta. Medido con `qwen3:8b` sobre un equipo real:
> **tres de tres respuestas sin una sola llamada a herramienta**, y en una de
> ellas recomendó nueve Pokémon de los cuales **siete no son legales en M-C**
> y a los otros dos les puso habilidades que no tienen.
>
> Una regla en el prompt es una sugerencia. Esto es una comprobación.

No bloquea la respuesta: la marca. El usuario ve lo que el modelo ha dicho y,
debajo, qué parte de eso no existe. Prefiero una respuesta con una advertencia
honesta encima que una respuesta censurada a medias.
"""

from __future__ import annotations

import re
from typing import Final

from champions_coach.db import SqliteDex
from champions_coach.ids import to_id
from champions_coach.typechart import TYPE_NAMES_ES

_NEGRITA: Final = re.compile(r"\*\*(.+?)\*\*")

MIN_LARGO: Final = 4

ESTRUCTURA: Final[frozenset[str]] = frozenset(
    to_id(p)
    for p in (
        "falta",
        "faltan",
        "cubierta",
        "cubierto",
        "sugerencia",
        "sugerencias",
        "recomendacion",
        "recomendaciones",
        "conclusion",
        "resumen",
        "problema",
        "problemas",
        "opciones",
        "opcion",
        "nota",
        "notas",
        "importante",
        "equipo",
        "meta",
        "roles",
        "rol",
        "tipos",
        "tipo",
        "ninguno",
        "ninguna",
        "si",
        "no",
        "mejor",
        "peor",
        "ojo",
        "aviso",
        "ventaja",
        "desventaja",
        "arregla",
        "rompe",
        "veredicto",
        "ilegal",
        "legal",
        "datos",
        "fortalezas",
        "debilidades",
        "amenazas",
        "amenaza",
        "cobertura",
        "ofensiva",
        "defensiva",
        "velocidad",
        "control",
        "apoyo",
        "proteccion",
        "redireccion",
        "intimidacion",
        "clima",
        "campo",
        "pivot",
        "fakeout",
        "estabilidad",
        "diversidad",
        "movimientos",
        "movimiento",
        "habilidad",
        "habilidades",
        "objeto",
        "objetos",
        "reparto",
        "repartos",
        "nivel",
    )
)
"""Palabras que el modelo pone en negrita por estructura, no por nombrar nada.

Lista curada: es la misma clase de apaño que el vocabulario de roles, y tiene
la misma pega — habrá que ampliarla según se vean más respuestas.
"""


def _conocidos(dex: SqliteDex) -> frozenset[str]:
    return frozenset().union(
        dex.known_ids("species"),
        dex.known_ids("moves"),
        dex.known_ids("items"),
        dex.known_ids("abilities"),
        {to_id(n) for n in TYPE_NAMES_ES.values()},
        ESTRUCTURA,
    )


def find_invented(answer: str, dex: SqliteDex, context: str = "") -> tuple[str, ...]:
    """Nombres en negrita de la respuesta que no existen en esta regulación.

    Mira solo lo que el modelo pone en **negrita**, que es como nombra a los
    Pokémon, movimientos y habilidades. Es una heurística: se le escapará algo
    escrito en texto plano, y puede señalar de más una palabra rara en negrita.
    Se prefiere así — un falso positivo cuesta una línea, un falso negativo
    cuesta una recomendación ilegal.

    `context` es lo que se le pasó al modelo: lo que aparezca ahí se da por
    bueno aunque no sea una entidad (nombres de Smogon, cifras, etc.).
    """
    conocidos = _conocidos(dex)
    contexto = to_id(context)
    sospechosos: dict[str, None] = {}
    for bruto in _NEGRITA.findall(answer):
        texto = bruto.strip(" .:,;()")
        if len(texto) < MIN_LARGO or not texto[:1].isupper():
            continue
        identificador = to_id(texto)
        if not identificador or identificador in conocidos:
            continue
        if identificador in contexto:
            continue
        sospechosos.setdefault(texto, None)
    return tuple(sospechosos)


VENTANA: Final = 90
"""Caracteres tras un Pokémon en los que se busca lo que se le atribuye."""


def find_impossible(answer: str, dex: SqliteDex) -> tuple[str, ...]:
    """Pares Pokémon + habilidad/movimiento que no pueden darse.

    `find_invented` no los pilla, y con razón: **Scizor** existe e
    **Intimidate** existe. Lo que no existe es Scizor *con* Intimidate. Fue
    justo la mitad del fallo que se vio con el modelo: de nueve
    recomendaciones, siete eran especies ilegales y dos eran combinaciones
    imposibles.

    Se busca lo que el modelo atribuye a un Pokémon en los `VENTANA`
    caracteres siguientes a nombrarlo. Es una heurística sobre el formato que
    usa de verdad: `**Scizor** (con **Intimidate**)`.
    """
    especies = dex.known_ids("species")
    habilidades = dex.known_ids("abilities")
    movimientos = dex.known_ids("moves")
    problemas: dict[str, None] = {}

    for coincidencia in _NEGRITA.finditer(answer):
        species_id = to_id(coincidencia.group(1))
        if species_id not in especies:
            continue
        especie = dex.get_species(species_id)
        if especie is None:  # pragma: no cover
            continue
        cola = answer[coincidencia.end() : coincidencia.end() + VENTANA]
        for atribuido in _NEGRITA.findall(cola):
            identificador = to_id(atribuido)
            if identificador in especies or _parece_otra_especie(
                atribuido, identificador, habilidades, movimientos, dex
            ):
                break  # ya estamos hablando de otro Pokémon
            if identificador in habilidades and identificador not in especie.abilities:
                problemas.setdefault(
                    f"{coincidencia.group(1)} no tiene la habilidad {atribuido}", None
                )
            elif identificador in movimientos and dex.learns(species_id, identificador) is False:
                problemas.setdefault(f"{coincidencia.group(1)} no aprende {atribuido}", None)
    return tuple(problemas)


def _parece_otra_especie(
    texto: str,
    identificador: str,
    habilidades: frozenset[str],
    movimientos: frozenset[str],
    dex: SqliteDex,
) -> bool:
    """¿Este nombre es, probablemente, otro Pokémon aunque no esté en la BD?

    Hace falta porque la ventana tiene que cortarse también en los Pokémon
    **inventados**. Sin esto, "**Gastrodon** (con **Damp**)" dejaba el Damp
    colgando del Pokémon anterior y salía "Scizor no tiene la habilidad Damp":
    cierto, pero no es lo que dijo el modelo. Un aviso que atribuye mal es
    casi tan malo como no avisar.
    """
    if identificador in habilidades or identificador in movimientos:
        return False
    if identificador in dex.known_ids("items") or identificador in ESTRUCTURA:
        return False
    return bool(texto[:1].isupper() and len(texto) >= MIN_LARGO)


def warning_text(invented: tuple[str, ...], impossible: tuple[str, ...] = ()) -> str:
    """El aviso que se le enseña al usuario, si hay algo que avisar."""
    if not invented and not impossible:
        return ""
    lineas = ["", "---", "[!] OJO: el modelo ha dicho cosas que no cuadran con los datos."]
    if invented:
        lineas.append(f"    No existe en esta regulación: {', '.join(invented)}.")
    lineas.extend(f"    {problema}." for problema in impossible)
    lineas.append("    No te fíes de esa parte de la respuesta.")
    return "\n" + "\n".join(lineas)
