"""Tests de los modelos de dominio."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from champions_coach.models import PokemonSet, Species, StatTable, Team

GARCHOMP = Species(
    id="garchomp",
    name="Garchomp",
    types=("dragon", "ground"),
    base_stats=StatTable.model_validate(
        {"hp": 108, "atk": 130, "def": 95, "spa": 80, "spd": 85, "spe": 102}
    ),
    abilities=("roughskin", "sandveil"),
)


def test_stattable_acepta_def_como_alias() -> None:
    tabla = StatTable.model_validate({"def": 95})
    assert tabla["def"] == 95
    assert tabla.def_ == 95


def test_stattable_se_indexa_por_todas_las_stats() -> None:
    tabla = GARCHOMP.base_stats
    assert [tabla[s] for s in ("hp", "atk", "def", "spa", "spd", "spe")] == [
        108,
        130,
        95,
        80,
        85,
        102,
    ]


def test_stattable_total() -> None:
    assert StatTable(hp=32, spe=32, atk=2).total == 66


def test_stattable_rechaza_negativos() -> None:
    with pytest.raises(ValidationError):
        StatTable(hp=-1)


def test_la_naturaleza_se_normaliza() -> None:
    assert PokemonSet(species="garchomp", nature="Adamant").nature == "adamant"
    assert PokemonSet(species="garchomp", nature="  JOLLY ").nature == "jolly"


def test_naturaleza_desconocida() -> None:
    with pytest.raises(ValidationError, match="Naturaleza desconocida"):
        PokemonSet(species="garchomp", nature="valiente")


def test_final_stats() -> None:
    set_ = PokemonSet(
        species="garchomp",
        nature="jolly",  # +spe, -spa
        sp=StatTable(spe=32, atk=32, hp=2),
    )
    stats = set_.final_stats(GARCHOMP)
    assert stats["hp"] == 108 + 75 + 2
    assert stats["atk"] == 130 + 20 + 32
    assert stats["spe"] == (102 + 20 + 32) * 11 // 10
    assert stats["spa"] == (80 + 20 + 0) * 9 // 10


def test_final_stats_rechaza_otra_especie() -> None:
    set_ = PokemonSet(species="dragonite")
    with pytest.raises(ValueError, match="no es la de este set"):
        set_.final_stats(GARCHOMP)


def test_un_equipo_ilegal_se_construye_igual() -> None:
    """RF-04: pasarse de SP no impide analizar el equipo; lo reporta `validate_team`."""
    pasado = PokemonSet(species="garchomp", sp=StatTable(hp=32, atk=32, spe=32))
    assert pasado.sp.total == 96 > 66
    assert Team(regulation="M-C", members=(pasado,))


def test_equipo_vacio_o_de_siete() -> None:
    with pytest.raises(ValidationError):
        Team(regulation="M-C", members=())
    with pytest.raises(ValidationError):
        Team(regulation="M-C", members=tuple(PokemonSet(species="garchomp") for _ in range(7)))


def test_mas_de_cuatro_movimientos() -> None:
    with pytest.raises(ValidationError):
        PokemonSet(
            species="garchomp",
            moves=("earthquake", "dragonclaw", "protect", "swordsdance", "rockslide"),
        )
