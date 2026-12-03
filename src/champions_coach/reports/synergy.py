"""Guía de uso del equipo: qué hace cada uno y qué parejas funcionan. RF-26.

Los otros informes miran el equipo como un bloque: estas son sus debilidades,
estos los roles que le faltan. Pero un equipo de VGC no se juega de seis en
seis ni de uno en uno, se juega **de dos en dos**, y hay cosas que solo se
ven mirando parejas: dos Pokémon que por separado están bien pueden compartir
la misma debilidad y caerse juntos al primer ataque.

Lo que calcula, y nada más que esto:

- Por cada uno: a qué puede entrar, qué le entra a él, a qué pega fuerte, de
  qué roles va y a qué velocidad.
- Por cada pareja: qué debilidades del otro tapa cada uno, cuáles comparten
  (que es lo que de verdad duele) y cuánto se juegan juntos de verdad, según
  los datos de uso.

> [!warning] Esto no es un plan de partida
> Es el mapa, no el camino. Sabe de tipos, de Velocidad y de los roles que
> declara cada set; **no sabe de secuencias**: no entiende que proteges un
> turno para que entre el Viento Afín, ni que sacrificas uno para colocar al
> otro, ni nada que dependa de lo que haga el rival. Eso es lo que tienes que
> poner tú encima.

La puntuación de una pareja es `debilidades que se tapan - 2 * compartidas`.
Las compartidas pesan el doble a propósito: tapar una debilidad del compañero
te da una entrada, pero compartirla te puede costar los dos a la vez.
"""

from __future__ import annotations

from itertools import combinations

from pydantic import BaseModel, ConfigDict

from champions_coach.dex import Dex
from champions_coach.meta import MetaStats
from champions_coach.models import PokemonSet, Species, Team
from champions_coach.reports.roles import RoleReport, role_report
from champions_coach.speeds import final_speed
from champions_coach.typechart import CHART, TYPE_NAMES_ES, TYPES, effectiveness

RESISTE = 0.5
"""Hasta aquí cuenta como entrada. Un x1 no es una entrada, es aguantar."""

AMENAZA = 2.0
"""Desde aquí cuenta como debilidad."""

CUADRUPLE = 4.0

TEAMMATES = 40
"""Cuántos compañeros pedir a los datos de uso para buscar al otro dentro."""


class MemberGuide(BaseModel):
    """Un miembro, resumido por lo que te hace falta saber al jugarlo."""

    model_config = ConfigDict(frozen=True)

    member: int
    species: str
    roles: tuple[str, ...] = ()
    roles_es: tuple[str, ...] = ()
    speed: int = 0
    switch_into: tuple[str, ...] = ()
    """Tipos que recibe a x0,5 o menos: a esto le puedes meter."""

    immune_to: tuple[str, ...] = ()
    weak_to: tuple[str, ...] = ()
    quad_to: tuple[str, ...] = ()
    """De las debilidades, las que recibe a x4. Son las que te matan de una."""

    threatens: tuple[str, ...] = ()
    """Tipos a los que pega súper eficaz con los ataques que lleva."""

    @property
    def switch_into_es(self) -> tuple[str, ...]:
        return tuple(TYPE_NAMES_ES.get(t, t) for t in self.switch_into)


class PairSynergy(BaseModel):
    """Dos del equipo, y qué se aportan.

    `together` es el porcentaje de equipos con uno que llevan al otro, según
    los datos de uso. Es asimétrico por naturaleza (llevar un Pokémon raro casi
    siempre implica el popular, no al revés), así que se guarda el que se
    encuentre y se dice de dónde sale.
    """

    model_config = ConfigDict(frozen=True)

    a: int
    b: int
    species_a: str
    species_b: str
    a_covers_b: tuple[str, ...] = ()
    """Debilidades de B a las que A puede entrar."""

    b_covers_a: tuple[str, ...] = ()
    shared: tuple[str, ...] = ()
    """Tipos que amenazan a los dos. Lo que hunde una pareja."""

    shared_quad: tuple[str, ...] = ()
    """De las compartidas, las que alguno recibe a x4."""

    together: float | None = None
    speed_a: int = 0
    speed_b: int = 0

    @property
    def covered(self) -> int:
        return len(self.a_covers_b) + len(self.b_covers_a)

    @property
    def score(self) -> int:
        return self.covered - 2 * len(self.shared)


class SynergyReport(BaseModel):
    """Resultado de `synergy_report`."""

    model_config = ConfigDict(frozen=True)

    members: tuple[MemberGuide, ...] = ()
    pairs: tuple[PairSynergy, ...] = ()
    """De mejor a peor parada, con desempates deterministas."""

    core: tuple[int, int] | None = None
    """La pareja mejor parada. Una sugerencia, no el núcleo oficial."""

    fragile: tuple[PairSynergy, ...] = ()
    """Las que comparten debilidad: las que conviene no sacar juntas."""

    speed_order: tuple[int, ...] = ()
    """Miembros de más rápido a más lento."""

    unchecked: tuple[str, ...] = ()
    """Lo que no se ha podido mirar por falta de datos (RF-11)."""


def _dedup(valores: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(valores))


def _tipos_validos(especie: Species) -> bool:
    return all(tipo in CHART for tipo in especie.types)


def _perfil(
    miembro: PokemonSet, especie: Species
) -> tuple[dict[str, float], list[str], list[str], list[str]]:
    """Cómo le entra cada tipo: el mapa entero y las tres listas que salen de él."""
    mapa = {t: effectiveness(t, especie.types, miembro.ability) for t in TYPES}
    entradas = [t for t, m in mapa.items() if m <= RESISTE]
    inmunidades = [t for t, m in mapa.items() if m == 0.0]
    debilidades = [t for t, m in mapa.items() if m >= AMENAZA]
    return mapa, entradas, inmunidades, debilidades


