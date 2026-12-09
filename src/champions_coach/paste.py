"""Importar y exportar equipos en formato paste de Showdown. RF-01 y RF-02.

El formato es el de siempre::

    Pelusa (Flutter Mane) (F) @ Choice Specs
    Ability: Protosynthesis
    Level: 50
    EVs: 252 SpA / 4 SpD / 252 Spe
    Timid Nature
    - Moonblast
    - Shadow Ball
    - Protect
    - Icy Wind

Con dos concesiones a Champions:

* además de ``EVs:`` se acepta ``SPs:``, por si el juego acaba exportando
  los Stat Points tal cual;
* los ``EVs:`` se convierten a SP redondeando hacia abajo (ver `sp.ev_to_sp`).

Los errores salen siempre como `PasteError`, con el número y el contenido de
la línea que falla. Nunca un traceback: el usuario está pegando texto a mano.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import ValidationError

from champions_coach.dex import Dex
from champions_coach.idioma import Nombres
from champions_coach.ids import to_id
from champions_coach.models import TEAM_SIZE_MAX, PokemonSet, StatTable, Team
from champions_coach.natures import NATURES, Stat
from champions_coach.sp import SP_STAT_MAX, ev_to_sp, sp_to_ev

MOVES_MAX: Final = 4

_STAT_BY_TOKEN: Final[dict[str, Stat]] = {
    "hp": "hp",
    "atk": "atk",
    "def": "def",
    "spa": "spa",
    "spd": "spd",
    "spe": "spe",
}

_STAT_LABEL: Final[dict[Stat, str]] = {
    "hp": "HP",
    "atk": "Atk",
    "def": "Def",
    "spa": "SpA",
    "spd": "SpD",
    "spe": "Spe",
}

_EV_KEYS: Final[frozenset[str]] = frozenset({"evs", "ev"})
_SP_KEYS: Final[frozenset[str]] = frozenset({"sps", "sp", "statpoints"})
_IGNORED_KEYS: Final[frozenset[str]] = frozenset(
    {"shiny", "happiness", "gigantamax", "dynamaxlevel", "pokeball", "ball", "hiddenpower"}
)

_GENDERS: Final[frozenset[str]] = frozenset({"M", "F", "N"})


class ExportNames(Nombres):
    """Los nombres de `idioma.Nombres`, con el porqué de usarlos aquí.

    > [!warning] Con identificadores, VGC Multi Calc no importa nada
    > Probado el 14-11-2026. `incineroar @ sitrusberry` no hace **nada**: ni
    > error ni aviso, se queda como estaba. Con `Incineroar @ Sitrus Berry`
    > importa perfecto, SPs incluidos.
    >
    > Showdown sí normaliza, y por eso el criterio parecía cumplido mirando
    > solo ahí. Son dos herramientas y solo una perdona.

    Se construyen desde la BD (`SqliteDex.display_names`). Sin ellos se
    escriben los identificadores, que es lo que había antes.

    > [!warning] Aquí los nombres van **siempre en inglés**
    > El paste es para otras herramientas, no para leerlo. Showdown no
    > importa un equipo con `Rayo`, así que quien llama pasa los nombres
    > ingleses pase lo que pase. El idioma elegido es cosa de la pantalla.
    """


_NATURE_RE: Final = re.compile(r"^(?P<nature>[A-Za-zÁÉÍÓÚáéíóú]+)\s+Nature$", re.IGNORECASE)
# El `(?![MFNmfn]\))` evita que "Garchomp (M)" se lea como mote "Garchomp" con
# especie "M": ahí el paréntesis es el género, no la especie.
_HEADER_RE: Final = re.compile(
    r"""^
    (?:
        (?P<nickname>.+?)\s+\((?![MFNmfn]\))(?P<species_in_parens>[^()]+)\)
      | (?P<species>.+?)
    )
    (?:\s+\((?P<gender>[MFNmfn])\))?
    (?:\s*@\s*(?P<item>.+?))?
    \s*$""",
    re.VERBOSE,
)


class PasteError(ValueError):
    """El paste no se puede interpretar. Lleva siempre la línea culpable."""

    def __init__(self, message: str, line_number: int | None = None, line: str = "") -> None:
        self.message = message
        self.line_number = line_number
        self.line = line
        if line_number is None:
            super().__init__(message)
        else:
            super().__init__(f"Línea {line_number}: {message}\n  > {line.strip()}")


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Lo que sale de `parse_team`.

    `warnings` recoge lo que se ha ignorado del paste (IVs, Tera, líneas
    desconocidas). No es un error: el equipo se puede analizar igual, pero el
    informe debe poder decir qué no se ha tenido en cuenta (RF-11, sección
    "Datos no disponibles").
    """

    team: Team
    warnings: tuple[str, ...] = ()


