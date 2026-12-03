"""Team preview: qué cuatro llevar contra ese equipo. RF-21.

En VGC se enseñan seis y se juegan cuatro, y esa elección se hace en un
minuto mirando seis Pokémon rivales. Esto cruza tus seis con los suyos y
ordena los tuyos por cómo les va.

> [!warning] Esto **no simula el combate**
> Cuenta golpes: cuántos necesitas tú para tumbarle y cuántos necesita él,
> y quién mueve antes. No hay cambios, ni Protección, ni posicionamiento en
> dobles, ni estados, ni el compañero de al lado — que en dobles es media
> partida. Sirve para **descartar lo que claramente no funciona** y para ver
> de dónde viene el peligro, no para decidir por ti.
>
> Por eso la rejilla entera se enseña junto al resultado: el número de arriba
> es un resumen de lo de abajo, y lo de abajo se puede mirar.

El criterio, dicho en una línea: ganas el cruce si le tumbas en menos golpes
de los que él necesita para tumbarte a ti, y con los mismos golpes gana el
que mueve antes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Literal

from champions_coach.damage import Campo, Combatiente, calculate
from champions_coach.dex import Dex
from champions_coach.models import PokemonSet, Species
from champions_coach.speeds import final_speed

Veredicto = Literal["gano", "pierdo", "justo"]


@dataclass(frozen=True, slots=True)
class Golpe:
    """El mejor ataque de uno contra el otro."""

    move: str
    move_name: str
    move_type: str
    percent: float
    hits: int
    """Golpes para tumbar en el peor caso. 0 = no le tumba nunca."""


@dataclass(frozen=True, slots=True)
class Cruce:
    """Uno de los tuyos contra uno de los suyos."""

    mine: str
    theirs: str
    outgoing: Golpe | None
    incoming: Golpe | None
    my_speed: int
    their_speed: int
    verdict: Veredicto

    @property
    def i_move_first(self) -> bool | None:
        """`None` si empatáis: ahí es una moneda al aire."""
        if self.my_speed == self.their_speed:
            return None
        return self.my_speed > self.their_speed


@dataclass(frozen=True, slots=True)
class Puesto:
    """Cómo le va a uno de los tuyos contra el equipo entero."""

    species: str
    wins: int
    losses: int
    evens: int

    @property
    def score(self) -> int:
        return self.wins - self.losses


@dataclass(frozen=True, slots=True)
class Apertura:
    """Una pareja de salida, y qué le pasa enfrente.

    Las cuatro listas son identificadores de **sus** Pokémon, y entre las
    cuatro está el motivo entero: no hay ninguna valoración que no se pueda
    comprobar mirando la rejilla.
    """

    pair: tuple[str, str]
    covered: tuple[str, ...]
    """Rivales que al menos uno de los dos gana."""
    threats: tuple[str, ...]
    """Rivales que ganan a **los dos**. Son los que hunden la apertura."""
    faster: tuple[str, ...]
    """Rivales a los que al menos uno de los dos supera en Velocidad."""
    outsped: tuple[str, ...]
    """Rivales más rápidos que los dos."""

    @property
    def danger(self) -> tuple[str, ...]:
        """Los que ganan a los dos **y** mueven antes: el desastre de salida."""
        return tuple(x for x in self.threats if x in self.outsped)

    @property
    def score(self) -> int:
        """Lo que cubres menos lo que te hunde, y esto pesa el doble.

        Una apertura que gana cinco cruces pero deja uno que se lleva a los
        dos por delante no es una buena apertura: el que se lleva a los dos
        decide la partida en el primer turno y lo otro ya no se juega.
        """
        return len(self.covered) - 2 * len(self.threats)


@dataclass(frozen=True, slots=True)
class PreviewReport:
    """Los seis contra los seis."""

    pairs: tuple[Cruce, ...]
    ranking: tuple[Puesto, ...]
    bring: tuple[str, ...]
    """Los cuatro mejor parados. Es una sugerencia, no una orden."""
    leads: tuple[Apertura, ...] = ()
    """Las parejas de salida, de mejor a peor parada."""


def _mejor_golpe(
    atacante: Combatiente, defensor: Combatiente, campo: Campo, dex: Dex
) -> Golpe | None:
    """El ataque que más le quita, de los que lleva de verdad."""
    mejor: Golpe | None = None
    for move_id in atacante.set.moves:
        movimiento = dex.get_move(move_id)
        if movimiento is None or movimiento.category == "status":
            continue
        r = calculate(atacante, defensor, movimiento, campo)
        if mejor is None or r.max_percent > mejor.percent:
            mejor = Golpe(
                move=movimiento.id,
                move_name=movimiento.name,
                move_type=movimiento.type,
                percent=r.max_percent,
                hits=r.golpes_para_tumbar,
            )
    return mejor


def _veredicto(mio: Golpe | None, suyo: Golpe | None, voy_antes: bool | None) -> Veredicto:
    """Quién gana el cruce, contando golpes.

    Con los mismos golpes gana quien mueve antes; si además empatáis en
    Velocidad, el cruce es justo de verdad.
    """
    mis_golpes = mio.hits if mio else 0
    sus_golpes = suyo.hits if suyo else 0

    if not mis_golpes and not sus_golpes:
        return "justo"  # Nadie tumba a nadie.
    if not mis_golpes:
        return "pierdo"
    if not sus_golpes:
        return "gano"
    if mis_golpes < sus_golpes:
        return "gano"
    if sus_golpes < mis_golpes:
        return "pierdo"
    # Mismos golpes: decide la Velocidad.
    if voy_antes is True:
        return "gano"
    if voy_antes is False:
        return "pierdo"
    return "justo"


def team_preview(
    mios: Sequence[tuple[PokemonSet, Species]],
    suyos: Sequence[tuple[PokemonSet, Species]],
    dex: Dex,
    campo: Campo | None = None,
    bring: int = 4,
) -> PreviewReport:
    """Cruza los dos equipos y ordena los tuyos por cómo les va."""
    tablero = campo or Campo()
    cruces: list[Cruce] = []

    for mi_set, mi_especie in mios:
        yo = Combatiente(set=mi_set, species=mi_especie)
        mi_velocidad, _ = final_speed(mi_set, mi_especie, weather=tablero.clima)
        for su_set, su_especie in suyos:
            el = Combatiente(set=su_set, species=su_especie)
            su_velocidad, _ = final_speed(su_set, su_especie, weather=tablero.clima)
            mio = _mejor_golpe(yo, el, tablero, dex)
            suyo = _mejor_golpe(el, yo, tablero, dex)
            voy_antes = (
                None if mi_velocidad == su_velocidad else mi_velocidad > su_velocidad
            )
            cruces.append(
                Cruce(
                    mine=mi_especie.id,
                    theirs=su_especie.id,
                    outgoing=mio,
                    incoming=suyo,
                    my_speed=mi_velocidad,
                    their_speed=su_velocidad,
                    verdict=_veredicto(mio, suyo, voy_antes),
                )
            )

    ranking = _ordena(mios, cruces)
    llevo = tuple(p.species for p in ranking[:bring])
    return PreviewReport(
        pairs=tuple(cruces),
        ranking=ranking,
        bring=llevo,
        leads=lead_guide(tuple(cruces), llevo),
    )


def lead_guide(
    cruces: Sequence[Cruce], candidatos: Sequence[str]
) -> tuple[Apertura, ...]:
    """Las parejas de salida que se pueden formar con esos candidatos.

    Sale de la misma rejilla, leída de dos en dos: una apertura **cubre** a un
    rival si alguno de los dos le gana el cruce, y está **amenazada** por los
    que ganan a los dos. No hay nada aquí que no esté ya en la rejilla; lo
    único que añade es mirarla por parejas, que es como se sale de verdad.

    > [!warning] Sigue sin simular el combate
    > Son dos cruces de uno contra uno puestos uno al lado del otro, no un
    > 2 contra 2. No hay Protección, ni redirección, ni ataques que pegan a
    > los dos, ni el compañero ayudando al compañero — y en dobles eso es
    > justo lo que decide los primeros turnos.
    """
    por_pareja = {(c.mine, c.theirs): c for c in cruces}
    # El orden de la rejilla, sin repetir: así las listas salen siempre igual.
    suyos: list[str] = []
    for c in cruces:
        if c.theirs not in suyos:
            suyos.append(c.theirs)

    aperturas: list[Apertura] = []
    for uno, otro in combinations(dict.fromkeys(candidatos), 2):
        cubre: list[str] = []
        amenazas: list[str] = []
        mas_rapido: list[str] = []
        mas_lento: list[str] = []
        for suyo in suyos:
            a, b = por_pareja.get((uno, suyo)), por_pareja.get((otro, suyo))
            if a is None or b is None:
                continue
            if a.verdict == "gano" or b.verdict == "gano":
                cubre.append(suyo)
            if a.verdict == "pierdo" and b.verdict == "pierdo":
                amenazas.append(suyo)
            if a.i_move_first or b.i_move_first:
                mas_rapido.append(suyo)
            elif a.i_move_first is False and b.i_move_first is False:
                mas_lento.append(suyo)
        aperturas.append(
            Apertura(
                pair=(uno, otro),
                covered=tuple(cubre),
                threats=tuple(amenazas),
                faster=tuple(mas_rapido),
                outsped=tuple(mas_lento),
            )
        )

    # Primero lo que más cubre y menos la hunde; la Velocidad desempata, y el
    # nombre después, para que dos aperturas iguales no bailen entre recargas.
    aperturas.sort(key=lambda a: (-a.score, -len(a.covered), -len(a.faster), a.pair))
    return tuple(aperturas)


def _ordena(
    mios: Sequence[tuple[PokemonSet, Species]], cruces: Sequence[Cruce]
) -> tuple[Puesto, ...]:
    """Tus Pokémon de mejor a peor parados, con desempates deterministas."""
    puestos = []
    for _, especie in mios:
        suyos = [c for c in cruces if c.mine == especie.id]
        puestos.append(
            Puesto(
                species=especie.id,
                wins=sum(1 for c in suyos if c.verdict == "gano"),
                losses=sum(1 for c in suyos if c.verdict == "pierdo"),
                evens=sum(1 for c in suyos if c.verdict == "justo"),
            )
        )
    # Más victorias, menos derrotas y el identificador para que el orden no
    # dependa de cómo se recorriera el diccionario: dos listas iguales tienen
    # que dar la misma sugerencia siempre.
    puestos.sort(key=lambda p: (-p.score, -p.wins, p.species))
    return tuple(puestos)
