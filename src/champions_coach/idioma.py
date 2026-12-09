"""En qué idioma se enseñan los nombres del juego.

La app está escrita en español —los textos, los informes, los avisos— pero
los **datos** vienen en inglés y solo en inglés: el dataset de Champions, el
mod de Showdown y las estadísticas de Smogon dicen `Thunderbolt`, no Rayo.
Quien juega en español dice Rayo.

Así que hay dos nombres para cada cosa y hay que elegir. La elección se
pasa de mano en mano como un argumento, no como un ajuste global: el mismo
proceso puede estar sirviendo una página en español y exportando un paste
en inglés, y de hecho eso es exactamente lo que pasa.

> [!warning] El paste **siempre** va en inglés
> No es una preferencia: Showdown y VGC Multi Calc solo entienden los
> nombres ingleses. Un paste con `Rayo` no lo importa nadie. Por eso
> `export_team` no recibe idioma; recibe los nombres ya elegidos, y quien
> llama le pasa los ingleses pase lo que pase.

El inglés es el valor por defecto en la capa de datos porque es lo que hay
escrito en la BD: si alguien se olvida de pasar el idioma, sale el nombre
original, que es el fallo menos malo de los dos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, Literal

Idioma = Literal["es", "en"]
"""Los dos idiomas que hay. Más adelante cabrían otros: PokéAPI publica
nueve, y lo único que haría falta sería otra columna en la BD."""

POR_DEFECTO: Final[Idioma] = "en"
"""Lo que se usa cuando nadie dice nada: el nombre tal y como está en la BD."""

NOMBRES: Final[dict[Idioma, str]] = {"es": "Español", "en": "English"}
"""Cómo se llama cada idioma, en el propio idioma. Para el selector."""


def normaliza(valor: str | None) -> Idioma:
    """Un idioma válido a partir de lo que llegue de fuera.

    Lo que no se reconoce cae al inglés en vez de dar error: el idioma es
    cosmético y una petición con `idioma=klingon` tiene que seguir
    respondiendo algo.
    """
    return "es" if valor == "es" else "en"


@dataclass(frozen=True, slots=True)
class Nombres:
    """Identificador -> nombre para enseñar, de cada cosa que tiene nombre.

    Lo que el núcleo maneja son identificadores (`incineroar`, `knockoff`),
    y está bien que así sea: son la clave y no cambian de idioma. Pero un
    texto escrito para leerse no puede llevarlos dentro. «incineroar no
    aprende knockoff» es un volcado de base de datos, no una frase.

    Se construye desde `SqliteDex.display_names`, que es quien sabe de
    idiomas. Vacía no estorba: cada método devuelve el identificador, que
    es lo que se escribía antes.
    """

    species: dict[str, str] = field(default_factory=dict)
    moves: dict[str, str] = field(default_factory=dict)
    items: dict[str, str] = field(default_factory=dict)
    abilities: dict[str, str] = field(default_factory=dict)

    def especie(self, identificador: str) -> str:
        return self.species.get(identificador, identificador)

    def movimiento(self, identificador: str) -> str:
        return self.moves.get(identificador, identificador)

    def objeto(self, identificador: str) -> str:
        return self.items.get(identificador, identificador)

    def habilidad(self, identificador: str) -> str:
        return self.abilities.get(identificador, identificador)
