"""Qué hacen al daño los objetos y las habilidades. Tablas curadas a mano.

> [!warning] Esto **no** se puede sacar del dataset
> La BD trae el nombre y la descripción de cada objeto y habilidad, pero los
> efectos son código en el motor del juego, no datos. Así que los
> multiplicadores están escritos aquí a mano, uno a uno.
>
> Lo que sí se puede hacer es **cotejarlos**: cada entrada guarda el trozo de
> la descripción oficial en el que se basa, y `test_effects.py` comprueba
> contra la BD de verdad que esa descripción sigue diciendo eso. El día que
> Champions cambie Garras Duras de 1.3 a otra cosa, el test se entera.

Lo que no esté en estas tablas **no se calcula mal: se avisa**. Ver
`damage.py`, que lo mete en `unmodelled` igual que `legality` mete lo que no
ha podido comprobar en `unchecked`. Un número con una advertencia al lado es
útil; un número que se calla lo que ignora, no.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

Momento = Literal["power", "attack", "defense", "final"]
"""Dónde entra el multiplicador en la cadena. Ver `damage.py`."""


@dataclass(frozen=True, slots=True)
class Efecto:
    """Un multiplicador, cuándo se aplica y de dónde sale."""

    mult: float
    momento: Momento
    razon: str
    """Cómo se le explica al usuario: "Vida Esfera x1.3"."""

    evidencia: str
    """Trozo literal de la descripción oficial en el que se basa `mult`.

    Lo comprueba `test_effects.py` contra la BD: si el texto deja de estar,
    es que el efecto ha cambiado y el multiplicador puede haber caducado.

    Vacío significa **que la BD no trae descripción de eso**, no que no se
    haya mirado: diez habilidades del roster vienen sin `shortDesc` del
    dataset. Para esas el multiplicador sale del motor de Showdown
    (`data/abilities.ts`), y el test exige que la descripción siga vacía:
    el día que aguas arriba la escriban, salta y pide la evidencia.
    """

    condicion: str = ""
    """Cuándo aplica, para el que lee el informe. La lógica está en `damage.py`."""


# --- Objetos --------------------------------------------------------------

OBJETOS_ATAQUE: Final[dict[str, Efecto]] = {
    "choiceband": Efecto(1.5, "attack", "Cinta Elegida x1.5", "Attack is 1.5", "solo físicos"),
    "choicespecs": Efecto(
        1.5, "attack", "Gafas Elegidas x1.5", "Sp. Atk is 1.5", "solo especiales"
    ),
    "muscleband": Efecto(
        1.1, "power", "Cinta Fuerte x1.1", "physical attacks have 1.1", "solo físicos"
    ),
    "wiseglasses": Efecto(
        1.1, "power", "Gafas Especiales x1.1", "special attacks have 1.1", "solo especiales"
    ),
    "lifeorb": Efecto(1.3, "final", "Vida Esfera x1.3", "attacks do 1.3", ""),
    "expertbelt": Efecto(
        1.2,
        "final",
        "Cinto Experto x1.2",
        "super effective against the target do 1.2",
        "solo si es supereficaz",
    ),
}

OBJETOS_DEFENSA: Final[dict[str, Efecto]] = {
    "assaultvest": Efecto(
        1.5, "defense", "Chaleco Asalto x1.5", "Sp. Def is 1.5", "solo Defensa Especial"
    ),
}

TIPO_DE_OBJETO: Final[dict[str, str]] = {
    "mysticwater": "water",
    "charcoal": "fire",
    "miracleseed": "grass",
    "magnet": "electric",
    "nevermeltice": "ice",
    "blackbelt": "fighting",
    "poisonbarb": "poison",
    "softsand": "ground",
    "sharpbeak": "flying",
    "twistedspoon": "psychic",
    "silverpowder": "bug",
    "hardstone": "rock",
    "spelltag": "ghost",
    "dragonfang": "dragon",
    "blackglasses": "dark",
    "metalcoat": "steel",
    "fairyfeather": "fairy",
    "silkscarf": "normal",
}
"""Objetos que suben un tipo. Todos x1.2 (`MULT_OBJETO_TIPO`)."""

MULT_OBJETO_TIPO: Final = 1.2

BAYAS_RESISTENCIA: Final[dict[str, str]] = {
    "occaberry": "fire",
    "passhoberry": "water",
    "wacanberry": "electric",
    "rindoberry": "grass",
    "yacheberry": "ice",
    "chopleberry": "fighting",
    "kebiaberry": "poison",
    "shucaberry": "ground",
    "cobaberry": "flying",
    "payapaberry": "psychic",
    "tangaberry": "bug",
    "chartiberry": "rock",
    "kasibberry": "ghost",
    "habanberry": "dragon",
    "colburberry": "dark",
    "babiriberry": "steel",
    "roseliberry": "fairy",
}
"""Bayas que parten a la mitad un golpe supereficaz de su tipo."""

CHILAN: Final = "chilanberry"
"""La de tipo Normal es la rara: parte a la mitad **aunque no sea supereficaz**."""

MULT_BAYA_RESISTENCIA: Final = 0.5


# --- Habilidades ----------------------------------------------------------

HABILIDADES_ATAQUE: Final[dict[str, Efecto]] = {
    "hugepower": Efecto(2.0, "attack", "Potencia x2", "Attack is doubled", "solo físicos"),
    "purepower": Efecto(2.0, "attack", "Energía Pura x2", "Attack is doubled", "solo físicos"),
    "toughclaws": Efecto(
        1.3,
        "power",
        "Garras Duras x1.3",
        "contact moves have their power multiplied by 1.3",
        "solo movimientos de contacto",
    ),
    "technician": Efecto(
        1.5,
        "power",
        "Experto x1.5",
        "60 power or less have 1.5",
        "solo si la potencia es 60 o menos",
    ),
    "ironfist": Efecto(1.2, "power", "Puño Férreo x1.2", "punch", "movimientos de puño"),
    "strongjaw": Efecto(1.5, "power", "Mandíbula Fuerte x1.5", "bite", "movimientos de mordisco"),
    "megalauncher": Efecto(1.5, "power", "Megadisparador x1.5", "pulse", "movimientos de pulso"),
    "guts": Efecto(1.5, "attack", "Agallas x1.5", "1.5", "solo físicos y con estado"),
    "hustle": Efecto(1.5, "attack", "Entusiasmo x1.5", "Attack is 1.5", "solo físicos"),
    "solarpower": Efecto(
        1.5, "attack", "Poder Solar x1.5", "Sp. Atk is 1.5", "solo especiales y con sol"
    ),
    # Transistor es x1.3 desde la novena (`chainModify([5325, 4096])`), no el
    # x1.5 de la octava. El x1.3 exacto es 5325/4096, que es lo que se escribe
    # aquí: redondear a 1.3 cambia el último punto de vida en algunos rolls.
    "slowstart": Efecto(
        0.5,
        "attack",
        "Inicio Lento x0.5",
        "Attack and Speed are halved",
        "solo físicos, los 5 primeros turnos",
    ),
    "transistor": Efecto(
        5325 / 4096,
        "attack",
        "Transistor x1.3",
        "multiplied by 1.3 while using an Electric-type attack",
        "solo ataques Eléctricos",
    ),
    "dragonsmaw": Efecto(
        1.5,
        "attack",
        "Mandíbula Dragón x1.5",
        "multiplied by 1.5 while using a Dragon-type attack",
        "solo ataques Dragón",
    ),
    # Ímpetu Tóxico es **x2 en Champions**, no el x1.5 de siempre: el mod lo
    # reescribe en `data/mods/champions/abilities.ts`. Es el único de esta
    # tabla que el mod cambia, y se habría colado sin mirarlo.
    "toxicboost": Efecto(2.0, "power", "Ímpetu Tóxico x2", "", "solo físicos y envenenado"),
}

HABILIDADES_DEFENSA: Final[dict[str, Efecto]] = {
    # Sebo, Ignífugo, Levitación y las demás que dependen del tipo **no están
    # aquí**: las modela `typechart.DEFENSIVE_ABILITIES`, que es quien sabe de
    # tipos. Aquí solo va lo que el tipo no explica.
    #
    # Escamas Hielo, Guardia Espectro y Coraza Prisma **no existen en
    # Champions**: estaban en esta tabla de memoria y `test_effects.py` las
    # cazó. Por eso el test coteja contra la BD en vez de fiarse.
    "multiscale": Efecto(
        0.5,
        "final",
        "Multiescamas x0.5",
        "full HP, damage taken from attacks is halved",
        "solo con los PS al máximo",
    ),
    "furcoat": Efecto(
        0.5, "defense", "Pelaje Recio: Defensa x2", "Defense is doubled", "solo físicos"
    ),
    "filter": Efecto(
        0.75, "final", "Filtro x0.75", "3/4 damage from supereffective", "solo si es supereficaz"
    ),
    "marvelscale": Efecto(
        1.5,
        "defense",
        "Escama Especial: Defensa x1.5",
        "Defense is multiplied by 1.5",
        "solo físicos y con estado",
    ),
    "solidrock": Efecto(
        0.75,
        "final",
        "Roca Sólida x0.75",
        "3/4 damage from supereffective",
        "solo si es supereficaz",
    ),
}

SIN_COTEJO: Final[frozenset[str]] = frozenset({"toxicboost"})
"""Los únicos que pueden llevar `evidencia` vacía, y por qué.

