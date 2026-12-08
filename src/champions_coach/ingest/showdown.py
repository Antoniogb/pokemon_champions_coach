"""El roster de Champions, tal y como lo publica Pokémon Showdown. RF-09.

**Por qué existe.** `pokemon-champions-data` publica el delta de una
regulación días después de que entre en vigor. Showdown no: el 3 de
diciembre de 2026, con M-D ya en pie desde el día 2, su mod `champions`
tenía a Heatran como legal y el repo de datos seguía con `m-a`, `m-b` y
`m-c`.

**Qué se coge de aquí y qué no.** Solo **quién es legal y qué aprende**. Las
stats, los movimientos, las habilidades y los objetos siguen saliendo del
master de `pokemon-champions-data`, que trae las 1380 especies —las Megas
que Champions se inventa incluidas, que no están en el juego principal— y no
se queda corto: lo que cambia de una regulación a otra es **el subconjunto
legal**, no los datos de cada uno. Por eso esto es una capa encima de
`resolve_regulation` y no una ingesta paralela.

**Cómo se decide que algo es legal.** Showdown no publica una lista de
legales: publica el dex del mod y, aparte, la *banlist* de cada formato en
`config/formats.ts`. El roster es la resta de las dos.

Lo que queda fuera del dex del mod:

* `isNonstandard` presente (`Past`, `Future`, `LGPE`) → fuera. Aquí caen los
  legendarios restringidos de siempre: Miraidon, Koraidon o Calyrex-Jinete
  Espectral no es que estén limitados en Champions, es que no están.
* `tier: "Illegal"` → fuera.
* `battleOnly` **sin** `requiredItem` en el pokédex → fuera: Aegislash-Filo
  o Castform-Lluvia aparecen *durante* el combate y no se eligen. El
  `requiredItem` es lo que separa esas de las Megas, que también llevan
  `battleOnly` —toda Mega "aparece en combate desde" su base— pero sí se
  traen, con su piedra.

Y encima, la `banlist` del formato de esa regulación. Esa es la que de
verdad distingue una regulación de la siguiente: M-C prohíbe 24 especies
(Heatran, Latias, Tatsugiri, los Regis...) y sus piedras, y M-D no prohíbe
nada. Prohibir una especie se lleva por delante sus otras formas: prohibido
Tatsugiri, fuera también Tatsugiri-Caída y las Mega-Tatsugiri.

**La ausencia no es ilegalidad.** No se filtra por `doublesTier == "DOU"`
—Pikachu no tiene `doublesTier` porque es NFE, y las formas de Squawkabilly
tienen la entrada vacía— ni se quita el `doublesTier: "DUber"`, que es la
banlist del *Doubles OU* de Smogon y no tiene nada que ver con el VGC:
Archaludon, Basculegion y Espathra son DUber y se juegan en M-C.

**Lo que esto no mira.** La `banlist` también trae objetos (Chaleco
Asalto, Heatranita...), y aquí se ignoran: hoy la BD no filtra objetos por
regulación en ninguna de las dos fuentes. En M-D da igual, que no prohíbe
ninguno.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

from champions_coach.ids import to_id
from champions_coach.ingest.resolve import ResolvedRegulation
from champions_coach.ingest.sources import TIMEOUT, USER_AGENT, SourceError

REPO_URL: Final = "https://raw.githubusercontent.com/smogon/pokemon-showdown/master"

MOD_URL: Final = f"{REPO_URL}/data/mods/champions"

FORMATS_URL: Final = f"{REPO_URL}/config/formats.ts"
"""Los formatos y sus banlists, que es donde vive la diferencia entre
regulaciones. El de M-D es `[Gen 9 Champions] VGC 2026 Reg M-D`."""

POKEDEX_URL: Final = "https://play.pokemonshowdown.com/data/pokedex.json"
"""El pokédex base, en JSON.

