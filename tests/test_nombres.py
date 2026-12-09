"""Tests de los nombres en español (`ingest/nombres.py`).

Lo que se comprueba aquí no es que PokéAPI diga la verdad —eso no se puede
comprobar desde un test— sino que el cruce se hace por donde tiene que
hacerse: por el **nombre inglés**, no por el identificador de PokéAPI.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from champions_coach.ingest.nombres import (
    LocalNombres,
    NombresError,
    NombresEs,
    descargar,
)

CSV_MOVIMIENTOS = """move_id,local_language_id,name
85,9,Thunderbolt
85,7,Rayo
85,5,Tonnerre
182,9,Protect
182,7,Protección
"""

CSV_HABILIDADES = """ability_id,local_language_id,name
22,9,Intimidate
22,7,Intimidación
"""

# El caso que obliga a cruzar por el nombre: PokeAPI guarda el puerro con el
# identificador `stick`, que es como se llamaba hasta la octava generacion.
# Showdown lo llama `leek`, del nombre de ahora. Por identificador no encaja.
CSV_OBJETOS = """item_id,local_language_id,name
236,9,Leek
236,7,Puerro
"""

CSV_NATURALEZAS = """nature_id,local_language_id,name
3,9,Adamant
3,7,Firme
"""

CSV_ESPECIES = """pokemon_species_id,local_language_id,name
6,9,Charizard
6,7,Charizard
984,9,Great Tusk
984,7,Colmilargo
"""

FICHEROS = {
    "move_names": CSV_MOVIMIENTOS,
    "ability_names": CSV_HABILIDADES,
    "item_names": CSV_OBJETOS,
    "nature_names": CSV_NATURALEZAS,
    "pokemon_species_names": CSV_ESPECIES,
}


def carpeta(raiz: Path, ficheros: dict[str, str] | None = None) -> Path:
    destino = raiz / "pokeapi"
    destino.mkdir(parents=True, exist_ok=True)
    for nombre, contenido in (ficheros or FICHEROS).items():
        (destino / f"{nombre}.csv").write_text(contenido, encoding="utf-8")
    return destino


def test_se_cruza_por_el_nombre_ingles(tmp_path: Path) -> None:
    """La clave es `to_id` del nombre inglés, no el identificador de PokéAPI."""
    nombres = descargar(LocalNombres(carpeta(tmp_path)))
    assert nombres.moves["thunderbolt"] == "Rayo"
    assert nombres.abilities["intimidate"] == "Intimidación"
    assert nombres.natures["adamant"] == "Firme"


def test_el_puerro(tmp_path: Path) -> None:
    """`Leek` encaja aunque PokéAPI lo siga llamando `stick` por dentro."""
    nombres = descargar(LocalNombres(carpeta(tmp_path)))
    assert nombres.items["leek"] == "Puerro"
    assert "stick" not in nombres.items


def test_los_demas_idiomas_se_tiran(tmp_path: Path) -> None:
    """El CSV trae nueve idiomas; aquí solo interesan dos."""
    nombres = descargar(LocalNombres(carpeta(tmp_path)))
    assert "Tonnerre" not in nombres.moves.values()


def test_una_especie_que_cambia_de_nombre(tmp_path: Path) -> None:
    nombres = descargar(LocalNombres(carpeta(tmp_path)))
    assert nombres.de_especie("Great Tusk", 984) == "Colmilargo"


def test_una_especie_que_no_cambia_devuelve_none(tmp_path: Path) -> None:
    """`None` y no el mismo nombre: quien llama guarda NULL y se ahorra la copia."""
    nombres = descargar(LocalNombres(carpeta(tmp_path)))
    assert nombres.de_especie("Charizard", 6) is None


def test_la_forma_se_conserva() -> None:
    """Solo se cambia el trozo que es el nombre de la especie."""
    nombres = NombresEs(species={984: "Colmilargo"}, species_en={984: "Great Tusk"})
    assert nombres.de_especie("Great Tusk-Something", 984) == "Colmilargo-Something"


def test_sin_numero_de_dex_no_hay_traduccion() -> None:
    nombres = NombresEs(species={984: "Colmilargo"}, species_en={984: "Great Tusk"})
    assert nombres.de_especie("Great Tusk", None) is None


def test_una_especie_desconocida_se_deja_como_esta() -> None:
    nombres = NombresEs(species={984: "Colmilargo"}, species_en={984: "Great Tusk"})
    assert nombres.de_especie("Incineroar", 727) is None


def test_si_falta_un_fichero_se_avisa(tmp_path: Path) -> None:
    sin_objetos = {k: v for k, v in FICHEROS.items() if k != "item_names"}
    with pytest.raises(NombresError, match="no se ha podido leer"):
        descargar(LocalNombres(carpeta(tmp_path, sin_objetos)))


def test_nombres_vacios_no_rompen_nada() -> None:
    """Sin nombres, `de_especie` calla y los diccionarios están vacíos."""
    vacio = NombresEs()
    assert vacio.moves == {}
    assert vacio.de_especie("Charizard", 6) is None
