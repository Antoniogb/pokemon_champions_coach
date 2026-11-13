"""Las herramientas del consejero. RF-12 y RF-13.

Aquí está el antídoto contra lo que se vio en RF-11: el analista, sin
herramientas, proponía `speedswap` y `taunt` como control de velocidad y
redirección. Generaba de memoria, y de memoria no sabe de Champions.

Estas funciones **solo devuelven cosas comprobadas**: la especie es legal, el
movimiento lo aprende de verdad, la habilidad la tiene, y cada opción viene
con el dato que la justifica. Si el LLM solo puede recomendar lo que salga de
aquí, deja de poder inventar.

Todo es código puro sobre la BD. El LLM elige entre lo que se le ofrece; no
amplía la lista.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict

from champions_coach.db import SqliteDex
from champions_coach.meta import MetaStats, Tier, classify
from champions_coach.roles import RoleCatalog, load_roles
from champions_coach.typechart import TYPE_NAMES_ES, effectiveness, resolve_type

MOVE_COMMON_MIN: Final = 0.20
"""Tasa a partir de la cual se considera que una especie "juega con" un movimiento."""

UNIVERSAL_MIN: Final = 0.40
"""Un movimiento que aprende más del 40 % del roster no distingue a nadie.

Protección la aprende casi todo el mundo, y Día Soleado también. Sin este
filtro, "¿quién me cubre el rol de clima?" devuelve las 58 especies que nadie
juega, que es como no contestar.
"""

POPULAR_MIN: Final = 0.05
NICHE_MIN: Final = 0.01
SUPER_EFFECTIVE: Final = 2.0


class Popularity(StrEnum):
    """Cómo de visto está un Pokémon en el meta.

    Es **distinto** de `meta.Tier`: aquel mide una opción dentro de un
    Pokémon ("¿este objeto es el que le pone todo el mundo?"), este mide al
    Pokémon dentro del formato. Confundirlos era fácil, así que son dos
    enumeraciones con nombres distintos.
    """

    COMUN = "comun"
    MINORITARIO = "minoritario"
    RARO = "raro"


POPULARITY_NAMES_ES: Final[dict[Popularity, str]] = {
    Popularity.COMUN: "habitual",
    Popularity.MINORITARIO: "minoritario",
    Popularity.RARO: "poco visto",
}


def popularity(usage: float | None) -> Popularity:
    """Clasifica por uso en el formato.

    >>> popularity(0.35).value, popularity(0.02).value, popularity(None).value
    ('comun', 'minoritario', 'raro')
    """
    if usage is None or usage < NICHE_MIN:
        return Popularity.RARO
    if usage >= POPULAR_MIN:
        return Popularity.COMUN
    return Popularity.MINORITARIO


class Candidate(BaseModel):
    """Un Pokémon que cubre una necesidad, con lo que lo justifica."""

    model_config = ConfigDict(frozen=True)

    species_id: str
    name: str
    types: tuple[str, ...]
    popularity: Popularity
    usage: float | None = None
    rank: int | None = None
    via: tuple[str, ...] = ()
    """Qué lo hace cubrir el rol: movimientos, habilidad."""

    why: str = ""
    """La frase con el dato, lista para el informe."""


class CandidateList(BaseModel):
    """Lo que devuelve `find_candidates`."""

    model_config = ConfigDict(frozen=True)

    role: str
    role_es: str
    candidates: tuple[Candidate, ...] = ()
    unchecked: tuple[str, ...] = ()

    @property
    def has_fringe(self) -> bool:
        """La regla del diseño: al menos una opción no típica."""
        return any(c.popularity is Popularity.RARO for c in self.candidates)


class SetOption(BaseModel):
    """Una opción de set observada y **verificada**."""

    model_config = ConfigDict(frozen=True)

    kind: str
    value: str
    rate: float
    tier: Tier


class SetOptions(BaseModel):
    """Lo que devuelve `get_set_options`."""

    model_config = ConfigDict(frozen=True)

    species_id: str
    name: str
    usage: float | None = None
    options: tuple[SetOption, ...] = ()
    rejected: tuple[str, ...] = ()
    """Lo observado que **no** se devuelve porque la especie no puede tenerlo.

    Solo movimientos y habilidades: ahí los datos del roster son fiables, y
    un rechazo significa de verdad "esta especie no lo aprende".
    """

    caveats: tuple[str, ...] = ()
    """Lo que se devuelve **con reservas**.

    Los objetos no se rechazan aunque no estén en la lista de la regulación,
    porque esa lista está incompleta: 27 objetos que los jugadores usan de
    verdad no aparecen en ella, y son el 21 % de todas las elecciones de
    objeto del formato — Vidasfera entre ellos. Filtrar por una lista que se
    sabe incompleta no deja fuera lo ilegal, deja fuera lo que falta en la
    lista, y encima en silencio.
    """

    source: str = ""

    def of_kind(self, kind: str) -> tuple[SetOption, ...]:
        return tuple(o for o in self.options if o.kind == kind)


MIN_SAMPLE: Final = 200
"""Equipos vistos juntos por debajo de los cuales no se da un número.