def synergy_report(
    team: Team,
    dex: Dex,
    stats: MetaStats | None = None,
    *,
    roles: RoleReport | None = None,
) -> SynergyReport:
    """Guía de uso del equipo. RF-26.

    `stats` es opcional: sin él sale todo menos el "cuánto se juegan juntos",
    que es el único dato que no se puede deducir del equipo. `roles` se puede
    pasar ya calculado para no repetir el trabajo cuando se piden los informes
    todos de golpe.
    """
    pendientes: list[str] = []
    miembros: list[tuple[int, PokemonSet, Species]] = []

    for indice, miembro in enumerate(team.members):
        especie = dex.get_species(miembro.species)
        if especie is None:
            pendientes.append(
                f"no tengo datos de {miembro.species}: queda fuera de la guía"
            )
            continue
        if not _tipos_validos(especie):
            pendientes.append(
                f"{miembro.species} tiene tipos que no reconozco "
                f"({', '.join(especie.types)}): queda fuera de la guía"
            )
            continue
        miembros.append((indice, miembro, especie))

    informe_roles = roles if roles is not None else role_report(team, dex=dex)
    por_miembro: dict[int, list[tuple[str, str]]] = {}
    for cobertura in informe_roles.coverage:
        for golpe in cobertura.members:
            por_miembro.setdefault(golpe.member, []).append(
                (cobertura.role, cobertura.name_es)
            )

    fichas: list[MemberGuide] = []
    mapas: dict[int, dict[str, float]] = {}
    velocidades: dict[int, int] = {}

    for indice, miembro, especie in miembros:
        mapa, entradas, inmunidades, debilidades = _perfil(miembro, especie)
        mapas[indice] = mapa
        velocidad, _ = final_speed(miembro, especie)
        velocidades[indice] = velocidad

        amenaza: list[str] = []
        for movimiento_id in miembro.moves:
            movimiento = dex.get_move(movimiento_id)
            if movimiento is None:
                pendientes.append(
                    f"no tengo datos de {movimiento_id}: no cuenta para lo que amenaza"
                )
                continue
            if movimiento.type not in CHART:
                pendientes.append(
                    f"{movimiento_id} es de un tipo que no reconozco "
                    f"({movimiento.type}): no cuenta para lo que amenaza"
                )
                continue
            if not movimiento.is_damaging:
                continue
            amenaza += [t for t in TYPES if effectiveness(movimiento.type, (t,)) > 1.0]

        suyos = por_miembro.get(indice, [])
        fichas.append(
            MemberGuide(
                member=indice,
                species=miembro.species,
                roles=tuple(r for r, _ in suyos),
                roles_es=tuple(n for _, n in suyos),
                speed=velocidad,
                switch_into=tuple(entradas),
                immune_to=tuple(inmunidades),
                weak_to=tuple(debilidades),
                quad_to=tuple(t for t in debilidades if mapa[t] >= CUADRUPLE),
                threatens=_dedup(amenaza),
            )
        )

    parejas = _parejas(miembros, mapas, velocidades, stats)
    return SynergyReport(
        members=tuple(fichas),
        pairs=parejas,
        core=(parejas[0].a, parejas[0].b) if parejas else None,
        fragile=tuple(p for p in parejas if p.shared),
        speed_order=tuple(
            sorted(velocidades, key=lambda i: (-velocidades[i], i))
        ),
        unchecked=_dedup(pendientes),
    )


def _parejas(
    miembros: list[tuple[int, PokemonSet, Species]],
    mapas: dict[int, dict[str, float]],
    velocidades: dict[int, int],
    stats: MetaStats | None,
) -> tuple[PairSynergy, ...]:
    """Todas las parejas del equipo, de mejor a peor parada."""
    parejas: list[PairSynergy] = []
    for (ia, ma, _ea), (ib, mb, _eb) in combinations(miembros, 2):
        mapa_a, mapa_b = mapas[ia], mapas[ib]
        compartidas = [t for t in TYPES if mapa_a[t] >= AMENAZA and mapa_b[t] >= AMENAZA]
        parejas.append(
            PairSynergy(
                a=ia,
                b=ib,
                species_a=ma.species,
                species_b=mb.species,
                # A tapa una debilidad de B si a él le entra flojo lo que a B
                # le entra fuerte: eso es una entrada de verdad.
                a_covers_b=tuple(
                    t for t in TYPES if mapa_b[t] >= AMENAZA and mapa_a[t] <= RESISTE
                ),
                b_covers_a=tuple(
                    t for t in TYPES if mapa_a[t] >= AMENAZA and mapa_b[t] <= RESISTE
                ),
                shared=tuple(compartidas),
                shared_quad=tuple(
                    t
                    for t in compartidas
                    if mapa_a[t] >= CUADRUPLE or mapa_b[t] >= CUADRUPLE
                ),
                together=_juntos(ma.species, mb.species, stats),
                speed_a=velocidades[ia],
                speed_b=velocidades[ib],
            )
        )
    parejas.sort(key=lambda p: (-p.score, -p.covered, p.a, p.b))
    return tuple(parejas)


def _juntos(a: str, b: str, stats: MetaStats | None) -> float | None:
    """Cuánto se juegan juntos, si los datos de uso lo saben."""
    if stats is None:
        return None
    for especie, otro in ((a, b), (b, a)):
        for companero, tasa in stats.teammates(especie, limit=TEAMMATES):
            if companero == otro:
                return tasa
    return None
