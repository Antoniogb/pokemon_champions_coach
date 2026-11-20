"""Nombres de sprite de Showdown. Para la web (RF-23).

Es lo **único** que la aplicación pide a internet en ejecución, y solo son
imágenes: si no hay red, o si falta una, la página enseña el nombre y sigue
funcionando. Ningún dato sale de aquí.

> [!info] Por qué no basta con el identificador
> Los ficheros de Showdown se llaman `charizard-megay.png`, no
> `charizardmegay.png`. El nombre sale de partir el nombre para mostrar por
> el guion: base, guion, y el resto pegado.
>
> Y hay que normalizar antes, porque **el dataset y Smogon no nombran igual**:
> Smogon dice `Absol-Mega` y el dataset `Mega Absol`. Las especies que nadie
> juega solo tienen el nombre del dataset, así que sin esto se quedaban sin
> imagen justo las menos conocidas, que son las que más falta hacen ver.

> [!warning] Hay Megas que no tienen sprite, y no es un fallo
> Champions se inventa Megas que no existen en el juego principal
> (Raichu-Mega-X, Scrafty-Mega, Barbaracle-Mega…). Showdown no tiene arte
> para ellas. Medido el 20-11-2026: **12 de 345 especies** sin sprite, once
> de ellas Megas de Champions. La página las pinta con su nombre.
"""

from __future__ import annotations

from typing import Final

BASE_URL: Final = "https://play.pokemonshowdown.com/sprites/gen5"

PREFIJOS: Final[dict[str, str]] = {
    "mega": "Mega",
    "galarian": "Galar",
    "alolan": "Alola",
    "hisuian": "Hisui",
    "paldean": "Paldea",
}
"""Cómo llama el dataset a las formas -> cómo las llama Showdown."""


def showdown_name(name: str) -> str:
    """Normaliza un nombre del dataset al estilo de Showdown.

    >>> showdown_name("Mega Absol")
    'Absol-Mega'
    >>> showdown_name("Mega Charizard Y")
    'Charizard-Mega-Y'
    >>> showdown_name("Galarian Stunfisk")
    'Stunfisk-Galar'
    >>> showdown_name("Charizard-Mega-Y")
    'Charizard-Mega-Y'
    >>> showdown_name("Garchomp")
    'Garchomp'
    """
    partes = name.split()
    sufijo = PREFIJOS.get(partes[0].lower()) if partes else None
    if sufijo is None or len(partes) < 2:
        return name
    resto = " ".join(partes[1:])
    base, _, extra = resto.partition(" ")
    return f"{base}-{sufijo}-{extra}" if extra else f"{resto}-{sufijo}"


def sprite_id(name: str) -> str:
    """Nombre del fichero de sprite, sin extensión.

    >>> sprite_id("Charizard-Mega-Y")
    'charizard-megay'
    >>> sprite_id("Mega Absol")
    'absol-mega'
    >>> sprite_id("Indeedee-F")
    'indeedee-f'
    >>> sprite_id("Flutter Mane")
    'fluttermane'
    >>> sprite_id("Mr. Mime")
    'mrmime'
    """
    base, _, resto = showdown_name(name).partition("-")
    limpio = _solo_alfanumerico(base)
    if not resto:
        return limpio
    return f"{limpio}-{_solo_alfanumerico(resto)}"


def sprite_url(name: str) -> str:
    """URL del sprite. La página se cae al nombre si da 404.

    >>> sprite_url("Garchomp")
    'https://play.pokemonshowdown.com/sprites/gen5/garchomp.png'
    """
    return f"{BASE_URL}/{sprite_id(name)}.png"


def _solo_alfanumerico(texto: str) -> str:
    return "".join(c for c in texto.lower() if c.isalnum())
