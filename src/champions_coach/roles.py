"""Vocabulario de roles de VGC y etiquetas de stats. Base de RF-07.

El vocabulario es **cerrado** y vive en `data/roles.json`, no en el código: es
una lista curada que se va a tocar a mano según se aprenda del formato.

Las etiquetas de stats ("rápido", "tanque") son **relativas al roster de
Champions**, que reescaló las stats base: decir que algo es rápido porque pasa
de 100 de Velocidad sería usar la vara de medir de otro juego. Por eso
`StatBenchmarks` se calcula a partir del roster, y sin roster no hay etiquetas.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from importlib import resources
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from champions_coach.dex import Dex
from champions_coach.models import Species, StatTable
from champions_coach.natures import STATS, Stat

ROLES_RESOURCE: Final = "roles.json"

LOW = "bajo"
MEDIUM = "medio"
HIGH = "alto"


class RolesFileError(ValueError):
    """`roles.json` no existe o no se puede interpretar."""


class Role(BaseModel):
    """Un rol del vocabulario."""

    model_config = ConfigDict(frozen=True)

    name_es: str
    description: str = ""
    moves: frozenset[str] = frozenset()
    abilities: frozenset[str] = frozenset()
    items: frozenset[str] = frozenset()

    def triggers(
        self, moves: Iterable[str], ability: str | None, item: str | None
    ) -> tuple[str, ...]:
        """Qué del set activa este rol. Vacío si no lo activa nada.

        >>> rol = Role(name_es="Protección", moves=frozenset({"protect"}))
        >>> rol.triggers(["protect", "earthquake"], None, None)
        ('protect',)
        >>> rol.triggers(["earthquake"], None, None)
        ()
        """
        encontrados = [m for m in moves if m in self.moves]
        if ability is not None and ability in self.abilities:
            encontrados.append(ability)
        if item is not None and item in self.items:
            encontrados.append(item)
        return tuple(encontrados)

    def all_ids(self) -> frozenset[str]:
        return self.moves | self.abilities | self.items


class RoleCatalog(BaseModel):
    """El vocabulario entero."""

    model_config = ConfigDict(frozen=True)

    version: int = 1
    roles: dict[str, Role] = Field(default_factory=dict)


def load_roles(path: Path | None = None) -> RoleCatalog:
    """Carga el vocabulario. Sin argumento, el que viene con el paquete."""
    if path is None:
        crudo = (resources.files("champions_coach.data") / ROLES_RESOURCE).read_text(
            encoding="utf-8"
        )
    else:
        try:
            crudo = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise RolesFileError(f"no existe {path}") from exc
    try:
        datos = json.loads(crudo)
    except json.JSONDecodeError as exc:
        raise RolesFileError(f"el JSON de roles no es válido: {exc}") from exc
    try:
        return RoleCatalog.model_validate(datos)
    except ValueError as exc:
        raise RolesFileError(str(exc)) from exc


def validate_catalog(catalog: RoleCatalog, dex: Dex) -> tuple[str, ...]:
    """Devuelve los movimientos del vocabulario que la BD no conoce.

    El vocabulario está escrito a mano, así que puede tener identificadores
    mal. Esta función es la red: en cuanto haya BD de verdad (RF-09), un test
    la llama y canta los que no existan.

    Solo mira movimientos: habilidades y objetos no están en el protocolo
    `Dex` todavía.
    """
    desconocidos: list[str] = []
    for nombre, rol in catalog.roles.items():
        for movimiento in sorted(rol.moves):
            if dex.get_move(movimiento) is None:
                desconocidos.append(f"{nombre}: {movimiento}")
    return tuple(desconocidos)


# --- Etiquetas de stats relativas al roster -------------------------------


class StatBenchmarks(BaseModel):
    """Umbrales por stat, sacados del roster de Champions.

    `thresholds[stat]` es `(p25, p75)`: por debajo del primero es bajo, por
    encima del segundo es alto, en medio es medio.
    """

    model_config = ConfigDict(frozen=True)

    thresholds: dict[Stat, tuple[int, int]]
    sample_size: int

    @classmethod
    def from_roster(cls, roster: Iterable[Species]) -> StatBenchmarks:
        """Calcula los umbrales a partir de las stats base del roster.

        >>> from champions_coach.models import Species, StatTable
        >>> roster = [Species(id=str(i), name=str(i), types=("normal",),
        ...                   base_stats=StatTable(spe=i * 10)) for i in range(1, 5)]
        >>> StatBenchmarks.from_roster(roster).thresholds["spe"]
        (10, 30)
        """
        especies = list(roster)
        if not especies:
            raise ValueError("el roster está vacío: no se pueden calcular umbrales")
        umbrales: dict[Stat, tuple[int, int]] = {}
        for stat in STATS:
            valores = sorted(e.base_stats[stat] for e in especies)
            umbrales[stat] = (_percentil(valores, 25), _percentil(valores, 75))
        return cls(thresholds=umbrales, sample_size=len(especies))

    def label(self, stat: Stat, value: int) -> str:
        """Etiqueta `bajo`, `medio` o `alto` para ese valor de esa stat."""
        bajo, alto = self.thresholds[stat]
        if value <= bajo:
            return LOW
        if value >= alto:
            return HIGH
        return MEDIUM


def _percentil(ordenados: list[int], porcentaje: int) -> int:
    """Percentil por el método del rango más cercano (*nearest rank*). Sin numpy.

    >>> _percentil([10, 20, 30, 40], 25), _percentil([10, 20, 30, 40], 75)
    (10, 30)
    """
    if not ordenados:
        raise ValueError("lista vacía")
    indice = max(0, math.ceil(porcentaje / 100 * len(ordenados)) - 1)
    return ordenados[min(indice, len(ordenados) - 1)]


def stat_labels(base_stats: StatTable, benchmarks: StatBenchmarks) -> dict[Stat, str]:
    """Etiqueta las seis stats de una especie."""
    return {stat: benchmarks.label(stat, base_stats[stat]) for stat in STATS}
