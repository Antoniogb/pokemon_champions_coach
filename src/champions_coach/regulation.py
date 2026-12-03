"""La regulación vigente, cargada desde un fichero TOML. Parte de RF-04.

Cambiar de regulación tiene que ser **añadir un fichero**, no tocar código
(RNF-05). Por eso aquí no hay ni una sola lista de Pokémon: todas viven en
`regulations/<id>.toml`.

Las listas de especies y objetos llevan un `loaded`. Mientras sea `false`
significa "este fichero todavía no tiene los datos reales", y `validate_team`
lo dirá en vez de dar el equipo por bueno. Es la diferencia entre *"no hay
infracciones"* y *"no lo he comprobado"*, que es justo lo que no debe
confundirse (RNF-02).
"""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from champions_coach.ids import to_id


class RegulationFileError(ValueError):
    """El fichero de regulación no existe o no se puede interpretar."""


class Limits(BaseModel):
    """Topes numéricos de la regulación."""

    model_config = ConfigDict(frozen=True)

    team_size_min: int = Field(default=1, ge=1)
    team_size_max: int = Field(default=6, ge=1)
    sp_total_max: int = Field(default=66, ge=0)
    sp_stat_max: int = Field(default=32, ge=0)
    moves_min: int = Field(default=1, ge=0, le=4)
    moves_max: int = Field(default=4, ge=1, le=4)


class Clauses(BaseModel):
    """Cláusulas de equipo."""

    model_config = ConfigDict(frozen=True)

    species: bool = True
    """Species Clause: no se puede repetir especie."""

    item: bool = True
    """Item Clause: no se puede repetir objeto."""


class SpeciesPolicy(BaseModel):
    """Qué especies se pueden usar."""

    model_config = ConfigDict(frozen=True)

    mode: Literal["allowed", "banned"] = "allowed"
    """`allowed`: `entries` es la lista blanca. `banned`: es la lista negra."""

    loaded: bool = False
    """`False` mientras `entries` no tenga los datos reales."""

    entries: frozenset[str] = frozenset()

    def allows(self, species_id: str) -> bool:
        """¿Permite esta especie? Solo tiene sentido preguntarlo si `loaded`."""
        if self.mode == "allowed":
            return species_id in self.entries
        return species_id not in self.entries


class ItemPolicy(BaseModel):
    """Objetos prohibidos, si los hay."""

    model_config = ConfigDict(frozen=True)

    loaded: bool = False
    banned: frozenset[str] = frozenset()


class Regulation(BaseModel):
    """Una regulación completa."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str

    previous: str | None = None
    """La regulación de la que cuelga esta, si cuelga de alguna.

    No se usa para jugar: se usa para la ingesta. Una regulación nueva entra
    en vigor en el juego **antes** de que el repo de datos publique su delta,
    y durante esos días el `pull` necesita saber con qué roster construir
    mientras tanto. Sin esto fallaría, y el sitio se quedaría sin desplegar.
    """

    valid_until: date | None = None
    level: int = Field(default=50, ge=1, le=100)
    limits: Limits = Limits()
    clauses: Clauses = Clauses()
    species: SpeciesPolicy = SpeciesPolicy()
    items: ItemPolicy = ItemPolicy()

    def expired_on(self, today: date) -> bool:
        """¿Ha caducado la regulación a fecha `today`?

        >>> from datetime import date
        >>> reg = Regulation(id="M-C", name="M-C", valid_until=date(2026, 12, 2))
        >>> reg.expired_on(date(2026, 12, 2)), reg.expired_on(date(2026, 12, 3))
        (False, True)
        """
        return self.valid_until is not None and today > self.valid_until


def _normalize_ids(crudo: object) -> frozenset[str]:
    if not isinstance(crudo, list):
        raise RegulationFileError(f"esperaba una lista de nombres, no {type(crudo).__name__}")
    return frozenset(to_id(str(elemento)) for elemento in crudo)


def load_regulation(path: Path) -> Regulation:
    """Carga una regulación desde su fichero TOML.

    Los nombres de especies y objetos se normalizan a identificadores
    (`ids.to_id`), así que en el TOML se pueden escribir como se lean mejor.
    """
    try:
        datos = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RegulationFileError(f"no existe el fichero de regulación: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise RegulationFileError(f"el TOML de {path.name} no es válido: {exc}") from exc

    if "species" in datos and "entries" in datos["species"]:
        datos["species"]["entries"] = _normalize_ids(datos["species"]["entries"])
    if "items" in datos and "banned" in datos["items"]:
        datos["items"]["banned"] = _normalize_ids(datos["items"]["banned"])

    try:
        return Regulation.model_validate(datos)
    except ValueError as exc:
        raise RegulationFileError(f"{path.name}: {exc}") from exc


def load_regulation_by_id(regulation_id: str, directory: Path) -> Regulation:
    """Carga `<directory>/<regulation_id>.toml`."""
    path = directory / f"{regulation_id}.toml"
    if not path.is_file():
        disponibles = sorted(p.stem for p in directory.glob("*.toml"))
        raise RegulationFileError(
            f"no encuentro la regulación {regulation_id!r} en {directory}. "
            f"Disponibles: {', '.join(disponibles) or 'ninguna'}"
        )
    return load_regulation(path)