Ímpetu Tóxico: la descripción del dataset dice x1.5, que es el valor normal,
pero el mod de Champions lo reescribe a x2 en
`data/mods/champions/abilities.ts`. Cotejar contra la descripción aquí sería
peor que no cotejar: daría por bueno justo el número que **no** usamos.

`test_effects.py` mantiene las dos listas en su sitio: nadie puede dejarse la
evidencia en blanco sin pasar por aquí, ni apuntarse aquí teniéndola.
"""

STAB_EXTRA: Final[dict[str, float]] = {"adaptability": 2.0}
"""Habilidades que cambian el STAB. El normal es 1.5."""

"""Las inmunidades las resuelve `typechart.effectiveness(..., ability=...)`."""


# --- Lo que no toca el daño ----------------------------------------------

PALABRAS_DE_DANO: Final[tuple[str, ...]] = (
    "damage",
    "power",
    "immune",
    "attack",
    "defense",
    "sp. atk",
    "sp. def",
    "super effective",
    "resist",
    "halve",
    "stab",
    "critical",
)
"""Pistas para avisar de lo que no está modelado.

No se puede clasificar a mano las 300 habilidades del juego, así que lo que
no esté en las tablas se mira por su descripción: si habla de daño, de
potencia o de inmunidades, se avisa. Es una heurística y se equivoca **del
lado de avisar de más**, que es el lado bueno: una advertencia sobra, un
número silenciosamente mal no.
"""


def quiza_afecta_al_dano(short_desc: str) -> bool:
    """¿La descripción de esto suena a que cambia el daño?"""
    texto = short_desc.lower()
    return any(palabra in texto for palabra in PALABRAS_DE_DANO)