# --- Importar -------------------------------------------------------------


def _parse_header(line: str, numero: int) -> dict[str, str | None]:
    match = _HEADER_RE.match(line.strip())
    if match is None:  # pragma: no cover - el regex acepta casi todo
        raise PasteError("no entiendo la primera línea del Pokémon", numero, line)
    datos = match.groupdict()
    especie = datos["species_in_parens"] or datos["species"]
    if not especie or not to_id(especie):
        raise PasteError("falta el nombre de la especie", numero, line)
    genero = datos["gender"].upper() if datos["gender"] else None
    if genero is not None and genero not in _GENDERS:
        raise PasteError(f"género desconocido: {genero!r}", numero, line)
    return {
        "species": to_id(especie),
        "nickname": datos["nickname"].strip() if datos["nickname"] else None,
        "gender": genero,
        "item": to_id(datos["item"]) if datos["item"] else None,
    }


def _parse_spread(valor: str, numero: int, line: str, *, son_ev: bool) -> tuple[StatTable, bool]:
    """Devuelve el reparto y si una línea `EVs:` se ha leído como SP.

    > [!warning] La trampa de la etiqueta `EVs:`
    > Showdown escribe `EVs:` también en Champions, pero **los números que
    > pone son Stat Points**. Se ve en las estadísticas de Smogon, donde los
    > repartos salen como `Careful:32/0/14/0/20/0`: seis valores de 0 a 32 que
    > suman 66, no EVs.
    >
    > Convertir eso con `ev_to_sp` dividiría el reparto por ocho en silencio:
    > 32 PS se quedarían en 4. Por eso se mira el contenido, no la etiqueta:
    > si ningún valor pasa de 32 y el total no pasa de 66, son SP.
    >
    > Queda una ambigüedad real e inevitable: `EVs: 4 HP` encaja en las dos
    > lecturas. Se lee como SP y se avisa.
    """
    puntos: dict[str, int] = {}
    for trozo in valor.split("/"):
        trozo = trozo.strip()
        if not trozo:
            continue
        partes = trozo.split()
        if len(partes) != 2:
            raise PasteError(f"no entiendo {trozo!r}; esperaba algo como '252 Atk'", numero, line)
        crudo, token = partes
        if not crudo.isdigit():
            raise PasteError(f"{crudo!r} no es un número", numero, line)
        stat = _STAT_BY_TOKEN.get(token.lower())
        if stat is None:
            raise PasteError(
                f"stat desconocida: {token!r}; las válidas son {', '.join(_STAT_LABEL.values())}",
                numero,
                line,
            )
        if stat in puntos:
            raise PasteError(f"la stat {token!r} aparece dos veces", numero, line)
        puntos[stat] = int(crudo)

    if not son_ev:
        for nombre_stat, cantidad in puntos.items():
            if cantidad > SP_STAT_MAX:
                raise PasteError(
                    f"{cantidad} SP en {nombre_stat}: el máximo por stat es {SP_STAT_MAX}",
                    numero,
                    line,
                )
        return StatTable.model_validate(puntos), False

    parecen_sp = bool(puntos) and max(puntos.values()) <= SP_STAT_MAX and sum(puntos.values()) <= 66
    if parecen_sp:
        return StatTable.model_validate(puntos), True
    return StatTable.model_validate({k: ev_to_sp(v) for k, v in puntos.items()}), False