El requisito lo pide, y con razón: una afinidad de x6 sacada de nueve equipos
no es una sinergia, es ruido con decimales.
"""

ANTI_SYNERGY_MAX: Final = 0.8
SYNERGY_MIN: Final = 1.5


class Teammate(BaseModel):
    """Un compañero, con su afinidad y de cuántos equipos sale."""

    model_config = ConfigDict(frozen=True)

    species_id: str
    name: str
    together: float
    """Fracción de los equipos del núcleo en los que aparece."""

    usage: float
    """Su uso en el formato entero."""

    affinity: float | None = None
    """Cuántas veces más (o menos) de lo esperable. `None` si no hay muestra."""

    sample: int = 0
    note: str = ""

    @property
    def is_synergy(self) -> bool:
        return self.affinity is not None and self.affinity >= SYNERGY_MIN

    @property
    def is_anti_synergy(self) -> bool:
        return self.affinity is not None and self.affinity <= ANTI_SYNERGY_MAX


class AffinityList(BaseModel):
    """Lo que devuelve `get_teammate_affinity`."""

    model_config = ConfigDict(frozen=True)

    core: tuple[str, ...]
    teammates: tuple[Teammate, ...] = ()
    unchecked: tuple[str, ...] = ()
    source: str = ""

    def synergies(self) -> tuple[Teammate, ...]:
        return tuple(t for t in self.teammates if t.is_synergy)

    def anti_synergies(self) -> tuple[Teammate, ...]:
        return tuple(t for t in self.teammates if t.is_anti_synergy)


def get_teammate_affinity(
    dex: SqliteDex,
    stats: MetaStats,
    core: tuple[str, ...],
    *,
    limit: int = 8,
    min_sample: int = MIN_SAMPLE,
) -> AffinityList:
    """Compañeros que aparecen con el núcleo **más de lo esperable**. RF-14.

    No es popularidad. Incineroar aparece con casi todo porque lo juega
    casi todo el mundo; eso no lo convierte en compañero de nadie. La
    afinidad divide por su uso global, así que lo que queda es lo que de
    verdad va contigo:

    * Pelipper → Archaludon x4,0 y Swampert-Mega x5,5: el núcleo de lluvia.
    * Farigiraf → Camerupt-Mega x4,5: Trick Room con algo lento que pega.
    * Rillaboom → Sneasler **x0,8**: los dos en el top 3, pero juntos menos de
      lo esperable. Compiten por el hueco. Eso la popularidad no lo enseña.

    Con un núcleo de varios se combinan las afinidades por la media
    geométrica, y la muestra es la del miembro con menos datos. **Es una
    aproximación**: las estadísticas solo traen co-apariciones por parejas, no
    por tríos, así que esto no distingue "va con los dos" de "va con cada uno
    por su lado".
    """
    if not core:
        raise ValueError("hace falta al menos un Pokémon en el núcleo")
    pendientes: list[str] = []
    if not stats.available:
        return AffinityList(core=core, unchecked=("no hay estadísticas de uso en la BD",))

    resueltos: list[str] = []
    for nombre in core:
        species_id = dex.resolve_species(nombre)
        if species_id is None or stats.entry(species_id) is None:
            pendientes.append(f"{nombre} no aparece en las estadísticas: queda fuera del núcleo")
            continue
        resueltos.append(species_id)
    if not resueltos:
        return AffinityList(core=core, unchecked=tuple(pendientes), source=stats.describe())

    if len(resueltos) > 1:
        pendientes.append(
            "con más de un Pokémon en el núcleo la afinidad es aproximada: las "
            "estadísticas solo traen co-apariciones por parejas"
        )

    uso = {e.species_id: e for e in stats.all_entries()}
    acumulado: dict[str, list[tuple[float, int]]] = {}
    for species_id in resueltos:
        entrada = uso[species_id]
        for teammate_id, juntos in stats.teammates(species_id, limit=200):
            if teammate_id in resueltos:
                continue
            otro = uso.get(teammate_id)
            if otro is None or otro.usage <= 0:
                continue
            acumulado.setdefault(teammate_id, []).append(
                (juntos / otro.usage, int(juntos * entrada.raw_count))
            )

    companeros: list[Teammate] = []
    for teammate_id, medidas in acumulado.items():
        if len(medidas) < len(resueltos):
            continue  # no aparece con todos los del núcleo
        muestra = min(n for _, n in medidas)
        otro = uso[teammate_id]
        producto = 1.0
        for lift, _ in medidas:
            producto *= lift
        afinidad = producto ** (1 / len(medidas))
        juntos = sum(m[0] for m in medidas) / len(medidas) * otro.usage
        if muestra < min_sample:
            companeros.append(
                Teammate(
                    species_id=teammate_id,
                    name=otro.name,
                    together=juntos,
                    usage=otro.usage,
                    affinity=None,
                    sample=muestra,
                    note=(
                        f"solo {muestra} equipos vistos juntos (mínimo {min_sample}): "
                        "no doy un número con eso"
                    ),
                )
            )
            continue
        companeros.append(
            Teammate(
                species_id=teammate_id,
                name=otro.name,
                together=juntos,
                usage=otro.usage,
                affinity=afinidad,
                sample=muestra,
            )
        )

    companeros.sort(key=lambda t: -(t.affinity or 0.0))
    return AffinityList(
        core=tuple(resueltos),
        teammates=tuple(companeros[:limit]),
        unchecked=tuple(dict.fromkeys(pendientes)),
        source=stats.describe(),
    )


def universal_moves(dex: SqliteDex, threshold: float = UNIVERSAL_MIN) -> frozenset[str]:
    """Movimientos que aprende tanta gente que no distinguen a nadie."""
    total = dex.count("species")
    if total == 0:
        return frozenset()
    minimo = total * threshold
    return frozenset(
        move_id for move_id, cuantas in dex.move_learn_counts().items() if cuantas > minimo
    )


def _species_roles(
    species_id: str, dex: SqliteDex, stats: MetaStats, catalog: RoleCatalog
) -> dict[str, tuple[str, ...]]:
    """Roles que cubre una especie **según cómo se juega de verdad**."""
    movimientos = [o.value for o in stats.options(species_id, "move") if o.rate >= MOVE_COMMON_MIN]
    habilidades = stats.options(species_id, "ability", limit=1)
    habilidad = habilidades[0].value if habilidades else None
    objetos = stats.options(species_id, "item", limit=1)
    objeto = objetos[0].value if objetos else None
    encontrados = {}
    for nombre, rol in catalog.roles.items():
        via = rol.triggers(movimientos, habilidad, objeto)
        if via:
            encontrados[nombre] = via
    return encontrados


def _potential_roles(
    species_id: str, dex: SqliteDex, catalog: RoleCatalog, universales: frozenset[str]
) -> dict[str, tuple[str, ...]]:
    """Roles que una especie **podría** cubrir, por learnset y habilidades.

    Solo cuentan los movimientos distintivos: que aprenda Protección no la
    convierte en la respuesta a "me falta protección".
    """
    especie = dex.get_species(species_id)
    if especie is None:
        return {}
    encontrados: dict[str, tuple[str, ...]] = {}
    for nombre, rol in catalog.roles.items():
        via = [m for m in sorted(rol.moves) if m not in universales and dex.learns(species_id, m)]
        via += [a for a in sorted(rol.abilities) if a in especie.abilities]
        if via:
            encontrados[nombre] = tuple(via)
    return encontrados


def _resolver_tipos(nombres: tuple[str, ...]) -> tuple[str, ...]:
    """Acepta tipos en inglés o en español (RNF-11)."""
    resueltos = []
    for nombre in nombres:
        tipo = resolve_type(nombre)
        if tipo is None:
            validos = ", ".join(sorted(TYPE_NAMES_ES.values()))
            raise ValueError(f"tipo desconocido: {nombre!r}. Los que hay: {validos}")
        resueltos.append(tipo)
    return tuple(resueltos)


def find_candidates(
    dex: SqliteDex,
    stats: MetaStats,
    role: str,
    *,
    types: tuple[str, ...] = (),
    not_weak_to: tuple[str, ...] = (),
    limit: int = 5,
    catalog: RoleCatalog | None = None,
) -> CandidateList:
    """Pokémon legales que cubren una necesidad. RF-12.

    Devuelve los que **se juegan así de verdad**, ordenados por uso, y se
    asegura de incluir al menos uno poco visto: si entre los jugados no hay
    ninguno, busca entre las especies legales que nadie juega una que pueda
    hacerlo por learnset.
    """
    vocabulario = catalog if catalog is not None else load_roles()
    if role not in vocabulario.roles:
        disponibles = ", ".join(sorted(vocabulario.roles))
        raise ValueError(f"rol desconocido: {role!r}. Los que hay: {disponibles}")
    tipos = _resolver_tipos(types)
    sin_debilidad = _resolver_tipos(not_weak_to)

    definicion = vocabulario.roles[role]
    pendientes: list[str] = []
    if not stats.available:
        pendientes.append("no hay estadísticas de uso: no se puede decir qué se juega y qué no")

    def encaja(species_id: str) -> bool:
        especie = dex.get_species(species_id)
        if especie is None:
            return False
        if tipos and not any(t in especie.types for t in tipos):
            return False
        return all(effectiveness(tipo, especie.types) < SUPER_EFFECTIVE for tipo in sin_debilidad)

    candidatos: list[Candidate] = []
    for entrada in stats.all_entries():
        if not encaja(entrada.species_id):
            continue
        via = _species_roles(entrada.species_id, dex, stats, vocabulario).get(role)
        if not via:
            continue
        especie = dex.get_species(entrada.species_id)
        if especie is None:  # pragma: no cover - `encaja` ya lo ha comprobado
            continue
        candidatos.append(
            Candidate(
                species_id=entrada.species_id,
                name=entrada.name,
                types=especie.types,
                popularity=popularity(entrada.usage),
                usage=entrada.usage,
                rank=entrada.rank,
                via=via,
                why=(
                    f"se juega con {', '.join(via)}; "
                    f"uso {entrada.usage:.1%} (puesto {entrada.rank})"
                ),
            )
        )
    candidatos.sort(key=lambda c: -(c.usage or 0.0))
    elegidos = candidatos[:limit]

    if not any(c.popularity is Popularity.RARO for c in elegidos):
        raro = _buscar_raro(dex, stats, role, vocabulario, encaja)
        if raro is not None:
            elegidos = [*elegidos[: max(limit - 1, 1)], raro]
        else:
            pendientes.append(
                f"no he encontrado ninguna opción poco vista para '{role}' que cumpla "
                "las restricciones"
            )

    return CandidateList(
        role=role,
        role_es=definicion.name_es,
        candidates=tuple(elegidos),
        unchecked=tuple(dict.fromkeys(pendientes)),
    )


def _buscar_raro(
    dex: SqliteDex,
    stats: MetaStats,
    role: str,
    catalog: RoleCatalog,
    encaja: Callable[[str], bool],
) -> Candidate | None:
    """Una opción que nadie juega pero que podría hacerlo."""
    universales = universal_moves(dex)
    jugadas = {e.species_id for e in stats.all_entries()}
    for especie in dex.all_species():
        if especie.id in jugadas or not encaja(especie.id):
            continue
        via = _potential_roles(especie.id, dex, catalog, universales).get(role)
        if not via:
            continue
        return Candidate(
            species_id=especie.id,
            name=especie.name,
            types=especie.types,
            popularity=Popularity.RARO,
            via=via,
            why=(
                f"aprende {', '.join(via)}, pero **no aparece en las estadísticas** "
                "de este mes: nadie lo está jugando"
            ),
        )
    return None


def get_set_options(
    dex: SqliteDex,
    stats: MetaStats,
    species: str,
    *,
    kinds: tuple[str, ...] = ("ability", "item", "move", "spread"),
    limit: int = 6,
) -> SetOptions:
    """Opciones de set observadas y verificadas. RF-13.

    Lo observado se cruza con el learnset y con las habilidades de la especie
    antes de devolverlo. Importa poco en número —en M-C solo hay dos casos,
    por formas que Smogon agrega— pero el punto es que lo que sale de aquí
    está comprobado, no copiado.
    """
    species_id = dex.resolve_species(species)
    if species_id is None:
        raise ValueError(f"{species!r} no está en el roster de esta regulación")
    especie = dex.get_species(species_id)
    if especie is None:  # pragma: no cover - `resolve_species` ya lo garantiza
        raise ValueError(f"{species!r} no está en el roster de esta regulación")
    entrada = stats.entry(species_id)
    if entrada is None:
        return SetOptions(
            species_id=species_id,
            name=especie.name,
            rejected=(f"{species_id} no aparece en las estadísticas de este mes",),
            source=stats.describe(),
        )

    opciones: list[SetOption] = []
    rechazadas: list[str] = []
    reservas: list[str] = []
    objetos_conocidos = dex.known_ids("items")
    for kind in kinds:
        for opcion in stats.options(species_id, kind, limit=limit * 2):
            motivo = _motivo_rechazo(kind, opcion.value, species_id, especie.abilities, dex)
            if motivo:
                rechazadas.append(f"{opcion.value} ({kind}): {motivo}")
                continue
            if kind == "item" and opcion.value not in objetos_conocidos:
                reservas.append(
                    f"{opcion.value}: lo juega el {opcion.rate:.1%}, pero no está en la "
                    "lista de objetos de la regulación, que está incompleta"
                )
            opciones.append(
                SetOption(
                    kind=kind, value=opcion.value, rate=opcion.rate, tier=classify(opcion.rate)
                )
            )
            if sum(1 for o in opciones if o.kind == kind) >= limit:
                break

    return SetOptions(
        species_id=species_id,
        name=entrada.name,
        usage=entrada.usage,
        options=tuple(opciones),
        rejected=tuple(rechazadas),
        caveats=tuple(reservas),
        source=stats.describe(),
    )


def _motivo_rechazo(
    kind: str, valor: str, species_id: str, habilidades: tuple[str, ...], dex: SqliteDex
) -> str:
    if kind == "move":
        aprende = dex.learns(species_id, valor)
        if aprende is None:
            return "no tengo el learnset para comprobarlo"
        if not aprende:
            return "esta especie no lo aprende (seguramente sea de otra forma)"
    elif kind == "ability" and valor not in habilidades:
        return "esta especie no tiene esa habilidad (seguramente sea de otra forma)"
    # Los objetos NO se rechazan: ver `SetOptions.caveats`.
    return ""


def describe_types(types: tuple[str, ...]) -> str:
    return "/".join(TYPE_NAMES_ES.get(t, t) for t in types)
