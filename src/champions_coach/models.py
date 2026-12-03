"""Modelos de datos del dominio.

Estos modelos son **permisivos a propósito**: validan la forma (tipos, rangos
por stat, nº de miembros), no las reglas de la regulación. Un equipo con 70 SP
o con un movimiento que esa especie no aprende se construye sin problema y las
infracciones las reporta `validate_team` (RF-04), porque el caso normal de uso
es justo ese: estás montando el equipo y todavía no cuadra.
"""

from __future__ import annotations

from typing import ClassVar, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from champions_coach import sp as sp_mod
from champions_coach.natures import NATURES, STATS, Stat, normalize

TEAM_SIZE_MAX = 6

_FIELD_BY_STAT: Final[dict[Stat, str]] = {
    "hp": "hp",
    "atk": "atk",
    "def": "def_",
    "spa": "spa",
    "spd": "spd",
    "spe": "spe",
}


class StatTable(BaseModel):
    """Seis valores, uno por stat. Vale tanto para stats base como para SP.

    El campo de Defensa se llama `def_` en Python (porque `def` es palabra
    reservada) pero se serializa y se lee como `def`, que es lo que usan los
    datasets y el paste de Showdown.

    >>> StatTable(hp=108, atk=130)["atk"]
    130
    >>> StatTable.model_validate({"def": 95})["def"]
    95
    """

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    hp: int = Field(default=0, ge=0)
    atk: int = Field(default=0, ge=0)
    def_: int = Field(default=0, ge=0, alias="def")
    spa: int = Field(default=0, ge=0)
    spd: int = Field(default=0, ge=0)
    spe: int = Field(default=0, ge=0)

    def __getitem__(self, stat: Stat) -> int:
        valor: int = getattr(self, _FIELD_BY_STAT[stat])
        return valor

    @property
    def total(self) -> int:
        """Suma de las seis stats. En una tabla de SP, los puntos gastados.

        >>> StatTable(hp=32, spe=32, atk=2).total
        66
        """
        return self.hp + self.atk + self.def_ + self.spa + self.spd + self.spe


class Species(BaseModel):
    """Datos fijos de una especie, tal y como los sirve la BD local (RF-03)."""

    model_config = ConfigDict(frozen=True)

    id: str
    """Identificador estilo Showdown: `fluttermane`, `ironhands`."""

    name: str
    """Nombre para mostrar: `Flutter Mane`."""

    types: tuple[str, ...] = Field(min_length=1, max_length=2)
    base_stats: StatTable
    abilities: tuple[str, ...] = ()
    has_mega: bool = False

    required_item: str | None = None
    """El objeto sin el que esta forma no existe: la piedra, en las Megas."""

    mega_of: str | None = None
    """De qué forma sale esta Mega. `None` en todo lo que no sea una Mega.

    Con esto y `required_item` se sabe que Garchomp con Garchompita puede
    pasar a ser Mega Garchomp, que es lo que mira el botón de Mega.
    """


class Move(BaseModel):
    """Datos fijos de un movimiento, tal y como los sirve la BD local."""

    CATEGORY_NAMES_ES: ClassVar[dict[str, str]] = {
        "physical": "Físico",
        "special": "Especial",
        "status": "Estado",
    }
    """Para la interfaz (RNF-11). Las claves son las del `Literal` de abajo."""

    TARGET_NAMES_ES: ClassVar[dict[str, str]] = {
        "normal": "1 adyacente",
        "any": "1 cualquiera",
        "adjacentAlly": "tu compañero",
        "adjacentAllyOrSelf": "tú o tu compañero",
        "self": "tú",
        "allAdjacentFoes": "los 2 rivales",
        "allAdjacent": "todos menos tú",
        "all": "el campo",
        "allies": "los tuyos",
        "allySide": "tu lado",
        "allyTeam": "tu equipo",
        "foeSide": "el lado rival",
        "randomNormal": "uno al azar",
        "scripted": "quien te atacó",
    }
    """Los 14 valores de `target` que trae el dataset. En dobles importa:
    un movimiento que pega a los dos rivales no se juega igual que uno que
    pega a uno solo."""

    model_config = ConfigDict(frozen=True)

    id: str
    """Identificador estilo Showdown: `knockoff`, `icywind`."""

    name: str
    type: str
    category: Literal["physical", "special", "status"]
    power: int = Field(default=0, ge=0)

    target: str = ""
    """A quién apunta (`normal`, `allAdjacentFoes`...). En dobles decide si el
    movimiento reparte y pega x0.75, así que el cálculo de daño lo necesita."""

    @property
    def is_damaging(self) -> bool:
        """Un movimiento de estado no cuenta para la cobertura ofensiva.

        >>> Move(id="spore", name="Spore", type="grass", category="status").is_damaging
        False
        """
        return self.category != "status"


class PokemonSet(BaseModel):
    """Un miembro del equipo: la especie más todo lo que el jugador elige."""

    model_config = ConfigDict(populate_by_name=True)

    species: str
    """`Species.id` al que apunta este set."""

    nickname: str | None = None
    item: str | None = None
    ability: str | None = None
    nature: str = "serious"
    sp: StatTable = StatTable()
    moves: tuple[str, ...] = Field(default=(), max_length=4)
    level: int = Field(default=sp_mod.LEVEL, ge=1, le=100)
    gender: str | None = None

    @model_validator(mode="after")
    def _normalizar_naturaleza(self) -> Self:
        clave = normalize(self.nature)
        if clave not in NATURES:
            raise ValueError(f"Naturaleza desconocida: {self.nature!r}")
        self.nature = clave
        return self

    def final_stats(self, species: Species) -> StatTable:
        """Stats finales de este set a nivel 50 (RF-05).

        `species` se pasa aparte porque el set solo guarda el identificador:
        los datos de la especie viven en la BD, no en el equipo.
        """
        if species.id != self.species:
            raise ValueError(f"La especie {species.id!r} no es la de este set ({self.species!r})")
        valores = {
            stat: sp_mod.final_stat(species.base_stats[stat], self.sp[stat], stat, self.nature)
            for stat in STATS
        }
        return StatTable.model_validate(valores)


class Team(BaseModel):
    """Un equipo completo, ya parseado."""

    model_config = ConfigDict(populate_by_name=True)

    regulation: str
    """Identificador de la regulación con la que se analiza, p. ej. `M-C`."""

    members: tuple[PokemonSet, ...] = Field(min_length=1, max_length=TEAM_SIZE_MAX)

    def __len__(self) -> int:
        return len(self.members)
