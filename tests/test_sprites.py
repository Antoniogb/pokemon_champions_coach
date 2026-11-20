"""Tests de los nombres de sprite (RF-23)."""

from __future__ import annotations

import pytest

from champions_coach.sprites import showdown_name, sprite_id, sprite_url


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("Garchomp", "Garchomp"),
        ("Charizard-Mega-Y", "Charizard-Mega-Y"),
        # El dataset nombra al revés que Smogon, y las especies que nadie
        # juega solo tienen el nombre del dataset.
        ("Mega Absol", "Absol-Mega"),
        ("Mega Charizard Y", "Charizard-Mega-Y"),
        ("Galarian Stunfisk", "Stunfisk-Galar"),
        ("Alolan Ninetales", "Ninetales-Alola"),
        ("Hisuian Arcanine", "Arcanine-Hisui"),
        ("Paldean Tauros", "Tauros-Paldea"),
    ],
)
def test_showdown_name(entrada: str, esperado: str) -> None:
    assert showdown_name(entrada) == esperado


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Garchomp", "garchomp"),
        ("Charizard-Mega-Y", "charizard-megay"),
        ("Mega Absol", "absol-mega"),
        ("Indeedee-F", "indeedee-f"),
        ("Ninetales-Alola", "ninetales-alola"),
        ("Flutter Mane", "fluttermane"),
        ("Mr. Mime", "mrmime"),
        ("Farfetch'd", "farfetchd"),
    ],
)
def test_sprite_id(nombre: str, esperado: str) -> None:
    """Comprobados contra el servidor de Showdown el 20-11-2026."""
    assert sprite_id(nombre) == esperado


def test_sprite_url() -> None:
    assert sprite_url("Garchomp").endswith("/gen5/garchomp.png")


def test_un_nombre_normal_no_se_toca() -> None:
    for nombre in ("Rillaboom", "Sneasler", "Incineroar"):
        assert showdown_name(nombre) == nombre
        assert sprite_id(nombre) == nombre.lower()
