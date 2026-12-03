"""Tabla de velocidades: quién va antes que quién. RF-19.

En dobles el orden de ataque decide combates enteros, y la pregunta no es
"¿cuánta Velocidad tengo?" sino **"¿a quién le gano y por cuánto"**. Por eso
esto no devuelve un número suelto sino una lista ordenada con el meta dentro
y los empates marcados: un empate es una moneda al aire, y conviene verlo.

Python puro y determinista, como `damage.py`, y con la misma aritmética en
4096-avos que usa el juego.

Lo que se modela y lo que no
----------------------------
Se modelan las subidas y bajadas de Velocidad, el Pañuelo Elección, el Viento
Afín, la parálisis y el Espacio Raro (que no cambia la Velocidad: cambia el
orden). Las habilidades que la duplican **dependen del estado de la partida**
—Clorofila necesita sol, Impulso necesita haber perdido el objeto— así que no
se aplican solas: cada línea avisa de que esa habilidad está ahí y con qué.
Es la diferencia entre decirte un dato y decidir por ti qué está pasando en
la mesa.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from champions_coach.damage import ETAPAS, a_escala, aplica, encadena
from champions_coach.models import PokemonSet, Species

PANUELO: Final = "choicescarf"
MULT_PANUELO: Final = 1.5
MULT_VIENTO_AFIN: Final = 2.0
MULT_PARALISIS: Final = 0.5

HABILIDADES_POR_CLIMA: Final[dict[str, tuple[str, float]]] = {
    "swiftswim": ("rain", 2.0),
    "chlorophyll": ("sun", 2.0),
    "sandrush": ("sand", 2.0),
    "slushrush": ("snow", 2.0),
}
"""Las que dependen **solo del clima**.

Estas sí se pueden aplicar cuando se sabe qué clima hay, porque el clima es
un dato que se elige, no una suposición. Las demás (Impulso, Impulso Ágil,
Ímpetu) dependen de cosas que han pasado en la partida y siguen en avisos.
"""

HABILIDADES_DE_VELOCIDAD: Final[dict[str, str]] = {
    "swiftswim": "x2 con lluvia",
    "chlorophyll": "x2 con sol",
    "sandrush": "x2 con tormenta de arena",
    "slushrush": "x2 con nieve",
    "surgesurfer": "x2 con campo eléctrico",
    "unburden": "x2 si ha perdido el objeto",
    "quickfeet": "x1.5 con estado alterado",
    "speedboost": "+1 al final de cada turno",
}
"""Habilidades que cambian la Velocidad **según el estado de la partida**.