De aquí solo hacen falta dos cosas —`battleOnly` y `baseSpecies`—, que son
estructurales y no cambian con la regulación. Se usa el espejo del cliente
porque ya viene en JSON; el `pokedex.ts` del repositorio es TypeScript y para
dos campos no compensa.
"""

FICHEROS: Final = {"formats_data": "formats-data.ts", "learnsets": "learnsets.ts"}

MINIMO_RAZONABLE: Final = 250
"""Si salen menos especies que esto, algo se ha roto y no se usa.

Suelo amplio a propósito, al estilo de `checks.py`: no está para cuadrar un
número exacto, sino para cazar el día que Showdown cambie el formato de sus
ficheros y el parseo devuelva casi nada en silencio.
"""


@dataclass(frozen=True, slots=True)
class DatosShowdown:
    """Lo descargado, en crudo. Los `.ts` son texto; el pokédex ya es JSON."""

    formats_data: str
    learnsets: str
    pokedex: dict[str, Any]
    formats: str = ""

    def describe(self) -> str:
        return MOD_URL


def _descargar_texto(url: str) -> str:
    peticion = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
            texto: str = respuesta.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise SourceError(f"{url} respondió {exc.code} {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise SourceError(f"no se ha podido descargar {url}: {exc}") from exc
    return texto


def descargar() -> DatosShowdown:
    """Baja los cuatro ficheros que hacen falta."""
    crudo = {n: _descargar_texto(f"{MOD_URL}/{f}") for n, f in FICHEROS.items()}
    formatos = _descargar_texto(FORMATS_URL)
    sin_parsear = _descargar_texto(POKEDEX_URL)
    try:
        pokedex = json.loads(sin_parsear)
    except json.JSONDecodeError as exc:
        raise SourceError(f"{POKEDEX_URL} no devolvió JSON válido: {exc}") from exc
    return DatosShowdown(crudo["formats_data"], crudo["learnsets"], pokedex, formatos)


def desde_carpeta(carpeta: Path) -> DatosShowdown:
    """Los mismos ficheros, de disco. Para los tests y para repetir sin red."""
    try:
        return DatosShowdown(
            formats_data=(carpeta / FICHEROS["formats_data"]).read_text(encoding="utf-8"),
            learnsets=(carpeta / FICHEROS["learnsets"]).read_text(encoding="utf-8"),
            pokedex=json.loads((carpeta / "pokedex.json").read_text(encoding="utf-8")),
            formats=(carpeta / "formats.ts").read_text(encoding="utf-8"),
        )
    except OSError as exc:
        raise SourceError(f"no se ha podido leer {carpeta}: {exc}") from exc


# --- Parseo de los `.ts` --------------------------------------------------
#
# No son TypeScript de verdad: quitada la cabecera son literales de objeto,
# con una entrada por línea y tabuladores. Se leen con expresiones regulares
# en vez de con un parser de JavaScript porque dentro no hay funciones ni
# comentarios, y porque el parser sería mucho más código para el mismo
# resultado. Si Showdown cambiara el formato, lo que salta es
# `MINIMO_RAZONABLE` o el error de `_formato`; no se queda callado.

_ENTRADA = re.compile(r"^\t(\w+): \{\n?(.*?)^\t\},$", re.S | re.M)
_LEARNSET = re.compile(r"^\t(\w+): \{\n\t\tlearnset: \{\n(.*?)^\t\t\},\n\t\},$", re.S | re.M)
_MOVIMIENTO = re.compile(r"^\t\t\t(\w+):", re.M)
_ENTRECOMILLADO = re.compile(r"""['"]([^'"]+)['"]""")


def identificador(nombre: str) -> str:
    """El ID de Showdown de un nombre: minúsculas y solo letras y números.

    `Greninja-Bond` → `greninjabond`, `Choice Band` → `choiceband`.
    """
    return re.sub(r"[^a-z0-9]", "", nombre.lower())


def _campo(cuerpo: str, nombre: str) -> str | None:
    encontrado = re.search(rf'^\t\t{nombre}: "([^"]*)",$', cuerpo, re.M)
    return encontrado.group(1) if encontrado else None


def _solo_en_combate(entrada: dict[str, Any]) -> bool:
    """¿Es una forma que aparece en combate y no se puede traer en el equipo?

    `battleOnly` solo no vale: lo llevan también las Megas, porque una Mega
    "aparece en combate desde" su forma base. Lo que las separa es que la
    Mega **se trae**, con su piedra, y eso es el `requiredItem`. De las 39
    formas con `battleOnly`, 14 tienen piedra (Megas, Zacian-Coronada,
    Necrozma-Ultra) y 25 no (Castform con lluvia, Aegislash-Filo,
    Greninja-Ash, Zygarde-Completo...).
    """
    return bool(entrada.get("battleOnly")) and not entrada.get("requiredItem")


def _formato(datos: DatosShowdown, regulacion_id: str) -> tuple[str, str]:
    """El formato VGC de esa regulación: su nombre y su bloque, tal cual.

    Se busca el nombre exacto y sin el sufijo `(Bo3)`, que es el mismo
    formato a tres combates y repite la banlist.
    """
    patron = (
        r'\{\n\t\tname: "(\[Gen 9 Champions\] VGC \d+ Reg '
        + re.escape(regulacion_id.upper())
        + r')",\n(.*?)^\t\},$'
    )
    encontrado = re.search(patron, datos.formats, re.S | re.M)
    if encontrado is None:
        raise SourceError(
            f"Showdown no tiene formato VGC para {regulacion_id.upper()} en {FORMATS_URL}: "
            "o la regulación es demasiado nueva, o demasiado vieja y la han retirado"
        )
    return encontrado.group(1), encontrado.group(2)


def formato_de_uso(datos: DatosShowdown, regulacion_id: str) -> str:
    """El ID del formato en Showdown, que es con el que Smogon publica el uso.

    `[Gen 9 Champions] VGC 2026 Reg M-D` → `gen9championsvgc2026regmd`, que
    es lo que va en la URL de las estadísticas (RF-08).

    Se saca del nombre de verdad en vez de componerlo a mano para no tener
    el año de la temporada escrito en el código: ese es justo el detalle que
    se queda viejo sin que nadie se entere hasta que las estadísticas dejan
    de cuadrar.
    """
    nombre, _ = _formato(datos, regulacion_id)
    return to_id(nombre)


def banlist(datos: DatosShowdown, regulacion_id: str) -> frozenset[str]:
    """Los IDs que el formato de esa regulación prohíbe.

    Van mezclados especies y objetos; aquí se devuelven todos y luego cada
    quien se queda con los suyos. Un formato sin `banlist` —como M-D— da el
    conjunto vacío, que es un resultado perfectamente bueno.
    """
    _, cuerpo = _formato(datos, regulacion_id)
    lista = re.search(r"^\t\tbanlist: \[(.*?)\],?$", cuerpo, re.S | re.M)
    if lista is None:
        return frozenset()
    return frozenset(identificador(n) for n in _ENTRECOMILLADO.findall(lista.group(1)))


def objetos_prohibidos(
    datos: DatosShowdown, regulacion_id: str, items: Iterable[str]
) -> frozenset[str]:
    """Los de la banlist que son objetos, según el maestro de objetos.

    M-C prohíbe doce: Chaleco Asalto, las dos Cintas/Gafas Elección, Banda
    Adrenalina, Hierba Reflejo, Orbe Tóxico, Orbe Llama, Chaleco Fuerza y
    las piedras de los legendarios que también están fuera. M-D no prohíbe
    ninguno, y eso también es un dato: hasta ahora la app decía que no lo
    había comprobado.
    """
    conocidos = frozenset(items)
    return frozenset(i for i in banlist(datos, regulacion_id) if i in conocidos)


def sin_clasificar(
    datos: DatosShowdown, regulacion_id: str, items: Iterable[str]
) -> frozenset[str]:
    """Lo de la banlist que no es ni especie ni objeto.

    Hoy no hay nada: las 36 entradas de M-C son 24 especies y 12 objetos. Si
    algún día prohíben un movimiento o una habilidad, esto lo saca por el
    resumen del `pull` en vez de tirarlo a la basura en silencio, que es lo
    que llevaba haciendo con los objetos.
    """
    conocidos = frozenset(items)
    return frozenset(
        i
        for i in banlist(datos, regulacion_id)
        if i not in conocidos and i not in datos.pokedex
    )


def _con_sus_formas(prohibidos: frozenset[str], pokedex: dict[str, Any]) -> frozenset[str]:
    """Prohibida una especie, prohibidas sus formas.

    M-C prohíbe `Tatsugiri` y `Tatsugirinite`, no cada una de las tres
    formas ni cada una de las tres Megas: se da por hecho que caen con la
    base, porque sin la base no las puedes traer.
    """
    salida = set(prohibidos)
    for ident, entrada in pokedex.items():
        base = entrada.get("baseSpecies")
        if base and identificador(str(base)) in prohibidos:
            salida.add(ident)
    return frozenset(salida)


def especies_legales(
    datos: DatosShowdown, regulacion_id: str, minimo: int = MINIMO_RAZONABLE
) -> frozenset[str]:
    """Las especies que se pueden llevar en el VGC de esa regulación.

    `minimo` es el suelo de cordura; los tests lo bajan porque trabajan con
    un puñado de entradas, no con las 1361 de verdad.
    """
    prohibidos = _con_sus_formas(banlist(datos, regulacion_id), datos.pokedex)
    legales = set()
    for ident, cuerpo in _ENTRADA.findall(datos.formats_data):
        if _campo(cuerpo, "isNonstandard"):
            continue
        if _campo(cuerpo, "tier") == "Illegal":
            continue
        if ident in prohibidos:
            continue
        if _solo_en_combate(datos.pokedex.get(ident, {})):
            continue
        legales.add(ident)
    if len(legales) < minimo:
        raise SourceError(
            f"solo {len(legales)} especies legales en {MOD_URL}: o Showdown ha cambiado "
            "el formato de sus ficheros o la descarga vino a medias"
        )
    return frozenset(legales)


def _mega_de(ident: str, pokedex: dict[str, Any]) -> str | None:
    """De qué forma mega-evoluciona esta, si es que es una Mega.

    Lo que la hace Mega es el `requiredItem`: sin piedra no hay Mega. La
    base sale de `baseSpecies` —Mega Garchomp sale de Garchomp— salvo
    cuando no sale de la forma por defecto, y entonces `battleOnly` dice de
    cuál: Mega Floette sale de Floette-**Eterna**, no de Floette, y Mega
    Tatsugiri-Caída de Tatsugiri-Caída.

    Es el único sitio donde está este vínculo. El repo de datos guarda la
    piedra de cada Mega (`requiredItem`) pero no su base, y el objeto dice
    para quién es la piedra (`mega_stone_for`) con el nombre y en plural:
    `Tatsugirinite` sirve para las tres Tatsugiri y así no se sabe cuál de
    las tres Megas sale de cuál.
    """
    entrada = pokedex.get(ident, {})
    if not entrada.get("requiredItem"):
        return None
    base = entrada.get("battleOnly") or entrada.get("baseSpecies")
    return identificador(str(base)) if base else None


def _base_de(ident: str, pokedex: dict[str, Any]) -> str | None:
    """El ID de la forma base, para los learnsets que se heredan."""
    nombre = pokedex.get(ident, {}).get("baseSpecies")
    return identificador(str(nombre)) if nombre else None


def learnsets(datos: DatosShowdown, legales: frozenset[str]) -> dict[str, frozenset[str]]:
    """Qué aprende cada especie legal.

    Las formas alternativas no repiten el learnset: Tatsugiri-Caída no tiene
    entrada propia y aprende lo de Tatsugiri. Showdown lo resuelve por
    `baseSpecies`, y aquí igual.
    """
    propios = {
        ident: frozenset(_MOVIMIENTO.findall(cuerpo))
        for ident, cuerpo in _LEARNSET.findall(datos.learnsets)
    }
    salida: dict[str, frozenset[str]] = {}
    for ident in legales:
        suyo = propios.get(ident)
        if suyo is None:
            base = _base_de(ident, datos.pokedex)
            suyo = propios.get(base) if base else None
        if suyo:
            salida[ident] = suyo
    return salida


def aplicar(
    resuelta: ResolvedRegulation,
    datos: DatosShowdown,
    regulacion_id: str,
    minimo: int = MINIMO_RAZONABLE,
) -> ResolvedRegulation:
    """Cambia el roster y los learnsets por los de Showdown.

    `regulacion_id` es la regulación **que se quiere**, no la de
    `resuelta.regulation_id`: cuando el delta de la nueva todavía no está,
    `resuelta` viene construida con la anterior y es justo entonces cuando
    esto hace falta.

    Lo demás se queda como estaba. Los movimientos sí crecen, pero solo con
    los que alguna especie legal aprende y no estaban en el pool de la
    regulación resuelta: si entra Heatran, entra Tormenta Ígnea con él. Salen
    del master, que los tiene todos.

    Una especie que Showdown dé por legal y el master no conozca **se queda
    fuera**, en vez de entrar sin stats: el master es quien manda sobre los
    datos de cada uno.
    """
    legales = especies_legales(datos, regulacion_id, minimo)
    conocidas = frozenset(i for i in legales if i in resuelta.all_species)

    especies = {i: dict(resuelta.all_species[i]) for i in sorted(conocidas)}
    for ident, entrada in especies.items():
        base = _mega_de(ident, datos.pokedex)
        if base in conocidas:
            entrada["megaOf"] = base
    aprendidos = learnsets(datos, conocidas)

    # Los ficheros de un mod de Showdown son una capa encima de los datos
    # normales: lo que el mod no menciona lo hereda del juego base, que aquí
    # no se descarga. Así que "el mod no dice qué aprende" no es "no aprende
    # nada", y tomárselo por tal deja a esa especie con cero movimientos y
    # cualquier set suyo en ilegal. Le pasaba a Floette-Eterna y a Mega
    # Floette, que el mod no toca. Para esas, el learnset del repo de datos.
    for ident in conocidas - frozenset(aprendidos):
        del_repo = resuelta.learnsets.get(ident)
        if del_repo:
            aprendidos[ident] = del_repo

    movimientos = dict(resuelta.moves)
    for movimientos_de_uno in aprendidos.values():
        for movimiento in movimientos_de_uno:
            if movimiento not in movimientos and movimiento in resuelta.all_moves:
                movimientos[movimiento] = dict(resuelta.all_moves[movimiento])

    # Lo mismo con las habilidades, que tenían el mismo agujero sin que se
    # notara: el delta de M-A da de baja 129 y el roster de Showdown sigue
    # repartiendo diez de ellas. Quedaban fuera de la tabla `abilities`, así
    # que la app no sabía ni cómo se llama Inicio Lento ni qué hace.
    habilidades = dict(resuelta.abilities)
    for entrada in especies.values():
        for habilidad in (entrada.get("abilities") or {}).values():
            ident = to_id(str(habilidad))
            if ident not in habilidades and ident in resuelta.all_abilities:
                habilidades[ident] = dict(resuelta.all_abilities[ident])

    return replace(
        resuelta,
        species=especies,
        learnsets=aprendidos,
        moves=movimientos,
        abilities=habilidades,
        roster_source=datos.describe(),
        banned_items=objetos_prohibidos(datos, regulacion_id, resuelta.all_items),
        item_rules_source=datos.describe(),
    )
