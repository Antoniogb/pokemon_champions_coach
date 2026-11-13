"""Tests de la tabla de tipos."""

from __future__ import annotations

import pytest

from champions_coach.typechart import (
    CHART,
    DEFENSIVE_ABILITIES,
    TYPE_NAMES_ES,
    TYPES,
    UnknownTypeError,
    effectiveness,
    resolve_type,
)

VALORES_VALIDOS = {0.0, 0.5, 1.0, 2.0}


# --- Coherencia de la tabla ----------------------------------------------


def test_estan_los_dieciocho_tipos() -> None:
    assert len(TYPES) == 18
    assert len(set(TYPES)) == 18


def test_la_tabla_cubre_todos_los_tipos() -> None:
    assert set(CHART) == set(TYPES)


def test_los_defensores_son_tipos_validos() -> None:
    for atacante, fila in CHART.items():
        for defensor in fila:
            assert defensor in TYPES, f"{atacante} -> {defensor}"


def test_solo_hay_multiplicadores_validos() -> None:
    for atacante, fila in CHART.items():
        for defensor, valor in fila.items():
            assert valor in VALORES_VALIDOS, f"{atacante} -> {defensor} = {valor}"


def test_no_se_guardan_los_neutros() -> None:
    """Lo que vale x1 no se escribe: si aparece, alguien ha metido ruido."""
    for fila in CHART.values():
        assert 1.0 not in fila.values()


def test_todos_los_tipos_tienen_nombre_en_espanol() -> None:
    assert set(TYPE_NAMES_ES) == set(TYPES)


def test_las_habilidades_apuntan_a_tipos_validos() -> None:
    for habilidad, efectos in DEFENSIVE_ABILITIES.items():
        for tipo in efectos:
            assert tipo in TYPES, f"{habilidad} -> {tipo}"


# --- Efectividad ----------------------------------------------------------


@pytest.mark.parametrize(
    ("atacante", "defensor", "esperado"),
    [
        ("ice", ("dragon", "ground"), 4.0),
        ("ice", ("dragon", "flying"), 4.0),
        ("fighting", ("normal",), 2.0),
        ("normal", ("fairy",), 1.0),
        ("normal", ("ghost",), 0.0),
        ("electric", ("ground",), 0.0),
        ("electric", ("dragon", "ground"), 0.0),
        ("dragon", ("fairy",), 0.0),
        ("poison", ("steel",), 0.0),
        ("psychic", ("dark",), 0.0),
        ("ground", ("flying",), 0.0),
        ("fighting", ("ghost",), 0.0),
        ("grass", ("water", "ground"), 4.0),
        ("fire", ("water", "rock"), 0.25),
        ("ground", ("electric", "water"), 2.0),
    ],
)
def test_efectividad(atacante: str, defensor: tuple[str, ...], esperado: float) -> None:
    assert effectiveness(atacante, defensor) == esperado


def test_tipo_desconocido() -> None:
    with pytest.raises(UnknownTypeError):
        effectiveness("luz", ("normal",))
    with pytest.raises(UnknownTypeError):
        effectiveness("normal", ("luz",))


# --- Habilidades ----------------------------------------------------------


def test_levitate_da_inmunidad_a_tierra() -> None:
    assert effectiveness("ground", ("electric", "water")) == 2.0
    assert effectiveness("ground", ("electric", "water"), ability="levitate") == 0.0


def test_thick_fat_reduce_fuego_y_hielo() -> None:
    assert effectiveness("ice", ("dragon", "ground"), ability="thickfat") == 2.0
    assert effectiveness("fire", ("grass",), ability="thickfat") == 1.0


def test_una_habilidad_que_no_toca_tipos_no_hace_nada() -> None:
    assert effectiveness("ice", ("dragon",), ability="roughskin") == 2.0


def test_habilidad_nula() -> None:
    assert effectiveness("ice", ("dragon",), ability=None) == 2.0


# --- Nombres en espanol (RNF-11) ------------------------------------------


def test_resolve_type_en_los_dos_idiomas() -> None:
    assert resolve_type("water") == "water"
    assert resolve_type("Agua") == "water"
    assert resolve_type("  ELÉCTRICO ") == "electric"
    assert resolve_type("Psíquico") == "psychic"
    assert resolve_type("Dragón") == "dragon"


def test_todos_los_nombres_en_espanol_resuelven() -> None:
    for identificador, nombre in TYPE_NAMES_ES.items():
        assert resolve_type(nombre) == identificador


def test_un_tipo_que_no_existe() -> None:
    assert resolve_type("luz") is None
    assert resolve_type("") is None