No se aplican: se avisan. Aplicarlas obligaría a suponer que hay sol, o que
ya ha perdido el objeto, y una tabla de velocidades que supone cosas es peor
que una que no las supone, porque no se nota.
"""


@dataclass(frozen=True, slots=True)
class SpeedEntry:
    """Una línea de la tabla."""

    species: str
    name: str
    speed: int
    """Ya con los modificadores pedidos aplicados."""

    base_speed: int
    """La Velocidad del set, sin modificar. Para poder explicar la línea."""

    mine: bool
    """`True` si es de tu equipo. Lo demás es el meta."""

    applied: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()
    """Lo que podría cambiar esta línea y no se ha aplicado."""

    usage: float | None = None
    tied_with: tuple[str, ...] = ()
    """Nombres con los que empata. Un empate se resuelve a cara o cruz."""


@dataclass(frozen=True, slots=True)
class SpeedOptions:
    """Qué suponer al calcular. Todo apagado por defecto."""

    stage: int = 0
    """Subidas o bajadas de Velocidad de **tu equipo**, de -6 a +6."""

    tailwind: bool = False
    """Viento Afín de tu lado."""

    paralysed: bool = False
    """Tu equipo paralizado."""

    trick_room: bool = False
    """No cambia ninguna Velocidad: da la vuelta al orden."""


def final_speed(
    conjunto: PokemonSet,
    especie: Species,
    *,
    stage: int = 0,
    tailwind: bool = False,
    paralysed: bool = False,
    weather: str = "none",
) -> tuple[int, tuple[str, ...]]:
    """Velocidad ya modificada, y qué se ha aplicado.

    El orden es el del juego: primero la etapa sobre la stat, luego los
    multiplicadores encadenados, y la parálisis al final.

    `weather` solo hace algo si el Pokémon lleva una habilidad de clima. Se
    aplica porque el clima es un dato que alguien ha elegido, no una
    suposición nuestra.
    """
    velocidad = conjunto.final_stats(especie)["spe"]
    aplicado: list[str] = []

    if stage:
        velocidad = int(velocidad * ETAPAS[max(-6, min(6, stage))])
        aplicado.append(f"{stage:+d} de Velocidad")

    mods: list[int] = []
    if conjunto.item == PANUELO:
        mods.append(a_escala(MULT_PANUELO))
        aplicado.append(f"Pañuelo x{MULT_PANUELO}")
    if tailwind:
        mods.append(a_escala(MULT_VIENTO_AFIN))
        aplicado.append(f"Viento Afín x{MULT_VIENTO_AFIN:g}")

    por_clima = HABILIDADES_POR_CLIMA.get(conjunto.ability or "")
    if por_clima and por_clima[0] == weather:
        mods.append(a_escala(por_clima[1]))
        aplicado.append(f"{conjunto.ability} x{por_clima[1]:g}")
    if mods:
        velocidad = aplica(velocidad, encadena(*mods))

    if paralysed:
        velocidad = aplica(velocidad, a_escala(MULT_PARALISIS))
        aplicado.append(f"parálisis x{MULT_PARALISIS}")

    return max(1, velocidad), tuple(aplicado)


def speed_table(
    mios: Sequence[tuple[PokemonSet, Species]],
    rivales: Sequence[tuple[PokemonSet, Species, float | None]],
    options: SpeedOptions | None = None,
    names: dict[str, str] | None = None,
) -> list[SpeedEntry]:
    """Tu equipo y el meta, ordenados por quién mueve antes.

    Los modificadores de `options` son **tuyos**: el Viento Afín es de tu
    lado y la parálisis la sufres tú. Al rival solo se le aplica lo que lleva
    en su set (el Pañuelo), porque de lo demás no sabemos nada.
    """
    opciones = options or SpeedOptions()
    # El dataset llama `Mega Charizard Y` a lo que Smogon llama
    # `Charizard-Mega-Y`; quien llama sabe cuál quiere enseñar (ver `db.py`).
    como_se_llama = names or {}
    lineas: list[SpeedEntry] = []

    for conjunto, especie in mios:
        velocidad, aplicado = final_speed(
            conjunto,
            especie,
            stage=opciones.stage,
            tailwind=opciones.tailwind,
            paralysed=opciones.paralysed,
        )
        lineas.append(
            SpeedEntry(
                species=especie.id,
                name=como_se_llama.get(especie.id, especie.name),
                speed=velocidad,
                base_speed=conjunto.final_stats(especie)["spe"],
                mine=True,
                applied=aplicado,
                caveats=speed_caveats(conjunto),
            )
        )

    for conjunto, especie, uso in rivales:
        velocidad, aplicado = final_speed(conjunto, especie)
        lineas.append(
            SpeedEntry(
                species=especie.id,
                name=como_se_llama.get(especie.id, especie.name),
                speed=velocidad,
                base_speed=conjunto.final_stats(especie)["spe"],
                mine=False,
                applied=aplicado,
                caveats=speed_caveats(conjunto),
                usage=uso,
            )
        )

    # Espacio Raro no cambia ninguna Velocidad: invierte el orden de ataque.
    lineas.sort(key=lambda e: (e.speed, e.name), reverse=not opciones.trick_room)
    return _marca_empates(lineas)


def speed_caveats(conjunto: PokemonSet, weather: str = "none") -> tuple[str, ...]:
    """Lo que podría cambiar esta línea y no se ha aplicado.

    Si la habilidad ya se ha aplicado (porque el clima cuadra) no se avisa:
    sería avisar de algo que ya está en el número.
    """
    habilidad = conjunto.ability or ""
    por_clima = HABILIDADES_POR_CLIMA.get(habilidad)
    if por_clima and por_clima[0] == weather:
        return ()
    efecto = HABILIDADES_DE_VELOCIDAD.get(habilidad)
    return (f"{habilidad}: {efecto}",) if efecto else ()


def _marca_empates(lineas: list[SpeedEntry]) -> list[SpeedEntry]:
    """Anota en cada línea con quién empata. Mismo número, moneda al aire.

    Se agrupa por **posición**, no por nombre: tu Incineroar y el Incineroar
    del meta se llaman igual y empatarían consigo mismos, que es justo el
    empate que más importa ver.
    """
    por_velocidad: dict[int, list[int]] = {}
    for i, linea in enumerate(lineas):
        por_velocidad.setdefault(linea.speed, []).append(i)
    return [
        SpeedEntry(
            **{
                **{campo: getattr(linea, campo) for campo in SpeedEntry.__slots__},
                "tied_with": tuple(lineas[j].name for j in por_velocidad[linea.speed] if j != i),
            }
        )
        for i, linea in enumerate(lineas)
    ]
