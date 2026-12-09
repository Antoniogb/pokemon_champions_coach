"""Legalidad de un equipo en una regulación. RF-04.

`validate_team` **no lanza excepciones ni bloquea nada**: devuelve un informe.
Analizar un equipo ilegal es el caso normal, no el raro — estás montándolo y
todavía no cuadra.

El informe separa tres cosas que no se deben mezclar:

* `violations` — infracciones de verdad, con su motivo.
* `unchecked` — lo que **no se ha podido comprobar** porque faltan datos.
  Va a la sección "Datos no disponibles" del informe (RF-11). Que no haya
  infracciones no significa que el equipo sea legal si esta lista no está
  vacía.
* `notes` — avisos de contexto, como que la regulación ya ha caducado.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from champions_coach.dex import Dex
from champions_coach.idioma import Nombres
from champions_coach.models import PokemonSet, Team
from champions_coach.natures import STATS
from champions_coach.regulation import Regulation

ViolationCode = Literal[
    "team_too_small",
    "team_too_big",
    "species_banned",
    "species_unknown",
    "species_duplicated",
    "item_duplicated",
    "item_banned",
    "move_not_learned",
    "move_duplicated",
    "moves_too_few",
    "moves_too_many",
    "sp_total",
    "sp_stat",
    "level",
]


@dataclass(frozen=True, slots=True)
class Violation:
    """Una infracción concreta, ya redactada para enseñársela al usuario."""

    code: ViolationCode
    message: str
    member: int | None = None
    """Índice del miembro (0-5), o `None` si la infracción es del equipo entero."""

    species: str | None = None


@dataclass(frozen=True, slots=True)
class LegalityReport:
    """Resultado de `validate_team`."""

    violations: tuple[Violation, ...] = ()
    unchecked: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def is_legal(self) -> bool:
        """Sin infracciones **conocidas**.

        Ojo: con `unchecked` no vacío esto es "no he visto nada malo", no
        "es legal". Para decir legal de verdad hace falta `is_verified`.
        """
        return not self.violations

    @property
    def is_verified(self) -> bool:
        """Sin infracciones y sin nada pendiente de comprobar."""
        return not self.violations and not self.unchecked

    def codes(self) -> tuple[ViolationCode, ...]:
        return tuple(v.code for v in self.violations)


@dataclass(slots=True)
class _Acumulador:
    violations: list[Violation] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    names: Nombres = field(default_factory=Nombres)
    """Para escribir los mensajes con nombres y no con identificadores.

    Viaja aquí porque el acumulador ya llega a todas las comprobaciones;
    pasarlo aparte habría sido un argumento más en nueve firmas.
    """

    def add(self, violation: Violation) -> None:
        self.violations.append(violation)

    def pending(self, motivo: str) -> None:
        """Apunta algo que no se ha podido comprobar, sin repetirlo."""
        if motivo not in self.unchecked:
            self.unchecked.append(motivo)


def _label(miembro: PokemonSet, nombres: Nombres) -> str:
    nombre = nombres.especie(miembro.species)
    if miembro.nickname:
        return f"{miembro.nickname} ({nombre})"
    return nombre


def _check_team_size(team: Team, reg: Regulation, acc: _Acumulador) -> None:
    if len(team) < reg.limits.team_size_min:
        acc.add(
            Violation(
                code="team_too_small",
                message=(
                    f"el equipo tiene {len(team)} Pokémon y la regulación pide "
                    f"al menos {reg.limits.team_size_min}"
                ),
            )
        )
    if len(team) > reg.limits.team_size_max:
        acc.add(
            Violation(
                code="team_too_big",
                message=(
                    f"el equipo tiene {len(team)} Pokémon y el máximo son "
                    f"{reg.limits.team_size_max}"
                ),
            )
        )


def _check_clauses(team: Team, reg: Regulation, acc: _Acumulador) -> None:
    if reg.clauses.species:
        for especie, indices in _duplicados(m.species for m in team.members).items():
            acc.add(
                Violation(
                    code="species_duplicated",
                    message=(
                        f"{especie} aparece {len(indices)} veces y la regulación "
                        "no permite repetir especie"
                    ),
                    member=indices[1],
                    species=especie,
                )
            )
    if reg.clauses.item:
        objetos = (m.item for m in team.members)
        for objeto, indices in _duplicados(objetos).items():
            acc.add(
                Violation(
                    code="item_duplicated",
                    message=(
                        f"{objeto} lo llevan {len(indices)} Pokémon y la regulación "
                        "no permite repetir objeto"
                    ),
                    member=indices[1],
                )
            )


def _duplicados(valores: Iterable[str | None]) -> dict[str, list[int]]:
    posiciones: dict[str, list[int]] = {}
    for indice, valor in enumerate(valores):
        if valor is None:
            continue
        posiciones.setdefault(valor, []).append(indice)
    return {valor: indices for valor, indices in posiciones.items() if len(indices) > 1}


def _check_spread(miembro: PokemonSet, indice: int, reg: Regulation, acc: _Acumulador) -> None:
    for stat in STATS:
        puntos = miembro.sp[stat]
        if puntos > reg.limits.sp_stat_max:
            acc.add(
                Violation(
                    code="sp_stat",
                    message=(
                        f"{_label(miembro, acc.names)} tiene {puntos} SP en {stat} y el máximo "
                        f"por stat es {reg.limits.sp_stat_max}"
                    ),
                    member=indice,
                    species=miembro.species,
                )
            )
    total = miembro.sp.total
    if total > reg.limits.sp_total_max:
        acc.add(
            Violation(
                code="sp_total",
                message=(
                    f"{_label(miembro, acc.names)} reparte {total} SP y el máximo son "
                    f"{reg.limits.sp_total_max} ({total - reg.limits.sp_total_max} de más)"
                ),
                member=indice,
                species=miembro.species,
            )
        )


def _check_moves(
    miembro: PokemonSet, indice: int, reg: Regulation, dex: Dex | None, acc: _Acumulador
) -> None:
    if len(miembro.moves) < reg.limits.moves_min:
        acc.add(
            Violation(
                code="moves_too_few",
                message=(
                    f"{_label(miembro, acc.names)} tiene {len(miembro.moves)} movimientos y "
                    f"la regulación pide al menos {reg.limits.moves_min}"
                ),
                member=indice,
                species=miembro.species,
            )
        )
    if len(miembro.moves) > reg.limits.moves_max:
        acc.add(
            Violation(
                code="moves_too_many",
                message=(
                    f"{_label(miembro, acc.names)} tiene {len(miembro.moves)} movimientos y "
                    f"el máximo son {reg.limits.moves_max}"
                ),
                member=indice,
                species=miembro.species,
            )
        )
    for movimiento, indices in _duplicados(miembro.moves).items():
        acc.add(
            Violation(
                code="move_duplicated",
                message=(
                    f"{_label(miembro, acc.names)} lleva "
                    f"{acc.names.movimiento(movimiento)} {len(indices)} veces"
                ),
                member=indice,
                species=miembro.species,
            )
        )

    if dex is None:
        if miembro.moves:
            acc.pending("no hay BD cargada: no se ha comprobado que los movimientos se aprendan")
        return
    for movimiento in miembro.moves:
        aprende = dex.learns(miembro.species, movimiento)
        if aprende is None:
            acc.pending(
                f"no hay learnset de {acc.names.especie(miembro.species)}: "
                "no se ha comprobado que aprenda sus movimientos"
            )
        elif not aprende:
            acc.add(
                Violation(
                    code="move_not_learned",
                    message=(
                        f"{_label(miembro, acc.names)} no aprende "
                        f"{acc.names.movimiento(movimiento)}"
                    ),
                    member=indice,
                    species=miembro.species,
                )
            )


def _sin_roster(especie: str, reg: Regulation, roster: str | None) -> str:
    """Por qué no está, sin acusar a quien no tiene la culpa.

    Si la BD se construyó con la regulación activa, no está y punto. Si se
    construyó con una anterior —lo que pasa durante los días que van desde
    que sale una regulación hasta que publican su delta—, decir que "no está
    en Champions" sería falso: puede estar perfectamente, y ser el roster el
    que va por detrás. Esto se nota, por ejemplo, con Heatran los primeros
    días de M-D.
    """
    if roster and roster.lower() != reg.id.lower():
        return (
            f"{especie} no está en el roster de {roster.upper()}, que es con el que está "
            f"construida la base de datos. Puede que sí entre en {reg.id}: sus datos "
            "todavía no están publicados"
        )
    return f"{especie} no está en el roster de Champions"


def _check_species(
    miembro: PokemonSet,
    indice: int,
    reg: Regulation,
    dex: Dex | None,
    acc: _Acumulador,
    roster: str | None = None,
) -> None:
    if dex is None:
        acc.pending("no hay BD cargada: no se ha comprobado que las especies existan")
    elif not dex.knows_species(miembro.species):
        acc.add(
            Violation(
                code="species_unknown",
                message=_sin_roster(acc.names.especie(miembro.species), reg, roster),
                member=indice,
                species=miembro.species,
            )
        )

    if not reg.species.loaded:
        # Solo es un hueco de verdad si el roster de la BD no es el de esta
        # regulación: entonces no hay nada que diga qué entra y qué no. Si
        # la BD trae el roster bueno —porque su delta está publicado o
        # porque viene de Showdown—, la comprobación de arriba ya es la
        # comprobación, y avisar de lo contrario sería asustar en falso.
        if roster:
            acc.pending(
                f"la regulación {reg.id} todavía no tiene cargada su lista de especies: "
                "no se ha comprobado qué está permitido"
            )
    elif not reg.species.allows(miembro.species):
        acc.add(
            Violation(
                code="species_banned",
                message=(
                    f"{acc.names.especie(miembro.species)} no está permitido "
                    f"en la regulación {reg.id}"
                ),
                member=indice,
                species=miembro.species,
            )
        )


def _prohibidos_del_dex(dex: Dex | None) -> frozenset[str] | None:
    """Los objetos prohibidos según los datos, o `None` si no se sabe.

    Un `Dex` de antes de que esto existiera no tiene el método; no es motivo
    para reventar un informe, solo para no saber.
    """
    if dex is None:
        return None
    obtener = getattr(dex, "banned_items", None)
    if obtener is None:
        return None
    prohibidos: frozenset[str] | None = obtener()
    return prohibidos


def _check_item(
    miembro: PokemonSet,
    indice: int,
    reg: Regulation,
    acc: _Acumulador,
    dex: Dex | None = None,
) -> None:
    if miembro.item is None:
        return
    # El TOML manda si alguien se ha molestado en escribirlo; si no, los
    # datos. Es el mismo orden que con las especies, y por lo mismo: la
    # fuente de la que se construyó la BD sabe qué prohíbe la regulación,
    # un fichero a mano solo sabe lo que le hayan puesto.
    prohibidos = reg.items.banned if reg.items.loaded else _prohibidos_del_dex(dex)
    if prohibidos is None:
        acc.pending(
            f"la regulación {reg.id} todavía no tiene cargada su lista de objetos: "
            "no se ha comprobado que los objetos estén permitidos"
        )
    elif miembro.item in prohibidos:
        acc.add(
            Violation(
                code="item_banned",
                message=(
                    f"{acc.names.objeto(miembro.item or '')} no está permitido "
                    f"en la regulación {reg.id}"
                ),
                member=indice,
                species=miembro.species,
            )
        )


def _check_level(miembro: PokemonSet, indice: int, reg: Regulation, acc: _Acumulador) -> None:
    if miembro.level != reg.level:
        acc.add(
            Violation(
                code="level",
                message=(
                    f"{_label(miembro, acc.names)} está a nivel {miembro.level} y en "
                    f"{reg.id} se juega a nivel {reg.level}"
                ),
                member=indice,
                species=miembro.species,
            )
        )


def validate_team(
    team: Team,
    regulation: Regulation,
    *,
    dex: Dex | None = None,
    today: date | None = None,
    roster_regulation: str | None = None,
    names: Nombres | None = None,
) -> LegalityReport:
    """Comprueba un equipo contra una regulación. RF-04.

    `dex` es opcional a propósito: sin BD se comprueba todo lo que no la
    necesita (SP, nivel, cláusulas, número de movimientos) y lo demás se
    apunta en `unchecked` en vez de darlo por bueno.

    Nunca lanza una excepción por un equipo malo: eso es un informe, no un
    error de programa.
    """
    acc = _Acumulador(names=names if names is not None else Nombres())

    if today is not None and regulation.expired_on(today):
        acc.notes.append(
            f"la regulación {regulation.id} caducó el "
            f"{regulation.valid_until:%d/%m/%Y}: puede que ya no sea la vigente"
        )

    _check_team_size(team, regulation, acc)
    _check_clauses(team, regulation, acc)

    for indice, miembro in enumerate(team.members):
        _check_species(miembro, indice, regulation, dex, acc, roster_regulation)
        _check_item(miembro, indice, regulation, acc, dex)
        _check_level(miembro, indice, regulation, acc)
        _check_spread(miembro, indice, regulation, acc)
        _check_moves(miembro, indice, regulation, dex, acc)

    return LegalityReport(
        violations=tuple(acc.violations),
        unchecked=tuple(acc.unchecked),
        notes=tuple(acc.notes),
    )
