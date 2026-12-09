"""Probar un cambio sin aplicarlo. RF-15.

Es la diferencia entre "esto debería ayudar" y "esto ayuda": se aplica el
cambio **a una copia**, se vuelven a ejecutar los cuatro informes y se compara.
Lo que sale no es una opinión, es un diff.

Lo importante es que mira **las dos direcciones**. Una recomendación que
arregla la debilidad a Tierra y de paso te deja sin control de velocidad no es
una buena recomendación, y el único modo de saberlo es volver a calcularlo
todo. Por eso `broken` está al mismo nivel que `fixed`.

El equipo original no se toca: `apply` devuelve uno nuevo.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from champions_coach.db import SqliteDex
from champions_coach.idioma import Nombres
from champions_coach.legality import LegalityReport, validate_team
from champions_coach.meta import MetaStats
from champions_coach.models import PokemonSet, StatTable, Team
from champions_coach.regulation import Regulation
from champions_coach.reports.meta import MetaReport, meta_report
from champions_coach.reports.roles import RoleReport, role_report
from champions_coach.reports.types import TypeReport, type_report

COMPARTIDA_MIN = 2
MOVES_MAX = 4
STATS_ORDER = ("hp", "atk", "def", "spa", "spd", "spe")


class Change(BaseModel):
    """Un cambio propuesto sobre un miembro del equipo.

    Todo es opcional menos a quién afecta: se puede cambiar solo el objeto, o
    sustituir la especie entera.
    """

    model_config = ConfigDict(frozen=True)

    member: int = Field(ge=0, description="Índice del miembro, empezando en 0")
    species: str | None = Field(default=None, description="Sustituir por otra especie")
    item: str | None = None
    ability: str | None = None
    nature: str | None = None
    add_moves: tuple[str, ...] = ()
    remove_moves: tuple[str, ...] = ()
    sp: StatTable | None = None

    def describe(self) -> str:
        partes = []
        if self.species:
            partes.append(f"cambiar por {self.species}")
        if self.item:
            partes.append(f"objeto {self.item}")
        if self.ability:
            partes.append(f"habilidad {self.ability}")
        if self.nature:
            partes.append(f"naturaleza {self.nature}")
        if self.add_moves:
            partes.append(f"+{', '.join(self.add_moves)}")
        if self.remove_moves:
            partes.append(f"-{', '.join(self.remove_moves)}")
        if self.sp:
            partes.append("nuevo reparto")
        return f"miembro {self.member}: " + (", ".join(partes) or "nada")


class ChangeReport(BaseModel):
    """El diff de aplicar un cambio."""

    model_config = ConfigDict(frozen=True)

    change: str
    illegal: tuple[str, ...] = ()
    """Infracciones **nuevas**. Si hay, va antes que nada."""

    fixed: tuple[str, ...] = ()
    broken: tuple[str, ...] = ()
    unchecked: tuple[str, ...] = ()

    @property
    def makes_illegal(self) -> bool:
        return bool(self.illegal)

    @property
    def is_improvement(self) -> bool:
        """Arregla algo, no rompe nada y no deja el equipo ilegal."""
        return bool(self.fixed) and not self.broken and not self.illegal

    @property
    def is_neutral(self) -> bool:
        return not self.fixed and not self.broken and not self.illegal

    def verdict(self) -> str:
        if self.illegal:
            return "deja el equipo ilegal"
        if self.is_neutral:
            return "no cambia nada medible"
        if self.is_improvement:
            return "mejora sin romper nada"
        if not self.fixed:
            return "solo empeora"
        return "mejora unas cosas y empeora otras"


class ChangeError(ValueError):
    """El cambio no se puede aplicar."""


def apply_change(
    team: Team,
    change: Change,
    dex: SqliteDex | None = None,
    stats: MetaStats | None = None,
) -> Team:
    """Devuelve un equipo **nuevo** con el cambio aplicado.

    El de entrada no se toca: es la condición de RF-15 para poder probar sin
    comprometerse.

    > [!warning] Sustituir una especie NO conserva el set del anterior
    > La primera versión sí lo hacía, y el resultado fue que el agente probó
    > cinco sustituciones seguidas y las cinco salieron ilegales: le estaba
    > poniendo a Salamence los movimientos de Kingambit.
    >
    > "Cambia Kingambit por Salamence" nunca significa "y que mantenga Golpe
    > Bajo". Ahora, al cambiar de especie, el set se rellena con **el más
    > usado de esa especie en el meta**, que es lo que una persona quiere
    > decir. Si no hay datos de uso, se queda sin movimientos y el informe de
    > legalidad lo dirá.
    """
    if change.member >= len(team.members):
        raise ChangeError(
            f"el equipo tiene {len(team.members)} miembros; no hay un miembro {change.member}"
        )
    original = team.members[change.member]
    cambia_especie = change.species is not None

    especie = original.species
    if change.species is not None:
        resuelta = dex.resolve_species(change.species) if dex else None
        especie = resuelta or change.species

    if cambia_especie:
        base = most_used_set(especie, stats)
    else:
        base = PokemonSet(
            species=especie,
            nickname=original.nickname,
            item=original.item,
            ability=original.ability,
            nature=original.nature,
            sp=original.sp,
            moves=original.moves,
            level=original.level,
            gender=original.gender,
        )

    movimientos = _combinar_movimientos(base.moves, change)

    try:
        nuevo = PokemonSet(
            species=especie,
            nickname=base.nickname,
            item=change.item if change.item is not None else base.item,
            ability=change.ability if change.ability is not None else base.ability,
            nature=change.nature if change.nature is not None else base.nature,
            sp=change.sp if change.sp is not None else base.sp,
            moves=tuple(movimientos),
            level=original.level,
            gender=base.gender,
        )
    except ValidationError as exc:
        # El modelo tiene que poder entender qué ha hecho mal; un volcado de
        # Pydantic con "Tuple should have at most 4 items" no le sirve.
        raise ChangeError(f"ese cambio no da un set válido: {_resumen(exc)}") from exc
    miembros = list(team.members)
    miembros[change.member] = nuevo
    return Team(regulation=team.regulation, members=tuple(miembros))


def _combinar_movimientos(base: tuple[str, ...], change: Change) -> list[str]:
    """Junta los movimientos del set base con los que pide el cambio.

    > [!warning] Un set son cuatro movimientos, no "los que salgan"
    > El agente pidió sustituir una especie **y** añadirle movimientos. El
    > código sumaba los cuatro del meta a los tres pedidos y salían siete, que
    > el modelo rechazaba con un error de validación ilegible.
    >
    > Ahora **lo pedido manda** y el set base solo rellena lo que quede. Es lo
    > que querría cualquiera: si pides Viento Afín, lo raro sería que se
    > cayera para dejar sitio a lo que traía de serie.
    """
    pedidos: list[str] = []
    for movimiento in change.add_moves:
        if movimiento not in pedidos and movimiento not in change.remove_moves:
            pedidos.append(movimiento)
    if len(pedidos) > MOVES_MAX:
        raise ChangeError(f"has pedido {len(pedidos)} movimientos y un set solo tiene {MOVES_MAX}")
    hueco = MOVES_MAX - len(pedidos)
    resto = [m for m in base if m not in change.remove_moves and m not in pedidos]
    return [*resto[:hueco], *pedidos]


def _resumen(exc: ValidationError) -> str:
    primero = exc.errors()[0]
    sitio = ".".join(str(x) for x in primero["loc"]) or "(raíz)"
    return f"{sitio}: {primero['msg']}"


def most_used_set(species_id: str, stats: MetaStats | None) -> PokemonSet:
    """El set más visto de esa especie, o uno vacío si no hay datos.

    Lo usan dos sitios: sustituir una especie (aquí al lado) y el botón de la
    web que rellena un hueco. **Son el mismo set a propósito**: lo que te
    propone el consejero y lo que te pone el botón no pueden discrepar.
    """
    if stats is None or not stats.available or stats.entry(species_id) is None:
        return PokemonSet(species=species_id)
    habilidades = stats.options(species_id, "ability", limit=1)
    objetos = stats.options(species_id, "item", limit=1)
    movimientos = stats.options(species_id, "move", limit=MOVES_MAX)
    repartos = stats.options(species_id, "spread", limit=1)

    naturaleza, puntos = "serious", StatTable()
    if repartos:
        nombre, _, valores = repartos[0].value.partition(":")
        naturaleza = nombre.lower()
        trozos = [int(v) for v in valores.split("/")] if valores else []
        if len(trozos) == len(STATS_ORDER):
            puntos = StatTable.model_validate(dict(zip(STATS_ORDER, trozos, strict=True)))
    return PokemonSet(
        species=species_id,
        item=objetos[0].value if objetos else None,
        ability=habilidades[0].value if habilidades else None,
        nature=naturaleza,
        sp=puntos,
        moves=tuple(o.value for o in movimientos),
    )


class _Fotografia:
    """Los cuatro informes de un equipo, para poder compararlos."""

    def __init__(
        self,
        team: Team,
        dex: SqliteDex,
        stats: MetaStats,
        regulation: Regulation,
        top: int,
        today: date | None,
        names: Nombres | None = None,
    ) -> None:
        self.legalidad: LegalityReport = validate_team(
            team,
            regulation,
            dex=dex,
            today=today,
            roster_regulation=dex.roster_regulation(),
            names=names,
        )
        self.tipos: TypeReport = type_report(team, dex)
        self.roles: RoleReport = role_report(team, dex=dex)
        self.meta: MetaReport = meta_report(team, dex, stats, top=top)


def check_change(
    team: Team,
    change: Change,
    dex: SqliteDex,
    stats: MetaStats,
    regulation: Regulation,
    *,
    top: int = 15,
    today: date | None = None,
    names: Nombres | None = None,
) -> ChangeReport:
    """Aplica el cambio a una copia y devuelve qué arregla y qué rompe. RF-15."""
    despues_equipo = apply_change(team, change, dex, stats)
    antes = _Fotografia(team, dex, stats, regulation, top, today, names)
    despues = _Fotografia(despues_equipo, dex, stats, regulation, top, today, names)

    ilegal = _nuevas_infracciones(antes.legalidad, despues.legalidad)
    arregla: list[str] = []
    rompe: list[str] = []

    _diff_legalidad(antes, despues, arregla)
    _diff_tipos(antes.tipos, despues.tipos, arregla, rompe)
    _diff_roles(antes.roles, despues.roles, arregla, rompe)
    _diff_meta(antes.meta, despues.meta, arregla, rompe)

    pendientes = tuple(
        dict.fromkeys(
            [
                *despues.legalidad.unchecked,
                *despues.tipos.unchecked,
                *despues.roles.unchecked,
                *despues.meta.unchecked,
            ]
        )
    )
    return ChangeReport(
        change=change.describe(),
        illegal=ilegal,
        fixed=tuple(arregla),
        broken=tuple(rompe),
        unchecked=pendientes,
    )


def _nuevas_infracciones(antes: LegalityReport, despues: LegalityReport) -> tuple[str, ...]:
    previas = {v.message for v in antes.violations}
    return tuple(v.message for v in despues.violations if v.message not in previas)


def _diff_legalidad(antes: _Fotografia, despues: _Fotografia, arregla: list[str]) -> None:
    posteriores = {v.message for v in despues.legalidad.violations}
    for violacion in antes.legalidad.violations:
        if violacion.message not in posteriores:
            arregla.append(f"deja de incumplir: {violacion.message}")


def _debilidades(informe: TypeReport) -> dict[str, int]:
    return {e.type_es: e.count for e in informe.shared_weaknesses(COMPARTIDA_MIN)}


def _diff_tipos(
    antes: TypeReport, despues: TypeReport, arregla: list[str], rompe: list[str]
) -> None:
    previas, posteriores = _debilidades(antes), _debilidades(despues)
    for tipo in sorted(set(previas) | set(posteriores)):
        antes_n, despues_n = previas.get(tipo, 0), posteriores.get(tipo, 0)
        if despues_n < antes_n:
            arregla.append(f"debilidad compartida a {tipo}: {antes_n} → {despues_n} miembros")
        elif despues_n > antes_n:
            rompe.append(f"debilidad compartida a {tipo}: {antes_n} → {despues_n} miembros")

    sin_antes, sin_despues = set(antes.uncovered), set(despues.uncovered)
    nombres = {c.type: c.type_es for c in despues.coverage}
    for tipo in sorted(sin_antes - sin_despues):
        arregla.append(f"ahora cubres ofensivamente {nombres.get(tipo, tipo)}")
    for tipo in sorted(sin_despues - sin_antes):
        rompe.append(f"te quedas sin cobertura ofensiva de {nombres.get(tipo, tipo)}")


def _diff_roles(
    antes: RoleReport, despues: RoleReport, arregla: list[str], rompe: list[str]
) -> None:
    nombres = {c.role: c.name_es for c in despues.coverage}
    faltaban, faltan = set(antes.missing), set(despues.missing)
    for rol in sorted(faltaban - faltan):
        arregla.append(f"cubres un rol que te faltaba: {nombres.get(rol, rol)}")
    for rol in sorted(faltan - faltaban):
        rompe.append(f"te quedas sin un rol que tenías: {nombres.get(rol, rol)}")


def _diff_meta(
    antes: MetaReport, despues: MetaReport, arregla: list[str], rompe: list[str]
) -> None:
    previas = {t.species: t for t in antes.unanswered}
    posteriores = {t.species: t for t in despues.unanswered}
    for species_id in sorted(previas.keys() - posteriores.keys()):
        amenaza = previas[species_id]
        arregla.append(f"ya tienes respuesta para {amenaza.name} ({amenaza.usage:.1%})")
    for species_id in sorted(posteriores.keys() - previas.keys()):
        amenaza = posteriores[species_id]
        rompe.append(f"te quedas sin respuesta para {amenaza.name} ({amenaza.usage:.1%})")
