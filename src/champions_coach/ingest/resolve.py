"""Resolver una regulación a partir de la cadena de deltas. RF-09.

Lo importante de este módulo, y lo que más fácil es equivocarse:

> El delta más antiguo (`previousRegulationId: null`) **deriva del master
> entero**. Sus entradas de `roster` son casi todas `null`, es decir **bajas**:
> parten de las 1380 especies de Showdown y quitan las que no entran. Leerlas
> como altas da 73 especies en vez de 345.

Semántica, según `schemas/delta.schema.json`:

* `roster[id] = null` → la especie deja de ser legal.
* `roster[id] = {}` → legal, sin cambios respecto al master.
* `roster[id] = {...}` → legal, con esos campos sustituidos (`baseStats` se
  mezcla campo a campo).
* `learnsets[id].moves[move] = true|false` → añade o quita ese movimiento.
* `learnsets[id] = null` → se queda sin learnset.

Todo son funciones puras sobre diccionarios: se pueden probar sin red.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from champions_coach.ingest.sources import Source, SourceError, delta_path

MAX_CHAIN = 20
"""Tope de deltas encadenados, por si algún día hay un ciclo."""


class ResolveError(ValueError):
    """La cadena de regulaciones no se puede resolver."""


@dataclass(frozen=True, slots=True)
class ResolvedRegulation:
    """Una regulación ya resuelta: qué es legal y qué aprende cada uno."""

    regulation_id: str
    name: str
    chain: tuple[str, ...]
    species: dict[str, Any] = field(default_factory=dict)
    learnsets: dict[str, frozenset[str]] = field(default_factory=dict)
    moves: dict[str, Any] = field(default_factory=dict)
    abilities: dict[str, Any] = field(default_factory=dict)
    items: dict[str, Any] = field(default_factory=dict)
    all_species: dict[str, Any] = field(default_factory=dict)
    """TODAS las especies del master, legales o no.

    Mismo motivo que `all_items`: lo que cambia de una regulación a otra es
    **qué subconjunto es legal**, no los datos de cada uno. El master trae las
    1380 —las Megas que Champions se inventa incluidas—, así que una
    regulación que legalice a Heatran no necesita datos nuevos, solo decir que
    entra. Lo usa `ingest/showdown.py`.
    """

    all_moves: dict[str, Any] = field(default_factory=dict)
    """TODOS los movimientos del master. Por lo mismo: si entra una especie
    nueva, entran con ella los movimientos que aprenda."""

    all_abilities: dict[str, Any] = field(default_factory=dict)
    """TODAS las habilidades del master. Por lo mismo, y aquí hacía falta: el
    delta de M-A da de baja 129 habilidades, y el roster que manda no es el
    suyo sino el del mod de Showdown, que sigue usándolas. Así Regigigas no
    se queda sin Inicio Lento ni Zangoose sin Ímpetu Tóxico."""

    roster_source: str = ""
    """De dónde salió el roster, si no fue de la cadena de deltas.

    Vacío = de la cadena, lo normal. Se guarda en la tabla `meta` de la BD
    para que la app pueda decirlo: un roster que no viene de la regulación
    configurada no se puede enseñar como si viniera.
    """

    banned_items: frozenset[str] = frozenset()
    """Los objetos que la regulación prohíbe, si se sabe cuáles.

    Vacío puede querer decir dos cosas, y por eso hace falta
    `item_rules_source` al lado: "no prohíbe ninguno" (M-D) y "no se ha
    mirado". La diferencia es justo lo que el informe de legalidad tiene que
    contar, así que no puede quedarse en un conjunto vacío a secas.
    """

    item_rules_source: str = ""
    """De dónde salió `banned_items`. Vacío = de ningún sitio, no se sabe."""

    all_items: dict[str, Any] = field(default_factory=dict)
    """TODOS los objetos del master, legales o no.

    Hace falta solo para los nombres. La lista de objetos de la
    regulacion esta incompleta —faltan 27 que la gente usa, Vidasfera
    entre ellos— y sin esto el paste exportado sale con
    `@ lifeorb` en vez de `@ Life Orb`, que es justo lo que VGC Multi
    Calc no importa.
    """


def load_chain(source: Source, regulation_id: str) -> list[dict[str, Any]]:
    """Carga los deltas desde el más antiguo hasta `regulation_id`."""
    deltas: list[dict[str, Any]] = []
    visitados: set[str] = set()
    actual: str | None = regulation_id.lower()
    while actual is not None:
        if actual in visitados:
            raise ResolveError(f"ciclo en la cadena de regulaciones, en {actual!r}")
        if len(deltas) >= MAX_CHAIN:
            raise ResolveError(f"cadena de más de {MAX_CHAIN} regulaciones: algo va mal")
        visitados.add(actual)
        delta = source.fetch(delta_path(actual))
        if not isinstance(delta, dict) or "overrides" not in delta:
            raise ResolveError(f"el delta de {actual!r} no tiene la forma esperada")
        deltas.append(delta)
        siguiente = delta.get("previousRegulationId")
        if siguiente is not None and not isinstance(siguiente, str):
            raise ResolveError(f"previousRegulationId raro en {actual!r}: {siguiente!r}")
        actual = siguiente
    deltas.reverse()
    return deltas


def _apply_roster(
    roster: dict[str, Any], master: dict[str, Any], overrides: dict[str, Any]
) -> None:
    for species_id, parche in overrides.items():
        if parche is None:
            roster.pop(species_id, None)
            continue
        base = dict(master.get(species_id, {}))
        base.update({k: v for k, v in parche.items() if k != "baseStats"})
        if "baseStats" in parche:
            stats = dict(base.get("baseStats", {}))
            stats.update(parche["baseStats"])
            base["baseStats"] = stats
        roster[species_id] = base


def _apply_learnsets(learnsets: dict[str, set[str]], overrides: dict[str, Any]) -> None:
    for species_id, parche in overrides.items():
        if parche is None:
            learnsets.pop(species_id, None)
            continue
        actual = learnsets.setdefault(species_id, set())
        for move_id, anadir in (parche.get("moves") or {}).items():
            if anadir:
                actual.add(move_id)
            else:
                actual.discard(move_id)


def _apply_plain(
    destino: dict[str, Any], master: dict[str, Any], overrides: dict[str, Any]
) -> None:
    """Para movimientos, habilidades y objetos: sustitución campo a campo.

    El parche se aplica **sobre la entrada del master**, no sobre lo que haya
    acumulado. Importa en un caso concreto y real: un delta antiguo da de baja
    `pyroball` y uno posterior lo vuelve a tocar para cambiarle la potencia.
    Si el parche se aplicara sobre lo acumulado, la entrada resucitaría vacía
    —sin tipo, sin nombre, sin categoría— y acabarías con 21 movimientos
    fantasma que el roster legal sí usa. Lo cazaron los sanity checks.
    """
    for identificador, parche in overrides.items():
        if parche is None:
            destino.pop(identificador, None)
            continue
        base = dict(master.get(identificador, {}))
        base.update(parche)
        destino[identificador] = base


def resolve_regulation(source: Source, regulation_id: str) -> ResolvedRegulation:
    """Resuelve una regulación entera: master + cadena de deltas.

    Lanza `SourceError` si falta algún fichero y `ResolveError` si la cadena
    no tiene sentido. En ambos casos, antes de tocar ninguna BD.
    """
    deltas = load_chain(source, regulation_id)
    if not deltas:
        raise ResolveError(f"no hay deltas para {regulation_id!r}")

    master_roster = source.fetch("data/master/roster.json")
    master_moves = source.fetch("data/master/moves.json")
    master_abilities = source.fetch("data/master/abilities.json")
    master_items = source.fetch("data/master/items.json")
    for nombre, contenido in (
        ("roster", master_roster),
        ("moves", master_moves),
        ("abilities", master_abilities),
        ("items", master_items),
    ):
        if not isinstance(contenido, dict) or not contenido:
            raise SourceError(f"data/master/{nombre}.json está vacío o no es un objeto")

    roster: dict[str, Any] = dict(master_roster)
    learnsets: dict[str, set[str]] = {}
    moves: dict[str, Any] = dict(master_moves)
    abilities: dict[str, Any] = dict(master_abilities)
    items: dict[str, Any] = dict(master_items)

    for delta in deltas:
        overrides = delta["overrides"]
        _apply_roster(roster, master_roster, overrides.get("roster", {}))
        _apply_learnsets(learnsets, overrides.get("learnsets", {}))
        _apply_plain(moves, master_moves, overrides.get("moves", {}))
        _apply_plain(abilities, master_abilities, overrides.get("abilities", {}))
        _apply_plain(items, master_items, overrides.get("items", {}))

    ultimo = deltas[-1]
    return ResolvedRegulation(
        regulation_id=str(ultimo["id"]),
        name=str(ultimo.get("regulationName") or ultimo["id"]),
        chain=tuple(str(d["id"]) for d in deltas),
        species=roster,
        learnsets={k: frozenset(v) for k, v in learnsets.items() if k in roster},
        moves=moves,
        abilities=abilities,
        items=items,
        all_species=dict(master_roster),
        all_moves=dict(master_moves),
        all_abilities=dict(master_abilities),
        all_items=dict(master_items),
    )
