"""Informe de roles: qué cubre el equipo y qué le falta. RF-07.

Detectar los roles **no necesita BD**: sale todo del set (movimientos,
habilidad, objeto) contra el vocabulario de `roles.json`. Lo que sí la
necesita son las etiquetas de stats, porque tienen que ser relativas al roster
de Champions; sin roster no se etiqueta y se dice.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from champions_coach.dex import Dex
from champions_coach.models import Team
from champions_coach.natures import Stat
from champions_coach.roles import (
    HIGH,
    LOW,
    RoleCatalog,
    StatBenchmarks,
    load_roles,
    stat_labels,
)

BULKY_MIN = 2
"""Cuántas de (PS, Defensa, Defensa Especial) tienen que ser altas para ser un muro."""


class RoleHit(BaseModel):
    """Un miembro que cubre un rol, y por qué."""

    model_config = ConfigDict(frozen=True)

    member: int
    species: str
    via: tuple[str, ...]
    """Lo que activa el rol: movimientos, habilidad u objeto."""


class RoleCoverage(BaseModel):
    """Estado de un rol en el equipo."""

    model_config = ConfigDict(frozen=True)

    role: str
    name_es: str
    description: str = ""
    members: tuple[RoleHit, ...] = ()

    @property
    def covered(self) -> bool:
        return bool(self.members)

    @property
    def count(self) -> int:
        return len(self.members)


class MemberStatLabels(BaseModel):
    """Cómo es un miembro **comparado con el roster de Champions**."""

    model_config = ConfigDict(frozen=True)

    member: int
    species: str
    labels: dict[Stat, str]

    @property
    def fast(self) -> bool:
        return self.labels["spe"] == HIGH

    @property
    def slow(self) -> bool:
        """Interesa para Trick Room."""
        return self.labels["spe"] == LOW

    @property
    def bulky(self) -> bool:
        return sum(self.labels[s] == HIGH for s in ("hp", "def", "spd")) >= BULKY_MIN


class RoleReport(BaseModel):
    """Resultado de `role_report`."""

    model_config = ConfigDict(frozen=True)

    coverage: tuple[RoleCoverage, ...] = ()
    """Todos los roles del vocabulario, cubiertos o no."""

    missing: tuple[str, ...] = ()
    """Identificadores de los roles que no cubre nadie."""

    stat_labels: tuple[MemberStatLabels, ...] = ()
    unchecked: tuple[str, ...] = ()

    @property
    def gaps(self) -> tuple[RoleCoverage, ...]:
        """Los roles que faltan, con su nombre y descripción."""
        return tuple(c for c in self.coverage if not c.covered)

    def missing_names(self) -> tuple[str, ...]:
        """Nombres en español de lo que falta, para el informe.

        >>> RoleReport(coverage=(RoleCoverage(role="fake_out", name_es="Fake Out"),),
        ...            missing=("fake_out",)).missing_names()
        ('Fake Out',)
        """
        return tuple(c.name_es for c in self.gaps)

    def covered_roles(self) -> tuple[str, ...]:
        return tuple(c.role for c in self.coverage if c.covered)


def role_report(
    team: Team,
    *,
    catalog: RoleCatalog | None = None,
    dex: Dex | None = None,
    benchmarks: StatBenchmarks | None = None,
) -> RoleReport:
    """Analiza los roles de un equipo. RF-07.

    `catalog` por defecto es el vocabulario que viene con el paquete.
    `dex` y `benchmarks` solo hacen falta para las etiquetas de stats.
    """
    vocabulario = catalog if catalog is not None else load_roles()
    pendientes: list[str] = []

    cobertura: list[RoleCoverage] = []
    faltan: list[str] = []
    for nombre, rol in vocabulario.roles.items():
        aciertos: list[RoleHit] = []
        for indice, miembro in enumerate(team.members):
            via = rol.triggers(miembro.moves, miembro.ability, miembro.item)
            if via:
                aciertos.append(RoleHit(member=indice, species=miembro.species, via=via))
        cobertura.append(
            RoleCoverage(
                role=nombre,
                name_es=rol.name_es,
                description=rol.description,
                members=tuple(aciertos),
            )
        )
        if not aciertos:
            faltan.append(nombre)

    etiquetas = _stat_labels(team, dex, benchmarks, pendientes)

    return RoleReport(
        coverage=tuple(cobertura),
        missing=tuple(faltan),
        stat_labels=tuple(etiquetas),
        unchecked=tuple(dict.fromkeys(pendientes)),
    )


def _stat_labels(
    team: Team,
    dex: Dex | None,
    benchmarks: StatBenchmarks | None,
    pendientes: list[str],
) -> list[MemberStatLabels]:
    if benchmarks is None:
        pendientes.append(
            "no hay umbrales del roster de Champions: no se etiquetan las stats "
            "(decir 'rápido' con la vara de medir de otro juego sería mentir)"
        )
        return []
    if dex is None:
        pendientes.append("no hay BD cargada: no se pueden leer las stats base")
        return []

    etiquetas: list[MemberStatLabels] = []
    for indice, miembro in enumerate(team.members):
        especie = dex.get_species(miembro.species)
        if especie is None:
            pendientes.append(f"no tengo datos de {miembro.species}: no se etiquetan sus stats")
            continue
        etiquetas.append(
            MemberStatLabels(
                member=indice,
                species=miembro.species,
                labels=stat_labels(especie.base_stats, benchmarks),
            )
        )
    return etiquetas
