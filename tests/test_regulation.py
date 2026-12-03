"""Tests de la carga de regulaciones y de `config.toml` (RF-04, RNF-05)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from champions_coach.config import ConfigError, load_config
from champions_coach.regulation import (
    RegulationFileError,
    load_regulation,
    load_regulation_by_id,
)

RAIZ = Path(__file__).resolve().parents[1]


def test_se_carga_la_regulacion_del_repo() -> None:
    reg = load_regulation_by_id("M-C", RAIZ / "regulations")
    assert reg.id == "M-C"
    assert reg.level == 50
    assert reg.limits.sp_total_max == 66
    assert reg.limits.sp_stat_max == 32
    assert reg.valid_until == date(2026, 12, 2)


def test_la_lista_de_especies_sigue_sin_cargar() -> None:
    """Centinela: en cuanto se rellene el roster, hay que poner `loaded = true`.

    Si este test falla porque ya está cargada, bórralo. Mientras esté en rojo
    al revés (loaded true con entries vacío) es que alguien se ha confundido.
    """
    reg = load_regulation_by_id("M-C", RAIZ / "regulations")
    assert reg.species.loaded is False
    assert not reg.species.entries


def test_regulacion_que_no_existe() -> None:
    with pytest.raises(RegulationFileError, match="no encuentro la regulación"):
        load_regulation_by_id("Z-Z", RAIZ / "regulations")


def test_el_error_dice_cuales_hay() -> None:
    with pytest.raises(RegulationFileError, match="M-C"):
        load_regulation_by_id("Z-Z", RAIZ / "regulations")


def test_toml_invalido(tmp_path: Path) -> None:
    fichero = tmp_path / "X.toml"
    fichero.write_text("esto no es = = toml", encoding="utf-8")
    with pytest.raises(RegulationFileError, match="no es válido"):
        load_regulation(fichero)


def test_los_nombres_del_toml_se_normalizan(tmp_path: Path) -> None:
    fichero = tmp_path / "X.toml"
    fichero.write_text(
        'id = "X"\nname = "X"\n\n[species]\nmode = "banned"\nloaded = true\n'
        'entries = ["Flutter Mane", "Ho-Oh"]\n',
        encoding="utf-8",
    )
    reg = load_regulation(fichero)
    assert reg.species.entries == {"fluttermane", "hooh"}
    assert not reg.species.allows("fluttermane")
    assert reg.species.allows("garchomp")


def test_lista_blanca(tmp_path: Path) -> None:
    fichero = tmp_path / "X.toml"
    fichero.write_text(
        'id = "X"\nname = "X"\n\n[species]\nmode = "allowed"\nloaded = true\n'
        'entries = ["Garchomp"]\n',
        encoding="utf-8",
    )
    reg = load_regulation(fichero)
    assert reg.species.allows("garchomp")
    assert not reg.species.allows("fluttermane")


# --- config.toml ----------------------------------------------------------


def test_se_carga_el_config_del_repo() -> None:
    config = load_config(RAIZ / "config.toml")
    # Sin fijar cuál: cambiar de regulación es cambiar el config (RNF-05), y
    # un test que la clave aquí convierte eso en "cambiar config y tests".
    assert config.regulation
    assert (RAIZ / "regulations" / f"{config.regulation}.toml").is_file()
    assert config.regulations_path == RAIZ / "regulations"
    assert config.sqlite_path == RAIZ / "data/champions.sqlite"


def test_la_regulacion_activa_sale_del_config() -> None:
    """RF-04: la regulación activa se define en configuración, no en el código."""
    config = load_config(RAIZ / "config.toml")
    assert config.active_regulation().id == config.regulation


def test_config_que_no_existe(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no existe"):
        load_config(tmp_path / "config.toml")


def test_cambiar_de_regulacion_es_cambiar_el_config(tmp_path: Path) -> None:
    """RNF-05: una regulación nueva es un fichero nuevo, sin tocar código."""
    (tmp_path / "regulations").mkdir()
    (tmp_path / "regulations" / "N-A.toml").write_text(
        'id = "N-A"\nname = "Regulación N-A"\nlevel = 50\n\n[limits]\nsp_total_max = 70\n',
        encoding="utf-8",
    )
    (tmp_path / "config.toml").write_text(
        'regulation = "N-A"\nregulations_dir = "regulations"\n', encoding="utf-8"
    )
    reg = load_config(tmp_path / "config.toml").active_regulation()
    assert reg.id == "N-A"
    assert reg.limits.sp_total_max == 70
