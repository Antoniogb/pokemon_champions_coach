"""Acceso a las estadísticas de uso y clasificación *locked / contested / fringe*.

La clasificación es la base de la regla "para cada necesidad, 2-3 opciones,
**al menos una no típica**" del diseño. Se mide sobre la tasa de uso de cada
opción dentro de ese Pokémon, no sobre el meta entero: lo que interesa es si
*ese* objeto es el que lleva todo el mundo *en ese* Pokémon.

Los umbrales son una convención, no una verdad: están aquí, con nombre, para
poder discutirlos.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict

LOCKED_MIN: Final = 0.80
"""A partir de aquí, la opción es prácticamente obligatoria."""

FRINGE_MAX: Final = 0.20
"""Por debajo de aquí, es minoritaria: se juega, pero poco."""

KINDS: Final = ("ability", "item", "move", "spread")


class Tier(StrEnum):
    """Cómo de fijada está una opción en el meta."""

    LOCKED = "locked"
    CONTESTED = "contested"
    FRINGE = "fringe"


TIER_NAMES_ES: Final[dict[Tier, str]] = {
    Tier.LOCKED: "estándar",
    Tier.CONTESTED: "repartido",
    Tier.FRINGE: "poco común",
}


def classify(rate: float) -> Tier:
    """Clasifica una tasa de uso (0..1).

    >>> classify(0.95), classify(0.45), classify(0.03)
    (<Tier.LOCKED: 'locked'>, <Tier.CONTESTED: 'contested'>, <Tier.FRINGE: 'fringe'>)
    """
    if rate >= LOCKED_MIN:
        return Tier.LOCKED
    if rate <= FRINGE_MAX:
        return Tier.FRINGE
    return Tier.CONTESTED


class MetaOption(BaseModel):
    """Una opción observada en el meta, con el dato que la justifica."""

    model_config = ConfigDict(frozen=True)

    kind: str
    value: str
    rate: float
    tier: Tier

    @property
    def tier_es(self) -> str:
        return TIER_NAMES_ES[self.tier]


class MetaEntry(BaseModel):
    """Un Pokémon en las estadísticas."""

    model_config = ConfigDict(frozen=True)

    species_id: str
    name: str
    rank: int
    usage: float
    raw_count: int = 0


FORMATO: Final = re.compile(r"gen\d+championsvgc(\d{4})reg([a-z])([a-z])?")


def formato_legible(format_id: str) -> str:
    """`gen9championsvgc2026regmc` -> `VGC 2026 Reg M-C`.

    El id crudo es trazable pero ilegible, y es lo primero que se lee del
    informe. La traducción es reversible —no se pierde de dónde salen las
    cifras— y si algún día el id deja de tener esta forma se devuelve tal
    cual: más feo, pero nunca mentira.
    """
    encaje = FORMATO.fullmatch(format_id)
    if not encaje:
        return format_id
    ano, primera, segunda = encaje.groups()
    letras = primera.upper() + (f"-{segunda.upper()}" if segunda else "")
    return f"VGC {ano} Reg {letras}"


class MetaStats:
    """Lectura de las tablas de uso. Solo lectura, como el resto.

    Si la BD se generó sin estadísticas (`pull --no-usage`), `available` es
    `False` y todo lo demás devuelve vacío. Quien pregunte tiene que decirlo
    en "Datos no disponibles", no dar por hecho que el meta está vacío.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    @property
    def available(self) -> bool:
        fila = self._conn.execute("SELECT COUNT(*) FROM usage").fetchone()
        return int(fila[0]) > 0

    def info(self) -> dict[str, str]:
        """Mes, formato, corte y número de combates del snapshot."""
        return {
            str(f["key"]).removeprefix("usage_"): str(f["value"])
            for f in self._conn.execute("SELECT key, value FROM meta WHERE key LIKE 'usage_%'")
        }

    def describe(self) -> str:
        """Una línea citable en el informe, para que las cifras sean trazables."""
        datos = self.info()
        if not datos:
            return "sin estadísticas de uso"
        return (
            f"{formato_legible(datos.get('format', '?'))} {datos.get('month', '?')}, "
            f"corte {datos.get('cutoff', '?')}, "
            f"{int(datos.get('battles', 0)):,} combates".replace(",", ".")
        )

    @property
    def spread_threshold(self) -> float:
        """Por debajo de esta tasa, los repartos **no se guardaron**.

        Importa para no confundir "no está entre los guardados" con "no se ha
        visto nunca". Es 0 si no se recortó nada.
        """
        return float(self.info().get("spread_min_rate") or 0.0)

    def entry(self, species_id: str) -> MetaEntry | None:
        fila = self._conn.execute(
            "SELECT species_id, name, rank, usage, raw_count FROM usage WHERE species_id = ?",
            (species_id,),
        ).fetchone()
        return None if fila is None else MetaEntry(**dict(fila))

    def top(self, limit: int = 20) -> list[MetaEntry]:
        return [
            MetaEntry(**dict(f))
            for f in self._conn.execute(
                "SELECT species_id, name, rank, usage, raw_count FROM usage ORDER BY rank LIMIT ?",
                (limit,),
            )
        ]

    def options(self, species_id: str, kind: str, limit: int = 0) -> list[MetaOption]:
        """Opciones observadas de un tipo, de más usada a menos."""
        if kind not in KINDS:
            raise ValueError(f"tipo de opción desconocido: {kind!r}")
        # El desempate por `value` es para que el orden sea determinista: dos
        # opciones con la misma tasa salían en orden arbitrario.
        consulta = (
            "SELECT kind, value, rate FROM usage_options "
            "WHERE species_id = ? AND kind = ? ORDER BY rate DESC, value"
        )
        parametros: tuple[object, ...] = (species_id, kind)
        if limit:
            consulta += " LIMIT ?"
            parametros = (*parametros, limit)
        return [
            MetaOption(
                kind=str(f["kind"]),
                value=str(f["value"]),
                rate=float(f["rate"]),
                tier=classify(float(f["rate"])),
            )
            for f in self._conn.execute(consulta, parametros)
        ]

    def rate(self, species_id: str, kind: str, value: str) -> float | None:
        """Tasa de una opción concreta. `None` si no se ha visto nunca."""
        fila = self._conn.execute(
            "SELECT rate FROM usage_options WHERE species_id = ? AND kind = ? AND value = ?",
            (species_id, kind, value),
        ).fetchone()
        return None if fila is None else float(fila[0])

    def teammates(self, species_id: str, limit: int = 10) -> list[tuple[str, float]]:
        return [
            (str(f["teammate_id"]), float(f["rate"]))
            for f in self._conn.execute(
                "SELECT teammate_id, rate FROM usage_teammates WHERE species_id = ? "
                "ORDER BY rate DESC LIMIT ?",
                (species_id, limit),
            )
        ]

    def all_entries(self) -> Iterator[MetaEntry]:
        for fila in self._conn.execute(
            "SELECT species_id, name, rank, usage, raw_count FROM usage ORDER BY rank"
        ):
            yield MetaEntry(**dict(fila))
