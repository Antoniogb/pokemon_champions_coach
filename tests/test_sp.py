"""Tests de la conversión SP↔EV y del cálculo de stats (RF-05)."""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from champions_coach.sp import (
    EV_STAT_MAX,
    SP_STAT_MAX,
    SP_TOTAL_MAX,
    InvalidStatPointsError,
    ev_to_sp,
    final_stat,
    hp_stat,
    other_stat,
    sp_to_ev,
)

# --- SP -> EV -------------------------------------------------------------


@pytest.mark.parametrize(
    ("sp", "ev"),
    [(0, 0), (1, 4), (2, 12), (3, 20), (31, 244), (32, EV_STAT_MAX)],
)
def test_sp_to_ev(sp: int, ev: int) -> None:
    assert sp_to_ev(sp) == ev


@pytest.mark.parametrize("sp", [-1, SP_STAT_MAX + 1, 100])
def test_sp_to_ev_rechaza_fuera_de_rango(sp: int) -> None:
    with pytest.raises(InvalidStatPointsError):
        sp_to_ev(sp)


def test_el_maximo_por_stat_son_252_ev() -> None:
    """32 SP tienen que dar exactamente el tope de EVs de la saga."""
    assert sp_to_ev(SP_STAT_MAX) == EV_STAT_MAX


# --- EV -> SP -------------------------------------------------------------


@pytest.mark.parametrize(
    ("ev", "sp"),
    [
        (0, 0),
        (3, 0),  # no llega ni al primer punto
        (4, 1),
        (11, 1),  # sobran 7 EVs, no dan para el segundo punto
        (12, 2),
        (252, 32),
        (255, 32),  # pastes con 255 EVs: se recorta, no se desborda
    ],
)
def test_ev_to_sp(ev: int, sp: int) -> None:
    assert ev_to_sp(ev) == sp


def test_ev_to_sp_rechaza_negativos() -> None:
    with pytest.raises(ValueError, match="negativos"):
        ev_to_sp(-1)


def test_ida_y_vuelta_sp_ev_sp() -> None:
    """Todo SP válido sobrevive a la conversión a EV y vuelta."""
    for sp in range(SP_STAT_MAX + 1):
        assert ev_to_sp(sp_to_ev(sp)) == sp


def test_ev_to_sp_nunca_infla_la_stat() -> None:
    """Redondear a la baja: los EVs que devuelve la vuelta nunca superan a los de entrada."""
    for ev in range(EV_STAT_MAX + 1):
        assert sp_to_ev(ev_to_sp(ev)) <= ev


# --- Stats finales --------------------------------------------------------


@pytest.mark.parametrize("base", [1, 50, 75, 100, 108, 133, 255])
def test_cada_sp_sube_exactamente_uno(base: int) -> None:
    """La propiedad que justifica la conversión 4/8 (ver el docstring de `sp.py`).

    Con naturaleza neutra, un SP más es siempre +1 de stat: ni mesetas ni
    saltos de 2, y da igual la base.
    """
    for sp in range(SP_STAT_MAX):
        assert hp_stat(base, sp + 1) == hp_stat(base, sp) + 1
        assert other_stat(base, sp + 1, 0) == other_stat(base, sp, 0) + 1


@pytest.mark.parametrize("base", [1, 50, 108, 255])
def test_forma_cerrada(base: int) -> None:
    """A nivel 50 con IV 31 la fórmula se reduce a `base + constante + sp`."""
    for sp in range(SP_STAT_MAX + 1):
        assert hp_stat(base, sp) == base + 75 + sp
        assert other_stat(base, sp, 0) == base + 20 + sp


@pytest.mark.parametrize(
    ("base", "sp", "esperado"),
    [
        (108, 0, 183),
        (108, 32, 215),
        (55, 0, 130),
    ],
)
def test_ps(base: int, sp: int, esperado: int) -> None:
    assert hp_stat(base, sp) == esperado


def test_la_naturaleza_no_afecta_a_los_ps() -> None:
    assert final_stat(108, 0, "hp", "adamant") == final_stat(108, 0, "hp", "modest")


@pytest.mark.parametrize(
    ("mod", "esperado"),
    [(0, 150), (1, 165), (-1, 135)],
)
def test_naturaleza_sobre_stat_normal(mod: int, esperado: int) -> None:
    assert other_stat(130, 0, mod) == esperado


def test_naturaleza_coincide_con_la_racional_exacta() -> None:
    """El ±10 % coincide con el suelo del racional exacto, para toda base y todo SP.

    `Fraction` es una referencia independiente de la implementación: si algún
    día alguien cambia `* 11 // 10` por `* 1.1`, este test lo caza.
    """
    for base in range(1, 256, 7):
        for sp in (0, 1, 17, SP_STAT_MAX):
            neutra = other_stat(base, sp, 0)
            assert other_stat(base, sp, 1) == math.floor(Fraction(neutra) * Fraction(11, 10))
            assert other_stat(base, sp, -1) == math.floor(Fraction(neutra) * Fraction(9, 10))


def test_final_stat_usa_la_naturaleza_correcta() -> None:
    assert final_stat(130, 0, "atk", "adamant") == 165  # adamant sube atk
    assert final_stat(130, 0, "spa", "adamant") == 135  # y baja spa
    assert final_stat(130, 0, "spe", "adamant") == 150  # el resto, intacto


# --- Límites de Champions -------------------------------------------------


def test_un_reparto_maximo_cabe_en_el_total() -> None:
    """Dos stats al máximo más resto: comprueba que 32 y 66 son coherentes."""
    assert SP_STAT_MAX * 2 < SP_TOTAL_MAX
    assert SP_TOTAL_MAX - SP_STAT_MAX * 2 == 2