def _parse_block(
    lineas: list[tuple[int, str]], dex: Dex | None = None
) -> tuple[PokemonSet, list[str]]:
    numero_cabecera, cabecera = lineas[0]
    campos = _parse_header(cabecera, numero_cabecera)

    avisos: list[str] = []
    ability: str | None = None
    nature = "serious"
    level = 50
    sp = StatTable()
    moves: list[str] = []

    for numero, linea in lineas[1:]:
        texto = linea.strip()
        # Guion normal, en-dash y em-dash: hay editores y teclados de móvil que
        # sustituyen el guion del paste por una raya al copiar y pegar.
        if texto.startswith(("-", "–", "—")):  # noqa: RUF001
            if len(moves) == MOVES_MAX:
                raise PasteError(
                    f"más de {MOVES_MAX} movimientos en {campos['species']}", numero, linea
                )
            movimiento = texto[1:].strip()
            if not movimiento:
                raise PasteError("hay un guion sin movimiento detrás", numero, linea)
            moves.append(to_id(movimiento))
            continue

        if ":" in texto:
            clave_cruda, _, valor = texto.partition(":")
            clave = to_id(clave_cruda)
            valor = valor.strip()
            if clave == "ability":
                ability = to_id(valor)
            elif clave == "level":
                if not valor.isdigit():
                    raise PasteError(f"nivel inválido: {valor!r}", numero, linea)
                level = int(valor)
            elif clave in _EV_KEYS:
                sp, leido_como_sp = _parse_spread(valor, numero, linea, son_ev=True)
                if leido_como_sp:
                    avisos.append(
                        f"{campos['species']}: la línea `EVs:` se ha leído como Stat Points "
                        f"(ningún valor pasa de {SP_STAT_MAX} y suman {sp.total}); "
                        "es lo que escribe Showdown en Champions"
                    )
            elif clave in _SP_KEYS:
                sp, _ = _parse_spread(valor, numero, linea, son_ev=False)
            elif clave == "ivs":
                avisos.append(
                    f"{campos['species']}: se ignoran los IVs ({valor}); "
                    "en Champions todos los Pokémon tienen IVs perfectos"
                )
            elif clave == "teratype":
                avisos.append(f"{campos['species']}: se ignora el tipo Teracristal ({valor})")
            elif clave in _IGNORED_KEYS:
                pass
            else:
                avisos.append(f"{campos['species']}: línea ignorada, no sé qué es ({texto})")
            continue

        match = _NATURE_RE.match(texto)
        if match is not None:
            candidata = match.group("nature").lower()
            if candidata not in NATURES:
                # Puede venir en espanol (`Firme Nature`). Solo se sabe con la
                # BD delante; sin ella sigue siendo un error, como antes.
                resolver = getattr(dex, "resolve_name", None)
                resuelta = resolver("natures", candidata) if resolver else None
                if resuelta is None:
                    raise PasteError(
                        f"naturaleza desconocida: {match.group('nature')!r}", numero, linea
                    )
                candidata = resuelta
            nature = candidata
            continue

        avisos.append(f"{campos['species']}: línea ignorada, no sé qué es ({texto})")

    try:
        conjunto = PokemonSet(
            species=campos["species"] or "",
            nickname=campos["nickname"],
            item=campos["item"],
            ability=ability,
            nature=nature,
            sp=sp,
            moves=tuple(moves),
            level=level,
            gender=campos["gender"],
        )
    except ValidationError as exc:
        raise PasteError(str(exc), numero_cabecera, cabecera) from exc
    return conjunto, avisos


def _resolver_nombres(conjunto: PokemonSet, dex: Dex) -> PokemonSet:
    """Pasa los nombres del set a identificadores de verdad, en los dos idiomas.

    Sin esto un paste escrito en español entra con basura: `- Rayo` se
    queda en `rayo`, que no es ningún movimiento, y el equipo se declara
    ilegal por un movimiento que sí existe. Lo que no se reconoce se deja
    como estaba, para que el informe de legalidad se queje de ello con el
    nombre que escribió quien lo escribió.
    """
    cambios: dict[str, object] = {
        "species": dex.resolve_species(conjunto.species) or conjunto.species
    }
    resolver = getattr(dex, "resolve_name", None)
    if resolver is not None:
        if conjunto.item:
            cambios["item"] = resolver("items", conjunto.item) or conjunto.item
        if conjunto.ability:
            cambios["ability"] = resolver("abilities", conjunto.ability) or conjunto.ability
        if conjunto.nature:
            cambios["nature"] = resolver("natures", conjunto.nature) or conjunto.nature
        cambios["moves"] = tuple(resolver("moves", m) or m for m in conjunto.moves)
    return conjunto.model_copy(update=cambios)


def parse_team(text: str, *, regulation: str, dex: Dex | None = None) -> ParseResult:
    """Convierte un paste de Showdown en un `Team`. RF-01.

    No comprueba legalidad: de eso va RF-04. Aquí solo se mira que el texto
    tenga sentido como paste.

    Con un `dex` delante, el nombre de la especie se resuelve contra él. Sin
    eso, el nombre se normaliza a secas, y **el nombre para mostrar no
    siempre vuelve a su propio identificador**: `Mega Floette` da
    `megafloette` y la BD lo guarda como `floettemega`. Le pasa a las 96
    Megas, así que un paste escrito por la propia app —`export_set` usa el
    nombre para mostrar— no se podía volver a leer. Salían todas como si no
    estuvieran en el roster.

    >>> resultado = parse_team("Garchomp @ Life Orb\\nAdamant Nature", regulation="M-C")
    >>> resultado.team.members[0].species, resultado.team.members[0].item
    ('garchomp', 'lifeorb')
    """
    bloques: list[list[tuple[int, str]]] = []
    actual: list[tuple[int, str]] = []
    for numero, linea in enumerate(text.splitlines(), start=1):
        if linea.strip():
            actual.append((numero, linea))
        elif actual:
            bloques.append(actual)
            actual = []
    if actual:
        bloques.append(actual)

    if not bloques:
        raise PasteError("el paste está vacío")
    if len(bloques) > TEAM_SIZE_MAX:
        raise PasteError(
            f"el paste trae {len(bloques)} Pokémon y un equipo son como mucho {TEAM_SIZE_MAX}",
            bloques[TEAM_SIZE_MAX][0][0],
            bloques[TEAM_SIZE_MAX][0][1],
        )

    miembros: list[PokemonSet] = []
    avisos: list[str] = []
    for bloque in bloques:
        conjunto, avisos_bloque = _parse_block(bloque, dex)
        if dex is not None:
            conjunto = _resolver_nombres(conjunto, dex)
        miembros.append(conjunto)
        avisos.extend(avisos_bloque)

    return ParseResult(
        team=Team(regulation=regulation, members=tuple(miembros)),
        warnings=tuple(avisos),
    )


