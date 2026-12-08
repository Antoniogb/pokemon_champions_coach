"""Tabla de tipos y habilidades que cambian lo que te entra. Base de RF-06.

> [!warning] Estos datos están **a mano**, no salen del dataset.
> La tabla de tipos no ha cambiado desde la sexta generación y Champions no
> parece tocarla, pero eso es un **supuesto**: lo que Champions sí reescaló
> son las stats base. Si algún día la tabla cambia, esto se sustituye por lo
> que sirva el `pull` (RF-09) y `type_report` no se entera.

La lista de habilidades es **curada y corta a propósito**: solo las que
cambian la efectividad recibida. Una habilidad que no esté aquí simplemente no
modifica nada, que es lo correcto para la inmensa mayoría.
"""

from __future__ import annotations

import unicodedata
from typing import Final

TYPES: Final[tuple[str, ...]] = (
    "normal",
    "fire",
    "water",
    "electric",
    "grass",
    "ice",
    "fighting",
    "poison",
    "ground",
    "flying",
    "psychic",
    "bug",
    "rock",
    "ghost",
    "dragon",
    "dark",
    "steel",
    "fairy",
)

TYPE_NAMES_ES: Final[dict[str, str]] = {
    "normal": "Normal",
    "fire": "Fuego",
    "water": "Agua",
    "electric": "Eléctrico",
    "grass": "Planta",
    "ice": "Hielo",
    "fighting": "Lucha",
    "poison": "Veneno",
    "ground": "Tierra",
    "flying": "Volador",
    "psychic": "Psíquico",
    "bug": "Bicho",
    "rock": "Roca",
    "ghost": "Fantasma",
    "dragon": "Dragón",
    "dark": "Siniestro",
    "steel": "Acero",
    "fairy": "Hada",
}

_ES_TO_ID: Final[dict[str, str]] = {
    "".join(
        c for c in unicodedata.normalize("NFKD", nombre.lower()) if c.isascii() and c.isalnum()
    ): identificador
    for identificador, nombre in TYPE_NAMES_ES.items()
}
"""Nombre en español normalizado -> identificador. Para `resolve_type`."""

# atacante -> defensor -> multiplicador. Lo que no aparece es x1.
CHART: Final[dict[str, dict[str, float]]] = {
    "normal": {"rock": 0.5, "ghost": 0.0, "steel": 0.5},
    "fire": {
        "fire": 0.5,
        "water": 0.5,
        "grass": 2.0,
        "ice": 2.0,
        "bug": 2.0,
        "rock": 0.5,
        "dragon": 0.5,
        "steel": 2.0,
    },
    "water": {
        "fire": 2.0,
        "water": 0.5,
        "grass": 0.5,
        "ground": 2.0,
        "rock": 2.0,
        "dragon": 0.5,
    },
    "electric": {
        "water": 2.0,
        "electric": 0.5,
        "grass": 0.5,
        "ground": 0.0,
        "flying": 2.0,
        "dragon": 0.5,
    },
    "grass": {
        "fire": 0.5,
        "water": 2.0,
        "grass": 0.5,
        "poison": 0.5,
        "ground": 2.0,
        "flying": 0.5,
        "bug": 0.5,
        "rock": 2.0,
        "dragon": 0.5,
        "steel": 0.5,
    },
    "ice": {
        "fire": 0.5,
        "water": 0.5,
        "grass": 2.0,
        "ice": 0.5,
        "ground": 2.0,
        "flying": 2.0,
        "dragon": 2.0,
        "steel": 0.5,
    },
    "fighting": {
        "normal": 2.0,
        "ice": 2.0,
        "poison": 0.5,
        "flying": 0.5,
        "psychic": 0.5,
        "bug": 0.5,
        "rock": 2.0,
        "ghost": 0.0,
        "dark": 2.0,
        "steel": 2.0,
        "fairy": 0.5,
    },
    "poison": {
        "grass": 2.0,
        "poison": 0.5,
        "ground": 0.5,
        "rock": 0.5,
        "ghost": 0.5,
        "steel": 0.0,
        "fairy": 2.0,
    },
    "ground": {
        "fire": 2.0,
        "electric": 2.0,
        "grass": 0.5,
        "poison": 2.0,
        "flying": 0.0,
        "bug": 0.5,
        "rock": 2.0,
        "steel": 2.0,
    },
    "flying": {
        "electric": 0.5,
        "grass": 2.0,
        "fighting": 2.0,
        "bug": 2.0,
        "rock": 0.5,
        "steel": 0.5,
    },
    "psychic": {"fighting": 2.0, "poison": 2.0, "psychic": 0.5, "dark": 0.0, "steel": 0.5},
    "bug": {
        "fire": 0.5,
        "grass": 2.0,
        "fighting": 0.5,
        "poison": 0.5,
        "flying": 0.5,
        "psychic": 2.0,
        "ghost": 0.5,
        "dark": 2.0,
        "steel": 0.5,
        "fairy": 0.5,
    },
    "rock": {
        "fire": 2.0,
        "ice": 2.0,
        "fighting": 0.5,
        "ground": 0.5,
        "flying": 2.0,
        "bug": 2.0,
        "steel": 0.5,
    },
    "ghost": {"normal": 0.0, "psychic": 2.0, "ghost": 2.0, "dark": 0.5},
    "dragon": {"dragon": 2.0, "steel": 0.5, "fairy": 0.0},
    "dark": {"fighting": 0.5, "psychic": 2.0, "ghost": 2.0, "dark": 0.5, "fairy": 0.5},
    "steel": {
        "fire": 0.5,
        "water": 0.5,
        "electric": 0.5,
        "ice": 2.0,
        "rock": 2.0,
        "steel": 0.5,
        "fairy": 2.0,
    },
    "fairy": {
        "fire": 0.5,
        "fighting": 2.0,
        "poison": 0.5,
        "dragon": 2.0,
        "dark": 2.0,
        "steel": 0.5,
    },
}

