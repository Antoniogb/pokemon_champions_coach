"""Los nombres en español, de PokéAPI.

El dataset de Champions y el mod de Showdown vienen en inglés y solo en
inglés: `Thunderbolt`, `Huge Power`, `Choice Specs`. Quien juega en español
dice Rayo, Potencia y Gafas Elección, así que la app necesita una segunda
lista de nombres para las mismas cosas.

La fuente son los CSV del repositorio de PokéAPI, que son ficheros estáticos
en `raw.githubusercontent.com` igual que los del dataset: ni API, ni claves,
ni límites de peticiones. Nueve GET.

> [!note] Por qué la clave es el **nombre inglés** y no el identificador
> PokéAPI arrastra identificadores viejos: el objeto que hoy se llama `Leek`
> sigue siendo `stick` por dentro, porque se llamó Stick hasta la octava
> generación. Showdown construye sus identificadores del nombre actual, así
> que `leek` nunca encontraría a `stick`. Cruzando por el nombre inglés
> —que es lo que las dos partes sí comparten— encajan los 520 movimientos,
> las 226 habilidades, las 25 naturalezas y los 140 objetos legales, sin un
> solo parche escrito a mano.

Las especies van aparte, por número de Pokédex: el nombre que enseña la app
no es el de la especie sino el de la **forma** (`Mega Charizard Y`), y eso no
está en PokéAPI. Lo que se hace es cambiar el trozo que sí se sabe traducir
—el nombre de la especie— y dejar la forma como está. Hoy no mueve ni una de
las 377 del roster de M-D, porque las paradoja (las únicas con nombre propio
distinto en español: Great Tusk es Colmilargo) no entran en Champions. Se
hace genérico igual, para la regulación que las meta.
"""

from __future__ import annotations

import csv
import io
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Protocol

from champions_coach.ids import to_id

REPO: Final = "PokeAPI/pokeapi"
BRANCH: Final = "master"
BASE_URL: Final = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/data/v2/csv"

USER_AGENT: Final = "champions-coach/0.1 (ingesta personal)"
TIMEOUT: Final = 30.0

ES: Final = "7"
"""`local_language_id` del español en PokéAPI."""

EN: Final = "9"
"""`local_language_id` del inglés. Es la clave con la que se cruza."""

FICHEROS: Final[tuple[str, ...]] = (
    "move_names",
    "ability_names",
    "item_names",
    "nature_names",
    "pokemon_species_names",
)

COLUMNAS: Final[dict[str, str]] = {
    "move_names": "move_id",
    "ability_names": "ability_id",
    "item_names": "item_id",
    "nature_names": "nature_id",
    "pokemon_species_names": "pokemon_species_id",
}


class NombresError(RuntimeError):
    """No se han podido traer los nombres en español.

    No corta la ingesta: una BD sin nombres en español funciona, solo que la
    app se queda en inglés. Quien llama decide, y `pull` lo deja dicho en el
    resumen en vez de tirar el `pull` entero por una caída de PokéAPI.
    """


class FuenteNombres(Protocol):
    """De dónde se leen los CSV."""

    def fetch_csv(self, nombre: str) -> str:
        """El contenido del CSV `nombre` (sin extensión)."""
        ...

    def describe(self) -> str:
        """Una línea para el `meta` de la BD."""
        ...


