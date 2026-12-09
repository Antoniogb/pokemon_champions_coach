"""Tests del `Dex` sobre SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from champions_coach.db import DatabaseError, SqliteDex
from champions_coach.dex import Dex
from tests.test_ingest import NOMBRES_ES, construir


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


# --- Idioma ---------------------------------------------------------------


def dex_bilingue(tmp_path: Path) -> SqliteDex:
    return SqliteDex(construir(tmp_path, nombres=NOMBRES_ES))


def test_display_names_en_espanol(tmp_path: Path) -> None:
    with dex_bilingue(tmp_path) as d:
        assert d.display_names("moves")["earthquake"] == "Earthquake"
        assert d.display_names("moves", "es")["earthquake"] == "Terremoto"
        assert d.display_names("items", "es")["lifeorb"] == "Vidasfera"
        assert d.display_names("abilities", "es")["intimidate"] == "Intimidacion"


def test_sin_traduccion_se_queda_el_ingles(tmp_path: Path) -> None:
    """Lo normal: de las 377 especies del roster no cambia ninguna."""
    with dex_bilingue(tmp_path) as d:
        # `fakeout` no está en los nombres de juguete.
        assert d.display_names("moves", "es")["fakeout"] == "Fakeout"
        assert d.display_names("species", "es")["incineroar"] == "Incineroar"


def test_una_especie_que_si_cambia(tmp_path: Path) -> None:
    with dex_bilingue(tmp_path) as d:
        assert d.display_names("species", "es")["garchomp"] == "Colmilargo"


def test_una_bd_sin_nombres_en_espanol_no_se_rompe(tmp_path: Path) -> None:
    """`name_es` entero a NULL: sale el inglés, que es lo correcto."""
    with dex(tmp_path) as d:
        assert d.display_names("moves", "es") == d.display_names("moves")


def test_resolve_name_en_los_dos_idiomas(tmp_path: Path) -> None:
    with dex_bilingue(tmp_path) as d:
        assert d.resolve_name("moves", "Terremoto") == "earthquake"
        assert d.resolve_name("moves", "Earthquake") == "earthquake"
        assert d.resolve_name("moves", "earthquake") == "earthquake"
        assert d.resolve_name("items", "Vidasfera") == "lifeorb"


def test_resolve_name_pasa_de_acentos_y_mayusculas(tmp_path: Path) -> None:
    """`to_id` quita los acentos, así que `Protección` y `proteccion` valen igual."""
    with dex_bilingue(tmp_path) as d:
        assert d.resolve_name("moves", "PROTECCIÓN") == "protect"
        assert d.resolve_name("moves", "proteccion") == "protect"


def test_resolve_name_de_algo_que_no_existe(tmp_path: Path) -> None:
    with dex_bilingue(tmp_path) as d:
        assert d.resolve_name("moves", "Rayo Tostador") is None
        assert d.resolve_name("moves", "") is None


def test_resolve_name_de_una_tabla_que_no_existe(tmp_path: Path) -> None:
    with dex_bilingue(tmp_path) as d, pytest.raises(DatabaseError, match="tabla desconocida"):
        d.resolve_name("pokemons", "Terremoto")


def test_resolve_species_entiende_el_espanol(tmp_path: Path) -> None:
    with dex_bilingue(tmp_path) as d:
        assert d.resolve_species("Colmilargo") == "garchomp"
        assert d.resolve_species("Garchomp") == "garchomp"


# --- Quién aprende qué ----------------------------------------------------


def test_learners(tmp_path: Path) -> None:
    with dex(tmp_path) as d:
        assert d.learners("splash") == ("incineroar",)
        assert set(d.learners("protect")) == {"garchomp", "incineroar"}


def test_learners_de_algo_que_no_aprende_nadie(tmp_path: Path) -> None:
    """Vacío, no un error: la pregunta es legítima y la respuesta es «nadie»."""
    with dex(tmp_path) as d:
        assert d.learners("inventado") == ()


def test_learners_pone_delante_lo_que_se_juega(tmp_path: Path) -> None:
    ruta = construir(tmp_path)
    with sqlite3.connect(ruta) as conexion:
        conexion.execute(
            "INSERT INTO usage (species_id, name, rank, usage, weight) "
            "VALUES ('incineroar', 'Incineroar', 1, 31.3, 1.0)"
        )
    with SqliteDex(ruta) as d:
        # Alfabéticamente iría primero Garchomp; manda el uso.
        assert d.learners("protect") == ("incineroar", "garchomp")