# --- Exportar -------------------------------------------------------------


def export_set(
    conjunto: PokemonSet,
    *,
    stats: Literal["ev", "sp"] = "sp",
    names: ExportNames | None = None,
) -> str:
    """Devuelve el bloque de paste de un solo Pokémon. RF-02.

    > [!warning] En Champions, `EVs:` lleva **Stat Points**
    > Comprobado en el código del teambuilder de Showdown (13-11-2026):
    > `usesStatPoints = format.includes('champions')`, y con eso
    > `supportsEVs` pasa a ser **falso**; el tope por stat es 32, el total 66
    > y la etiqueta que enseña es "Points". Los Stat Points viven en el mismo
    > campo `evs`, que es por lo que el paste los escribe bajo `EVs:`.
    >
    > Mi primera versión convertía a EVs de verdad y sacaba
    > `EVs: 12 HP / 252 Atk / 252 Spe`: **516**, por encima del tope de 508 de
    > la saga, y en Champions directamente ilegible — se leería como 516 Stat
    > Points. Un paste roto que *parecía* correcto.

    Por eso el valor por defecto es ``stats="sp"``: los números tal cual, bajo
    la etiqueta `EVs:`, que es lo que Showdown escribe y lo único que su
    importador reconoce.

    ``stats="ev"`` convierte a EVs de verdad. Sirve para herramientas que
    esperen el sistema de la saga principal (el servicio de cálculo de RF-18),
    **no** para pegar en Showdown: el total puede pasar de 508.

    >>> from champions_coach.models import PokemonSet, StatTable
    >>> print(export_set(PokemonSet(species="garchomp", item="lifeorb",
    ...                             nature="adamant", sp=StatTable(atk=32))))
    garchomp @ lifeorb
    Level: 50
    EVs: 32 Atk
    Adamant Nature
    >>> "252 Atk" in export_set(PokemonSet(species="garchomp",
    ...                                    sp=StatTable(atk=32)), stats="ev")
    True
    """
    etiquetas = names or ExportNames()
    especie = etiquetas.especie(conjunto.species)
    cabecera = especie
    if conjunto.nickname:
        cabecera = f"{conjunto.nickname} ({especie})"
    if conjunto.gender:
        cabecera += f" ({conjunto.gender})"
    if conjunto.item:
        cabecera += f" @ {etiquetas.objeto(conjunto.item)}"

    lineas = [cabecera]
    if conjunto.ability:
        lineas.append(f"Ability: {etiquetas.habilidad(conjunto.ability)}")
    lineas.append(f"Level: {conjunto.level}")

    trozos = [
        f"{sp_to_ev(conjunto.sp[stat]) if stats == 'ev' else conjunto.sp[stat]} {etiqueta}"
        for stat, etiqueta in _STAT_LABEL.items()
        if conjunto.sp[stat] > 0
    ]
    if trozos:
        # Siempre `EVs:`, también con Stat Points: es la etiqueta que Showdown
        # escribe y la única que su importador reconoce.
        lineas.append(f"EVs: {' / '.join(trozos)}")

    lineas.append(f"{conjunto.nature.capitalize()} Nature")
    lineas.extend(f"- {etiquetas.movimiento(m)}" for m in conjunto.moves)
    return "\n".join(lineas)


def export_team(
    equipo: Team,
    *,
    stats: Literal["ev", "sp"] = "sp",
    names: ExportNames | None = None,
) -> str:
    """Devuelve el paste completo de un equipo. RF-02.

    Pásale `names` (de `SqliteDex.display_names`) para que el paste lleve
    nombres para mostrar: sin ellos, VGC Multi Calc no importa nada.
    """
    return "\n\n".join(export_set(miembro, stats=stats, names=names) for miembro in equipo.members)
