"""Tests del verificador de respuestas (RNF-02).

El prompt le pide al modelo que no invente. Esto comprueba si lo ha hecho.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from champions_coach.db import SqliteDex
from champions_coach.verify import find_impossible, find_invented, warning_text

DB = Path(__file__).resolve().parents[1] / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)


@pytest.fixture
def dex() -> Iterator[SqliteDex]:
    with SqliteDex(DB) as d:
        yield d


def test_caza_lo_que_invento_el_modelo(dex: SqliteDex) -> None:
    """La respuesta real de qwen3:8b que destapó el problema.

    Nueve recomendaciones: siete especies que no son legales en M-C y dos
    habilidades que esos Pokémon no tienen.
    """
    respuesta = (
        "Añadir un Pokémon que pueda usar Fake Out, como **Porygon2** "
        "(con la habilidad **Shadow Tag**) o **Machoke** (con **Tough Claws**)."
    )
    inventado = find_invented(respuesta, dex)
    assert "Porygon2" in inventado
    assert "Machoke" in inventado
    # Shadow Tag y Tough Claws SI existen en M-C: lo que no existe es tenerlas
    # esos Pokemon. De eso se encarga `find_impossible`.
    assert "Shadow Tag" not in inventado


def test_no_se_queja_de_lo_que_si_existe(dex: SqliteDex) -> None:
    respuesta = (
        "Puedes meter **Incineroar** con **Intimidate**, o **Pelipper** con "
        "**Drizzle**. También **Rillaboom** lleva **Fake Out**."
    )
    assert find_invented(respuesta, dex) == ()


def test_ignora_las_palabras_de_estructura(dex: SqliteDex) -> None:
    """El modelo pone en negrita "Falta", "Sugerencia"... y no son nombres."""
    respuesta = (
        "### 1. **Fake Out**\n- **Falta**: no hay nadie.\n"
        "- **Sugerencia**: mira el **Clima**.\n**Conclusión**: ánimo."
    )
    assert find_invented(respuesta, dex) == ()


def test_lo_que_estaba_en_el_contexto_se_da_por_bueno(dex: SqliteDex) -> None:
    """Un nombre raro que le dimos nosotros no es cosa suya."""
    respuesta = "Te recomiendo **Charizard-Mega-Y**, del listado."
    contexto = "CANDIDATOS: Charizard-Mega-Y 21.6%"
    assert find_invented(respuesta, dex, contexto) == ()


def test_el_texto_plano_se_le_escapa(dex: SqliteDex) -> None:
    """Limitación conocida: solo mira lo que va en negrita."""
    assert find_invented("Prueba con Porygon2, va muy bien.", dex) == ()


def test_las_palabras_cortas_o_en_minuscula_no_cuentan(dex: SqliteDex) -> None:
    assert find_invented("**no** **si** **vale** **y**", dex) == ()


def test_el_aviso_dice_que_no_se_fie() -> None:
    aviso = warning_text(("Porygon2", "Machoke"))
    assert "Porygon2" in aviso
    assert "No existe en esta regulación" in aviso
    assert "No te fíes" in aviso


def test_sin_inventos_no_hay_aviso() -> None:
    assert warning_text(()) == ""


# --- Combinaciones imposibles ---------------------------------------------


def test_caza_una_habilidad_que_ese_pokemon_no_tiene(dex: SqliteDex) -> None:
    """Scizor existe e Intimidate existe. Scizor con Intimidate, no."""
    problemas = find_impossible("Mete **Scizor** (con **Intimidate**).", dex)
    assert any("Scizor" in p and "Intimidate" in p for p in problemas)


def test_caza_un_movimiento_que_ese_pokemon_no_aprende(dex: SqliteDex) -> None:
    problemas = find_impossible("**Garchomp** puede usar **Moonblast**.", dex)
    assert any("Garchomp" in p and "Moonblast" in p for p in problemas)


def test_no_se_queja_de_una_combinacion_correcta(dex: SqliteDex) -> None:
    assert find_impossible("**Incineroar** con **Intimidate** y **Fake Out**.", dex) == ()


def test_no_atribuye_lo_de_un_pokemon_al_siguiente(dex: SqliteDex) -> None:
    """Al nombrar otro Pokemon se corta la ventana."""
    texto = "**Incineroar** con **Intimidate**. **Garchomp** con **Earthquake**."
    assert find_impossible(texto, dex) == ()


def test_el_aviso_junta_las_dos_cosas() -> None:
    aviso = warning_text(("Porygon2",), ("Scizor no tiene la habilidad Intimidate",))
    assert "Porygon2" in aviso
    assert "Scizor" in aviso


def test_la_ventana_se_corta_tambien_en_un_pokemon_inventado(dex: SqliteDex) -> None:
    """Sin esto salia "Scizor no tiene la habilidad Damp", que Scizor no dijo."""
    texto = "**Scizor** (con **Intimidate**) o **Gastrodon** (con **Damp**)."
    problemas = find_impossible(texto, dex)
    assert any("Scizor" in p and "Intimidate" in p for p in problemas)
    assert not any("Damp" in p for p in problemas)
