"""Normalización de nombres a identificadores estilo Showdown (RF-01, RF-03).

Un identificador es el nombre en minúsculas sin nada que no sea letra o
número. Es lo que usan los datasets, así que es la clave con la que se busca
en la BD y con la que se comparan dos nombres escritos de distinta manera.
"""

from __future__ import annotations

import unicodedata


def to_id(name: str) -> str:
    """Convierte un nombre a su identificador.

    Quita espacios, guiones, apóstrofos, puntos y acentos. Los acentos se
    quitan porque el usuario puede escribir en español (RNF-11) y porque
    algunos nombres los llevan de serie.

    >>> to_id("Flutter Mane")
    'fluttermane'
    >>> to_id("Farfetch'd")
    'farfetchd'
    >>> to_id("Ho-Oh")
    'hooh'
    >>> to_id("Charizard-Mega-X")
    'charizardmegax'
    >>> to_id("  CHOICE   SPECS  ")
    'choicespecs'
    >>> to_id("Pokémon")
    'pokemon'
    """
    sin_acentos = unicodedata.normalize("NFKD", name)
    return "".join(c for c in sin_acentos.lower() if c.isascii() and c.isalnum())