@dataclass(frozen=True, slots=True)
class HttpNombres:
    """Descarga de `raw.githubusercontent.com`."""

    base_url: str = BASE_URL

    def fetch_csv(self, nombre: str) -> str:
        url = f"{self.base_url}/{nombre}.csv"
        peticion = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
                datos: bytes = respuesta.read()
        except urllib.error.HTTPError as exc:
            raise NombresError(f"{url} respondió {exc.code} {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise NombresError(f"no se ha podido descargar {url}: {exc}") from exc
        return datos.decode("utf-8")

    def describe(self) -> str:
        return self.base_url


@dataclass(frozen=True, slots=True)
class LocalNombres:
    """Lee los CSV de una carpeta. Para los tests y para repetir sin descargar."""

    directorio: Path

    def fetch_csv(self, nombre: str) -> str:
        ruta = self.directorio / f"{nombre}.csv"
        try:
            return ruta.read_text(encoding="utf-8")
        except OSError as exc:
            raise NombresError(f"no se ha podido leer {ruta}: {exc}") from exc

    def describe(self) -> str:
        return str(self.directorio)


@dataclass(frozen=True, slots=True)
class NombresEs:
    """Nombre en español de cada cosa, listo para cruzar con el dataset.

    Las cuatro primeras van por identificador al estilo Showdown (`to_id` del
    nombre inglés). Las especies van por número de Pokédex, y además se
    guarda el nombre inglés para poder sustituirlo dentro del nombre de la
    forma.
    """

    moves: dict[str, str] = field(default_factory=dict)
    abilities: dict[str, str] = field(default_factory=dict)
    items: dict[str, str] = field(default_factory=dict)
    natures: dict[str, str] = field(default_factory=dict)
    species: dict[int, str] = field(default_factory=dict)
    species_en: dict[int, str] = field(default_factory=dict)
    fuente: str = ""

    def de_especie(self, nombre: str, dex_number: int | None) -> str | None:
        """El nombre de una especie en español, conservando la forma.

        `nombre` es lo que enseña la app, que puede traer la forma pegada
        (`Mega Charizard Y`, `Hisuian Arcanine`, `Charizard-Mega-Y`). Se
        cambia dentro solo el nombre de la especie; lo demás se queda.
        Devuelve `None` cuando no hay nada que cambiar, para que quien
        llama sepa que puede dejar el nombre inglés tal cual.
        """
        if dex_number is None:
            return None
        es = self.species.get(dex_number)
        en = self.species_en.get(dex_number)
        if not es or not en or es == en or en not in nombre:
            return None
        return nombre.replace(en, es)


def _pares(crudo: str, columna: str) -> tuple[dict[str, str], dict[str, str]]:
    """(inglés, español) por id de PokéAPI, de un CSV de nombres."""
    en: dict[str, str] = {}
    es: dict[str, str] = {}
    for fila in csv.DictReader(io.StringIO(crudo)):
        idioma = fila.get("local_language_id")
        destino = en if idioma == EN else es if idioma == ES else None
        if destino is None:
            continue
        clave = fila.get(columna)
        nombre = fila.get("name")
        if clave and nombre:
            destino[clave] = nombre
    return en, es


def _por_nombre_ingles(crudo: str, columna: str) -> dict[str, str]:
    """identificador al estilo Showdown -> nombre en español."""
    en, es = _pares(crudo, columna)
    return {to_id(nombre): es[clave] for clave, nombre in en.items() if clave in es}


def descargar(fuente: FuenteNombres | None = None) -> NombresEs:
    """Trae los nombres en español. Lanza `NombresError` si la fuente falla."""
    origen = fuente if fuente is not None else HttpNombres()
    crudos = {nombre: origen.fetch_csv(nombre) for nombre in FICHEROS}

    especies_en, especies_es = _pares(
        crudos["pokemon_species_names"], COLUMNAS["pokemon_species_names"]
    )

    def dex(mapa: dict[str, str]) -> dict[int, str]:
        salida: dict[int, str] = {}
        for clave, nombre in mapa.items():
            try:
                salida[int(clave)] = nombre
            except ValueError:
                continue
        return salida

    return NombresEs(
        moves=_por_nombre_ingles(crudos["move_names"], COLUMNAS["move_names"]),
        abilities=_por_nombre_ingles(crudos["ability_names"], COLUMNAS["ability_names"]),
        items=_por_nombre_ingles(crudos["item_names"], COLUMNAS["item_names"]),
        natures=_por_nombre_ingles(crudos["nature_names"], COLUMNAS["nature_names"]),
        species=dex(especies_es),
        species_en=dex(especies_en),
        fuente=origen.describe(),
    )
