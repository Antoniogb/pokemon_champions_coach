"""Stat Points (SP) y cálculo de stats finales. Implementa RF-05.

En Pokémon Champions no hay EVs: hay **Stat Points**, con un máximo de
`SP_TOTAL_MAX` repartidos y `SP_STAT_MAX` en una sola stat. Internamente se
convierten a EVs para poder reutilizar la fórmula estándar de la saga (y, más
adelante, para hablar con `@smogon/calc`, que espera EVs — ver RF-18).

Todo el módulo es **Python puro y determinista**: ni red, ni estado, ni LLM.

Por qué la conversión es 4 y luego 8
------------------------------------
A nivel 50 la fórmula se reduce a `(2*base + 31 + ev//4) // 2`. Con
`sp_to_ev` eso da exactamente `base + 15 + sp`, es decir **cada SP sube la
stat en 1 justo**, sin saltos ni mesetas y sin depender de la base. Esa es la
identidad que comprueba `test_sp.py::test_cada_sp_sube_exactamente_uno`.

Nota sobre los límites
----------------------
Aquí se valida que **una** stat esté en el rango 0..32, porque fuera de ese
rango la conversión a EV no tiene sentido. El tope de 66 SP en total **no** se
comprueba aquí: eso es legalidad (RF-04), y un equipo ilegal debe poder
analizarse igual.
"""

from __future__ import annotations

from typing import Final

from champions_coach.natures import Stat, nature_modifier

LEVEL: Final = 50
"""Champions juega siempre a nivel 50."""

IV: Final = 31
"""Todos los Pokémon tienen IVs perfectos en Champions."""

SP_TOTAL_MAX: Final = 66
"""SP repartibles en total entre las seis stats."""

SP_STAT_MAX: Final = 32
"""SP máximos en una sola stat."""

EV_STAT_MAX: Final = 252
"""EVs máximos por stat en la saga principal. `SP_STAT_MAX` SP equivalen a esto."""


class InvalidStatPointsError(ValueError):
    """Los SP de una stat están fuera del rango 0..`SP_STAT_MAX`."""

    def __init__(self, sp: int) -> None:
        super().__init__(f"SP fuera de rango (0..{SP_STAT_MAX}): {sp}")
        self.sp = sp


def sp_to_ev(sp: int) -> int:
    """Convierte los SP de una stat a su equivalente en EVs.

    El primer punto cuesta 4 EVs y cada punto siguiente 8, que es justo lo que
    hace falta para subir la stat de 1 en 1 a nivel 50.

    >>> sp_to_ev(0)
    0
    >>> sp_to_ev(1)
    4
    >>> sp_to_ev(2)
    12
    >>> sp_to_ev(32)
    252
    """
    if not 0 <= sp <= SP_STAT_MAX:
        raise InvalidStatPointsError(sp)
    if sp == 0:
        return 0
    return 4 + 8 * (sp - 1)


def ev_to_sp(ev: int) -> int:
    """Convierte los EVs de una stat a SP, redondeando **hacia abajo**.

    Sirve para importar pastes de Showdown escritos con EVs (RF-01). La
    conversión es exacta para los valores que produce `sp_to_ev` y con pérdida
    para el resto: se redondea a la baja para no inflar nunca la stat.

    >>> ev_to_sp(0)
    0
    >>> ev_to_sp(4)
    1
    >>> ev_to_sp(11)       # 11 EVs no llegan al segundo punto
    1
    >>> ev_to_sp(12)
    2
    >>> ev_to_sp(252)
    32
    """
    if ev < 0:
        raise ValueError(f"EVs negativos: {ev}")
    if ev < 4:
        return 0
    return min(SP_STAT_MAX, (ev - 4) // 8 + 1)


def _core(base: int, ev: int) -> int:
    """Parte común de la fórmula de stats, antes de PS o naturaleza."""
    return (2 * base + IV + ev // 4) * LEVEL // 100


def hp_stat(base: int, sp: int) -> int:
    """PS finales a nivel 50.

    >>> hp_stat(108, 0)
    183
    >>> hp_stat(108, 32)
    215
    """
    return _core(base, sp_to_ev(sp)) + LEVEL + 10


def other_stat(base: int, sp: int, nature_mod: int) -> int:
    """Stat distinta de PS a nivel 50.

    `nature_mod` es +1, 0 o -1 (ver `natures.nature_modifier`).

    La naturaleza se aplica con **aritmética entera** (`* 11 // 10`,
    `* 9 // 10`) en lugar de multiplicar por 1.1 o 0.9 en coma flotante: el
    resultado es el mismo pero no depende de cómo redondee el float, que es
    justo el tipo de detalle que luego cuesta horas cuadrar contra el juego.

    >>> other_stat(130, 0, 0)
    150
    >>> other_stat(130, 0, 1)
    165
    >>> other_stat(130, 0, -1)
    135
    """
    value = _core(base, sp_to_ev(sp)) + 5
    if nature_mod > 0:
        return value * 11 // 10
    if nature_mod < 0:
        return value * 9 // 10
    return value


def final_stat(base: int, sp: int, stat: Stat, nature: str) -> int:
    """Stat final a nivel 50, eligiendo la fórmula según sea PS o no.

    >>> final_stat(108, 0, "hp", "adamant")
    183
    >>> final_stat(130, 0, "atk", "adamant")
    165
    >>> final_stat(130, 0, "spa", "adamant")
    135
    """
    if stat == "hp":
        return hp_stat(base, sp)
    return other_stat(base, sp, nature_modifier(nature, stat))