# habilidad -> tipo atacante -> factor que se multiplica a la efectividad.
# 0.0 es inmunidad. Lista curada: lo que no esté aquí no modifica nada.
# Cotejada contra la BD de M-C el 13-11-2026. Se quitaron Storm Drain,
# Well-Baked Body y Wind Rider: existen en Pokémon pero no en Champions.
DEFENSIVE_ABILITIES: Final[dict[str, dict[str, float]]] = {
    # Inmunidades
    "levitate": {"ground": 0.0},
    "eartheater": {"ground": 0.0},
    "flashfire": {"fire": 0.0},
    "waterabsorb": {"water": 0.0},
    "voltabsorb": {"electric": 0.0},
    "lightningrod": {"electric": 0.0},
    "stormdrain": {"water": 0.0},
    "motordrive": {"electric": 0.0},
    "sapsipper": {"grass": 0.0},
    "dryskin": {"water": 0.0, "fire": 1.25},
    # Reducciones y aumentos
    "thickfat": {"fire": 0.5, "ice": 0.5},
    "heatproof": {"fire": 0.5},
    "waterbubble": {"fire": 0.5},
    "purifyingsalt": {"ghost": 0.5},
    "fluffy": {"fire": 2.0},
}
"""Las que no son inmunidad son modificadores de daño, no de tipo.

Se meten aquí igualmente porque para la pregunta que responde el informe
("¿qué le hace daño a este equipo?") el efecto práctico es el mismo. Lo que
**no** se modela son las que no dependen del tipo: Ice Scales, Multiscale,
Wonder Guard o la parte de contacto de Fluffy.
"""


class UnknownTypeError(ValueError):
    """Un tipo que no existe."""

    def __init__(self, type_: str) -> None:
        super().__init__(f"Tipo desconocido: {type_!r}")
        self.type = type_


def resolve_type(name: str) -> str | None:
    """Identificador de un tipo a partir de su nombre en inglés o en español.

    RNF-11 pide aceptar las dos cosas, y hacía falta de verdad: el agente
    llamó a `find_candidates` con `"agua"` y `"volador"` y se llevó tres
    "tipo desconocido" seguidos. Es lo natural cuando se le pide responder en
    español — el error era mío por pedírselo y luego no aceptarlo.

    >>> resolve_type("Agua"), resolve_type("water"), resolve_type("Eléctrico")
    ('water', 'water', 'electric')
    >>> resolve_type("luz") is None
    True
    """
    clave = "".join(
        c
        for c in unicodedata.normalize("NFKD", name.strip().lower())
        if c.isascii() and c.isalnum()
    )
    if clave in CHART:
        return clave
    return _ES_TO_ID.get(clave)


def effectiveness(attacking: str, defending: tuple[str, ...], ability: str | None = None) -> float:
    """Multiplicador de un ataque de tipo `attacking` contra esos tipos.

    >>> effectiveness("ice", ("dragon", "ground"))
    4.0
    >>> effectiveness("electric", ("ground",))
    0.0
    >>> effectiveness("ground", ("dragon",), ability="levitate")
    0.0
    >>> effectiveness("ice", ("dragon", "ground"), ability="thickfat")
    2.0
    >>> effectiveness("normal", ("fairy",))
    1.0
    """
    if attacking not in CHART:
        raise UnknownTypeError(attacking)
    fila = CHART[attacking]
    multiplicador = 1.0
    for tipo in defending:
        if tipo not in CHART:
            raise UnknownTypeError(tipo)
        multiplicador *= fila.get(tipo, 1.0)
    if ability is not None:
        multiplicador *= DEFENSIVE_ABILITIES.get(ability, {}).get(attacking, 1.0)
    return multiplicador
