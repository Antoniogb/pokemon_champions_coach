"""Naturalezas y su efecto sobre las stats.

Los identificadores van en inglés (RNF-11): son los que usa el paste de Showdown
y los datasets. La traducción al español es cosa de la capa de presentación.
"""

from __future__ import annotations

from typing import Final, Literal

Stat = Literal["hp", "atk", "def", "spa", "spd", "spe"]
"""Identificador de stat. `hp` nunca se ve afectada por la naturaleza."""

STATS: Final[tuple[Stat, ...]] = ("hp", "atk", "def", "spa", "spd", "spe")

AFFECTED_STATS: Final[tuple[Stat, ...]] = ("atk", "def", "spa", "spd", "spe")
"""Stats que la naturaleza puede subir o bajar."""

NATURES: Final[dict[str, tuple[Stat | None, Stat | None]]] = {
    # neutras
    "hardy": (None, None),
    "docile": (None, None),
    "serious": (None, None),
    "bashful": (None, None),
    "quirky": (None, None),
    # +atk
    "lonely": ("atk", "def"),
    "brave": ("atk", "spe"),
    "adamant": ("atk", "spa"),
    "naughty": ("atk", "spd"),
    # +def
    "bold": ("def", "atk"),
    "relaxed": ("def", "spe"),
    "impish": ("def", "spa"),
    "lax": ("def", "spd"),
    # +spa
    "modest": ("spa", "atk"),
    "mild": ("spa", "def"),
    "quiet": ("spa", "spe"),
    "rash": ("spa", "spd"),
    # +spd
    "calm": ("spd", "atk"),
    "gentle": ("spd", "def"),
    "sassy": ("spd", "spe"),
    "careful": ("spd", "spa"),
    # +spe
    "timid": ("spe", "atk"),
    "hasty": ("spe", "def"),
    "jolly": ("spe", "spa"),
    "naive": ("spe", "spd"),
}
"""naturaleza -> (stat que sube, stat que baja). `(None, None)` si es neutra."""


class UnknownNatureError(ValueError):
    """La naturaleza no existe."""

    def __init__(self, nature: str) -> None:
        super().__init__(f"Naturaleza desconocida: {nature!r}")
        self.nature = nature


def normalize(nature: str) -> str:
    """Normaliza el nombre de una naturaleza a su identificador interno.

    >>> normalize("Adamant")
    'adamant'
    """
    return nature.strip().lower()


def nature_modifier(nature: str, stat: Stat) -> int:
    """Devuelve +1, 0 o -1 según cómo afecta `nature` a `stat`.

    La naturaleza nunca afecta a los PS.

    >>> nature_modifier("adamant", "atk")
    1
    >>> nature_modifier("adamant", "spa")
    -1
    >>> nature_modifier("adamant", "spe")
    0
    >>> nature_modifier("hardy", "atk")
    0
    """
    key = normalize(nature)
    if key not in NATURES:
        raise UnknownNatureError(nature)
    if stat == "hp":
        return 0
    up, down = NATURES[key]
    if stat == up:
        return 1
    if stat == down:
        return -1
    return 0
