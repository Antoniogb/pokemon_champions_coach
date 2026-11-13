"""Informe de tipos: debilidades, resistencias y cobertura ofensiva. RF-06.

Python puro y determinista. Lo único que entra de fuera son los datos del
`Dex`, y lo que no esté ahí se reporta en `unchecked` en vez de inventarse.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from champions_coach.dex import Dex
from champions_coach.models import Move, PokemonSet, Species, Team
from champions_coach.typechart import CHART, TYPE_NAMES_ES, TYPES, effectiveness

QUAD = 4.0


class MemberExposure(BaseModel):
    """Cómo le afecta un tipo a un miembro concreto."""

    model_config = ConfigDict(frozen=True)

    member: int
    species: str
    multiplier: float


class TypeExposure(BaseModel):
    """Qué le hace un tipo atacante al equipo."""

    model_config = ConfigDict(frozen=True)

    type: str
    type_es: str
    members: tuple[MemberExposure, ...]
    worst: float
    """El multiplicador más extremo del equipo para ese tipo."""

    @property
    def count(self) -> int:
        return len(self.members)

    @property
    def quad(self) -> tuple[str, ...]:
        """Especies que lo reciben x4 o más. "Marca las debilidades x4" de RF-06.

        >>> TypeExposure(type="ice", type_es="Hielo", worst=4.0, members=[
        ...     MemberExposure(member=0, species="garchomp", multiplier=4.0),
        ...     MemberExposure(member=1, species="meowscarada", multiplier=2.0)]).quad
        ('garchomp',)
        """
        return tuple(m.species for m in self.members if m.multiplier >= QUAD)

    @property
    def immune(self) -> tuple[str, ...]:
        """Especies inmunes. Solo tiene sentido en resistencias."""
        return tuple(m.species for m in self.members if m.multiplier == 0.0)


class OffensiveCoverage(BaseModel):
    """Quién del equipo pega súper eficaz a un tipo."""

    model_config = ConfigDict(frozen=True)

    type: str
    type_es: str
    members: tuple[int, ...]
    moves: tuple[str, ...]

    @property
    def covered(self) -> bool:
        return bool(self.members)


class TypeReport(BaseModel):
    """Resultado de `type_report`."""

    model_config = ConfigDict(frozen=True)

    weaknesses: tuple[TypeExposure, ...] = ()
    """Ordenadas de más grave a menos: primero cuántos miembros, luego x4."""

    resistances: tuple[TypeExposure, ...] = ()
    coverage: tuple[OffensiveCoverage, ...] = ()
    uncovered: tuple[str, ...] = ()
    """Tipos a los que **nadie** del equipo pega súper eficaz."""

    unchecked: tuple[str, ...] = ()
    """Lo que no se ha podido mirar por falta de datos (RF-11)."""

    def shared_weaknesses(self, minimum: int = 2) -> tuple[TypeExposure, ...]:
        """Debilidades que comparten al menos `minimum` miembros."""
        return tuple(w for w in self.weaknesses if w.count >= minimum)


def _dedup(valores: list[str]) -> tuple[str, ...]:
    vistos: dict[str, None] = {}
    for valor in valores:
        vistos.setdefault(valor, None)
    return tuple(vistos)


def _tipos_validos(species: Species) -> bool:
    return all(tipo in CHART for tipo in species.types)


def type_report(team: Team, dex: Dex) -> TypeReport:
    """Analiza los tipos de un equipo. RF-06.

    Un miembro cuya especie no esté en la BD no entra en el análisis y se
    apunta en `unchecked`: es mejor un informe sobre 5 de 6 diciéndolo que un
    informe sobre 6 con un hueco inventado.
    """
    pendientes: list[str] = []
    miembros: list[tuple[int, PokemonSet, Species]] = []

    for indice, miembro in enumerate(team.members):
        especie = dex.get_species(miembro.species)
        if especie is None:
            pendientes.append(
                f"no tengo datos de {miembro.species}: queda fuera del análisis de tipos"
            )
            continue
        if not _tipos_validos(especie):
            pendientes.append(
                f"{miembro.species} tiene tipos que no reconozco ({', '.join(especie.types)}): "
                "queda fuera del análisis de tipos"
            )
            continue
        miembros.append((indice, miembro, especie))

    debilidades: list[TypeExposure] = []
    resistencias: list[TypeExposure] = []

    for tipo in TYPES:
        expuestos: list[MemberExposure] = []
        resistentes: list[MemberExposure] = []
        for indice, miembro, especie in miembros:
            multiplicador = effectiveness(tipo, especie.types, miembro.ability)
            exposicion = MemberExposure(
                member=indice, species=miembro.species, multiplier=multiplicador
            )
            if multiplicador > 1.0:
                expuestos.append(exposicion)
            elif multiplicador < 1.0:
                resistentes.append(exposicion)
        if expuestos:
            debilidades.append(
                TypeExposure(
                    type=tipo,
                    type_es=TYPE_NAMES_ES[tipo],
                    members=tuple(expuestos),
                    worst=max(e.multiplier for e in expuestos),
                )
            )
        if resistentes:
            resistencias.append(
                TypeExposure(
                    type=tipo,
                    type_es=TYPE_NAMES_ES[tipo],
                    members=tuple(resistentes),
                    worst=min(r.multiplier for r in resistentes),
                )
            )

    debilidades.sort(key=lambda e: (-e.count, -e.worst, e.type))
    resistencias.sort(key=lambda e: (-e.count, e.worst, e.type))

    ataques: list[tuple[int, Move]] = []
    for indice, miembro, _ in miembros:
        for movimiento_id in miembro.moves:
            movimiento = dex.get_move(movimiento_id)
            if movimiento is None:
                pendientes.append(
                    f"no tengo datos de {movimiento_id}: no cuenta para la cobertura ofensiva"
                )
                continue
            if movimiento.type not in CHART:
                pendientes.append(
                    f"{movimiento_id} es de un tipo que no reconozco ({movimiento.type}): "
                    "no cuenta para la cobertura ofensiva"
                )
                continue
            if movimiento.is_damaging:
                ataques.append((indice, movimiento))

    cobertura: list[OffensiveCoverage] = []
    sin_cubrir: list[str] = []
    for tipo in TYPES:
        atacantes: list[int] = []
        movimientos: list[str] = []
        for indice, movimiento in ataques:
            if effectiveness(movimiento.type, (tipo,)) > 1.0:
                if indice not in atacantes:
                    atacantes.append(indice)
                movimientos.append(movimiento.id)
        cobertura.append(
            OffensiveCoverage(
                type=tipo,
                type_es=TYPE_NAMES_ES[tipo],
                members=tuple(atacantes),
                moves=_dedup(movimientos),
            )
        )
        if not atacantes:
            sin_cubrir.append(tipo)

    return TypeReport(
        weaknesses=tuple(debilidades),
        resistances=tuple(resistencias),
        coverage=tuple(cobertura),
        uncovered=tuple(sin_cubrir),
        unchecked=_dedup(pendientes),
    )
