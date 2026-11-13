"""Informe de meta: encaje de los sets y amenazas sin respuesta. RF-08.

Dos preguntas distintas:

1. **¿Mi set es el que se juega?** Para cada opción del set (habilidad,
   objeto, movimiento, reparto) se mira su tasa de uso real en ese Pokémon y
   se clasifica en *locked / contested / fringe*. Una opción que **no aparece
   nunca** no es lo mismo que una minoritaria, y se reporta aparte.

2. **¿Qué del top del meta no tengo respuesta?** En la v1 se contesta por
   **tipos**, no con cálculos de daño: se mira si alguien del equipo le pega
   súper eficaz, y si alguien aguanta sus movimientos habituales. Las dos
   cosas usan los movimientos que esa amenaza lleva **de verdad** según las
   estadísticas, no sus STAB teóricos.

Toda cifra que sale de aquí viene de una fila de la BD: la tasa, el uso y el
puesto. `source` dice de qué snapshot.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from champions_coach.dex import Dex
from champions_coach.meta import MetaStats, Tier, classify
from champions_coach.models import Team
from champions_coach.typechart import CHART, TYPE_NAMES_ES, effectiveness

SUPER_EFFECTIVE = 2.0
DEFAULT_TOP = 20
COMMON_MOVE_MIN = 0.30
"""Tasa a partir de la cual se considera que una amenaza "lleva" un movimiento."""


class OptionFit(BaseModel):
    """Una opción del set, comparada con lo que se juega."""

    model_config = ConfigDict(frozen=True)

    kind: str
    value: str
    rate: float | None
    """`None` si esa opción no aparece en las estadísticas."""

    tier: Tier | None

    below_threshold: bool = False
    """Solo para repartos: existe, pero por debajo del umbral que se guarda.

    No es lo mismo que `unseen`. Decir "nadie juega este reparto" cuando lo
    que pasa es que no lo guardamos sería inventar un dato.
    """

    @property
    def unseen(self) -> bool:
        """No se ha visto nunca, de verdad."""
        return self.rate is None and not self.below_threshold


class MemberFit(BaseModel):
    """Encaje de un miembro con el meta."""

    model_config = ConfigDict(frozen=True)

    member: int
    species: str
    usage: float | None = None
    rank: int | None = None
    fits: tuple[OptionFit, ...] = ()

    @property
    def unseen(self) -> tuple[OptionFit, ...]:
        """Lo del set que no se ha visto nunca. Ni bueno ni malo: a mirar."""
        return tuple(f for f in self.fits if f.unseen)

    @property
    def fringe(self) -> tuple[OptionFit, ...]:
        return tuple(f for f in self.fits if f.tier is Tier.FRINGE)

    @property
    def off_meta(self) -> bool:
        """¿Este Pokémon ni siquiera aparece en las estadísticas?"""
        return self.usage is None


class Threat(BaseModel):
    """Una amenaza del top del meta y por qué no tienes respuesta."""

    model_config = ConfigDict(frozen=True)

    species: str
    name: str
    rank: int
    usage: float
    can_hit: bool
    """¿Alguien del equipo le pega súper eficaz?"""

    can_wall: bool
    """¿Alguien del equipo aguanta todos sus movimientos habituales?"""

    attacking_types: tuple[str, ...] = ()
    reason: str = ""


class MetaReport(BaseModel):
    """Resultado de `meta_report`."""

    model_config = ConfigDict(frozen=True)

    source: str = ""
    members: tuple[MemberFit, ...] = ()
    threats: tuple[Threat, ...] = ()
    unchecked: tuple[str, ...] = ()

    @property
    def unanswered(self) -> tuple[Threat, ...]:
        """Las amenazas en las que falla algo, de más usada a menos."""
        return tuple(t for t in self.threats if not (t.can_hit and t.can_wall))


def meta_report(
    team: Team,
    dex: Dex,
    stats: MetaStats,
    *,
    top: int = DEFAULT_TOP,
) -> MetaReport:
    """Analiza el encaje del equipo con el meta. RF-08."""
    pendientes: list[str] = []
    if not stats.available:
        return MetaReport(
            unchecked=(
                "no hay estadísticas de uso en la BD: no se ha podido comprobar "
                "nada del meta (regenera con `python -m champions_coach.ingest.pull`)",
            )
        )

    miembros = tuple(_fit(indice, team, dex, stats) for indice in range(len(team.members)))
    for encaje in miembros:
        if encaje.off_meta:
            pendientes.append(
                f"{encaje.species} no aparece en las estadísticas: no se puede "
                "comparar su set con nada"
            )

    amenazas = _threats(team, dex, stats, top, pendientes)
    return MetaReport(
        source=stats.describe(),
        members=miembros,
        threats=amenazas,
        unchecked=tuple(dict.fromkeys(pendientes)),
    )


def _fit(indice: int, team: Team, dex: Dex, stats: MetaStats) -> MemberFit:
    miembro = team.members[indice]
    entrada = stats.entry(miembro.species)
    if entrada is None:
        return MemberFit(member=indice, species=miembro.species)

    elegidas: list[tuple[str, str]] = []
    if miembro.ability:
        elegidas.append(("ability", miembro.ability))
    if miembro.item:
        elegidas.append(("item", miembro.item))
    elegidas.extend(("move", movimiento) for movimiento in miembro.moves)
    elegidas.append(("spread", _spread_key(team, indice)))

    umbral = stats.spread_threshold
    encajes = []
    for kind, valor in elegidas:
        tasa = stats.rate(miembro.species, kind, valor)
        encajes.append(
            OptionFit(
                kind=kind,
                value=valor,
                rate=tasa,
                tier=None if tasa is None else classify(tasa),
                below_threshold=tasa is None and kind == "spread" and umbral > 0,
            )
        )
    return MemberFit(
        member=indice,
        species=miembro.species,
        usage=entrada.usage,
        rank=entrada.rank,
        fits=tuple(encajes),
    )


def _spread_key(team: Team, indice: int) -> str:
    """El reparto con el formato de Smogon: `Naturaleza:hp/atk/def/spa/spd/spe`."""
    miembro = team.members[indice]
    puntos = "/".join(str(miembro.sp[stat]) for stat in ("hp", "atk", "def", "spa", "spd", "spe"))
    return f"{miembro.nature.capitalize()}:{puntos}"


def _threats(
    team: Team, dex: Dex, stats: MetaStats, top: int, pendientes: list[str]
) -> tuple[Threat, ...]:
    equipo = []
    for indice, miembro in enumerate(team.members):
        especie = dex.get_species(miembro.species)
        if especie is None:
            pendientes.append(f"no tengo datos de {miembro.species}: no cuenta para las amenazas")
            continue
        ataques = []
        for movimiento_id in miembro.moves:
            movimiento = dex.get_move(movimiento_id)
            if movimiento is not None and movimiento.is_damaging and movimiento.type in CHART:
                ataques.append(movimiento.type)
        equipo.append((indice, miembro, especie, ataques))

    amenazas: list[Threat] = []
    for entrada in stats.top(top):
        especie = dex.get_species(entrada.species_id)
        if especie is None:
            pendientes.append(
                f"{entrada.species_id} está en el top del meta pero no en el roster: "
                "no se ha podido analizar"
            )
            continue

        tipos_ataque = tuple(
            dict.fromkeys(
                movimiento.type
                for opcion in stats.options(entrada.species_id, "move")
                if opcion.rate >= COMMON_MOVE_MIN
                and (movimiento := dex.get_move(opcion.value)) is not None
                and movimiento.is_damaging
                and movimiento.type in CHART
            )
        )

        le_pego = any(
            effectiveness(tipo, especie.types) >= SUPER_EFFECTIVE
            for _, _, _, ataques in equipo
            for tipo in ataques
        )
        lo_aguanto = any(
            all(
                effectiveness(tipo, defensor.types, miembro.ability) < SUPER_EFFECTIVE
                for tipo in tipos_ataque
            )
            for _, miembro, defensor, _ in equipo
        )

        amenazas.append(
            Threat(
                species=entrada.species_id,
                name=entrada.name,
                rank=entrada.rank,
                usage=entrada.usage,
                can_hit=le_pego,
                can_wall=lo_aguanto,
                attacking_types=tipos_ataque,
                reason=_reason(le_pego, lo_aguanto, tipos_ataque),
            )
        )
    return tuple(amenazas)


def _reason(le_pego: bool, lo_aguanto: bool, tipos: tuple[str, ...]) -> str:
    nombres = ", ".join(TYPE_NAMES_ES.get(t, t) for t in tipos) or "sin datos de movimientos"
    if le_pego and lo_aguanto:
        return "tienes respuesta: alguien le pega súper eficaz y alguien lo aguanta"
    if not le_pego and not lo_aguanto:
        return f"nadie le pega súper eficaz y todo el equipo cae ante {nombres}"
    if not le_pego:
        return "nadie del equipo le pega súper eficaz"
    return f"nadie del equipo aguanta sus movimientos habituales ({nombres})"
