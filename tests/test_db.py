"""Tests del `Dex` sobre SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from champions_coach.db import DatabaseError, SqliteDex
from champions_coach.dex import Dex
from tests.test_ingest import construir


def dex(tmp_path: Path) -> SqliteDex:
    return SqliteDex(construir(tmp_path))


def test_cumple_el_protocolo(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert isinstance(d, Dex)


def test_bd_que_no_existe(tmp_path: Path) -> None:
    with pytest.raises(DatabaseError, match="no existe la base de datos"):
        SqliteDex(tmp_path / "nope.sqlite")


def test_get_species(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        garchomp = d.get_species("garchomp")
        assert garchomp is not None
        assert garchomp.name == "Garchomp"
        assert garchomp.types == ("dragon", "ground")
        assert garchomp.base_stats["hp"] == 108
        assert garchomp.base_stats["spe"] == 120  # el override de r2
        assert garchomp.abilities == ("intimidate",)


def test_especie_que_no_esta(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert d.get_species("pikablu") is None
        assert not d.knows_species("pikablu")


def test_una_especie_ilegal_no_esta_en_la_bd(tmp_path: Path) -> None:
    """Pikachu era legal en r1 y deja de serlo en r2."""
    with dex(tmp_path) as d:
        assert not d.knows_species("pikachu")


def test_learns(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert d.learns("garchomp", "earthquake") is True
        assert d.learns("garchomp", "splash") is False  # se lo quitó r2


def test_learns_devuelve_none_si_no_conozco_la_especie(tmp_path: Path) -> None:
    """`None` es "no lo sé", que no es lo mismo que "no lo aprende"."""
    with dex(tmp_path) as d:
        assert d.learns("pikablu", "earthquake") is None


def test_get_move(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        terremoto = d.get_move("earthquake")
        assert terremoto is not None
        assert terremoto.type == "ground"
        assert terremoto.category == "physical"
        assert terremoto.power == 100
        assert terremoto.is_damaging

        protect = d.get_move("protect")
        assert protect is not None
        assert not protect.is_damaging


def test_movimiento_que_no_esta(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert d.get_move("inventado") is None


def test_all_species(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert [e.id for e in d.all_species()] == ["garchomp", "incineroar"]


def test_type_chart(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        chart = d.type_chart()
        assert "dragon" in chart
        assert chart["dragon"]["ice"] == 1.0


def test_meta(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        meta = d.meta()
        assert meta["regulation"] == "r2"
        assert meta["chain"] == "r1 -> r2"
        assert "built_at" in meta


def test_la_bd_se_abre_en_solo_lectura(tmp_path: Path) -> None:
    """RNF-08: en ejecución nadie escribe en la BD."""
    with dex(tmp_path) as d, pytest.raises(sqlite3.OperationalError, match="readonly"):
        d._conn.execute("DELETE FROM species")


def test_count(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert d.count("species") == 2
        with pytest.raises(DatabaseError, match="tabla desconocida"):
            d.count("robert'); DROP TABLE species;--")


def test_resolve_species(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert d.resolve_species("garchomp") == "garchomp"
        assert d.resolve_species("Garchomp") == "garchomp"
        assert d.resolve_species("  GARCHOMP ") == "garchomp"
        assert d.resolve_species("Mewtwo") is None
        assert d.resolve_species("") is None
