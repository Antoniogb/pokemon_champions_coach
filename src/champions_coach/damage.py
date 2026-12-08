"""Calculadora de daño. RF-18.

Python puro y determinista: ni red, ni LLM. Da los 16 valores posibles del
golpe, el porcentaje de vida que se lleva y **qué ha tenido en cuenta y qué
no**.

De dónde sale la fórmula
------------------------
El repositorio de Champions documenta la fórmula de stats (y coincide con la
que ya teníamos en `sp.py`), pero en la de daño dice literalmente
`TODO: Document damage calculation` y enlaza a Bulbapedia. Es decir: **el
propio juego remite a la fórmula estándar de la saga**, que es la que está
implementada aquí.

Sobre los 4096
--------------
El juego no multiplica en decimales: trabaja en enteros con los
multiplicadores expresados en 4096-avos y redondeando a la mitad hacia abajo.
Hacerlo igual no es pedantería: con decimales, un x1.3 y un x1.5 seguidos dan
a veces un punto de diferencia, y un punto decide si algo aguanta el golpe.

Lo que no está modelado
-----------------------
`DamageResult.unmodelled` dice qué objeto o habilidad de los dos Pokémon
podría estar cambiando el resultado sin que se haya tenido en cuenta. Es la
misma idea que `LegalityReport.unchecked`: la mitad honesta del informe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, Literal

from champions_coach.effects import (
    BAYAS_RESISTENCIA,
    CHILAN,
    HABILIDADES_ATAQUE,
    HABILIDADES_DEFENSA,
    MULT_BAYA_RESISTENCIA,
    MULT_OBJETO_TIPO,
    OBJETOS_ATAQUE,
    OBJETOS_DEFENSA,
    STAB_EXTRA,
    TIPO_DE_OBJETO,
    Efecto,
    quiza_afecta_al_dano,
)
from champions_coach.models import Move, PokemonSet, Species
from champions_coach.natures import Stat
from champions_coach.typechart import DEFENSIVE_ABILITIES, effectiveness

ESCALA: Final = 4096
"""Los multiplicadores del juego van en 4096-avos."""

ROLLS: Final[tuple[int, ...]] = tuple(range(85, 101))
"""Los 16 valores del factor aleatorio, del 85 % al 100 %."""

STAB: Final = 1.5
MULT_CRITICO: Final = 1.5
MULT_EXTENSION: Final = 0.75
"""Un movimiento que da a varios pega menos. En dobles esto es la norma."""

MULT_QUEMADURA: Final = 0.5
MULT_PANTALLA_DOBLES: Final = 2732 / ESCALA
"""Pantalla Luz y Reflejo en dobles: x0.667, no x0.5."""

MULT_PANTALLA_INDIVIDUAL: Final = 0.5

SOLO_CON_PS_LLENOS: Final[frozenset[str]] = frozenset({"multiscale"})
"""Habilidades que piden los PS al máximo: valen para el primer golpe y ya."""

Clima = Literal["none", "sun", "rain", "sand", "snow"]
Pantalla = Literal["none", "reflect", "lightscreen", "auroraveil"]
Estado = Literal["none", "brn", "psn", "tox", "par", "slp", "frz"]
"""Estado no volátil. Los cuatro últimos no cambian el daño por sí solos,
pero sí disparan Agallas, Escama Especial y compañía, que miran si **hay**
estado, no cuál."""

MOVIMIENTOS_EXTENSION: Final[frozenset[str]] = frozenset({"allAdjacentFoes", "allAdjacent"})
"""Valores de `target` que pegan a más de uno."""


def a_escala(mult: float) -> int:
    """Un multiplicador decimal a 4096-avos, como lo guarda el juego."""
    return round(mult * ESCALA)


def encadena(*mults: int) -> int:
    """Encadena multiplicadores en 4096-avos, redondeando como el juego."""
    acumulado = ESCALA
    for m in mults:
        acumulado = (acumulado * m + 0x800) >> 12
    return acumulado


def aplica(valor: int, mult: int) -> int:
    """Aplica un multiplicador en 4096-avos a un entero."""
    return poke_round(valor * mult / ESCALA)


def _trunca(x: float) -> float:
    """Un decimal, cortando y no redondeando.

    Es lo que hacen las calculadoras de siempre (41.666 % sale como 41.6),
    y el porcentaje está para compararlo con ellas.

    >>> _trunca(41.666)
    41.6
    """
    return int(x * 10) / 10


def poke_round(x: float) -> int:
    """Redondeo del juego: a la mitad **hacia abajo**, no hacia arriba.

    >>> poke_round(2.5)
    2
    >>> poke_round(2.5001)
    3
    """
    entero = int(x // 1)
    return entero if x - entero <= 0.5 else entero + 1


ETAPAS: Final[dict[int, float]] = {
    -6: 2 / 8,
    -5: 2 / 7,
    -4: 2 / 6,
    -3: 2 / 5,
    -2: 2 / 4,
    -1: 2 / 3,
    0: 1.0,
    1: 3 / 2,
    2: 4 / 2,
    3: 5 / 2,
    4: 6 / 2,
    5: 7 / 2,
    6: 8 / 2,
}
"""Multiplicador por etapa de stat. Igual que en la saga."""


@dataclass(frozen=True, slots=True)
class Campo:
    """Lo que hay en la mesa y afecta a los dos."""

    clima: Clima = "none"
    dobles: bool = True
    """Champions VGC es dobles. Importa: los movimientos de área pegan x0.75."""

    pantalla: Pantalla = "none"
    """Del lado del que recibe."""


@dataclass(frozen=True, slots=True)
class Combatiente:
    """Un Pokémon puesto en situación: su set, sus subidas y su estado."""

    set: PokemonSet
    species: Species
    etapas: dict[str, int] = field(default_factory=dict)
    """Subidas y bajadas por stat (`atk`, `def`, `spa`, `spd`), de -6 a +6."""

    estado: Estado = "none"
    """Lo que trae puesto. Media docena de habilidades dependen de esto."""

    ps_al_maximo: bool = True
    """Para Multiescamas y compañía."""

    inicio_lento: bool = True
    """Si Inicio Lento sigue contando. Es la única habilidad modelada que
    **caduca sola** —cinco turnos y se acaba—, así que o se puede apagar o el
    Regigigas del turno seis sale con la mitad de ataque para siempre. Una
    bandera para un caso no es un mecanismo general, y no hace falta: no hay
    otra igual en el roster."""

    @property
    def quemado(self) -> bool:
        return self.estado == "brn"


@dataclass(frozen=True, slots=True)
class DamageResult:
    """El golpe: lo que hace, sobre cuánto, y qué se ha dejado fuera."""

    rolls: tuple[int, ...]
    hp: int
    applied: tuple[str, ...]
    unmodelled: tuple[str, ...] = ()
    immune: bool = False
    solo_primer_golpe: tuple[str, ...] = ()
    """Modificadores que solo valen para el primer golpe (Multiescamas y
    compañía, que piden los PS al máximo). Cuentan para el número de arriba,
    pero no para el segundo golpe: por eso se avisa en `resumen_ko`."""

    @property
    def min(self) -> int:
        return self.rolls[0] if self.rolls else 0

    @property
    def max(self) -> int:
        return self.rolls[-1] if self.rolls else 0

    @property
    def min_percent(self) -> float:
        return _trunca(100 * self.min / self.hp)

    @property
    def max_percent(self) -> float:
        return _trunca(100 * self.max / self.hp)

    @property
    def golpes_para_tumbar(self) -> int:
        """Cuántos golpes hacen falta en el **peor** caso. 0 si no mata nunca."""
        if not self.min:
            return 0
        return -(-self.hp // self.min)

    @property
    def probabilidad_ohko(self) -> float:
        """Qué parte de los 16 valores mata de un golpe, en tanto por ciento."""
        if not self.rolls:
            return 0.0
        return 100 * sum(1 for r in self.rolls if r >= self.hp) / len(self.rolls)

    def describe(self) -> str:
        """Una línea al estilo de las calculadoras de siempre."""
        if self.immune:
            return "no le hace nada (es inmune)"
        return (
            f"{self.min}-{self.max} ({self.min_percent:.1f} - {self.max_percent:.1f} %) "
            f"— {self.resumen_ko}"
        )

    @property
    def resumen_ko(self) -> str:
        if self.immune or not self.max:
            return "no hace daño"
        if self.min >= self.hp:
            return "lo tumba siempre de un golpe"
        if self.max >= self.hp:
            return f"lo tumba de un golpe el {self.probabilidad_ohko:.1f} % de las veces"
        golpes = f"hacen falta {self.golpes_para_tumbar} golpes"
        if self.solo_primer_golpe:
            # Las calculadoras de siempre dirían un golpe menos aquí, y con
            # razón: Multiescamas se cae en cuanto recibe el primero.
            cuales = ", ".join(self.solo_primer_golpe)
            golpes += f" contando {cuales} en todos, cuando solo vale para el primero"
        return golpes


def _stat_con_etapa(valor: int, etapa: int) -> int:
    """Aplica la subida o bajada de stat. El crítico ignora las bajadas."""
    return int(valor * ETAPAS[max(-6, min(6, etapa))])


def _efecto_aplica(efecto_id: str, efecto: Efecto, ctx: _Contexto) -> bool:
    """Si la condición de un efecto se cumple en esta situación."""
    fisico = ctx.movimiento.category == "physical"
    tipo = ctx.movimiento.type
    match efecto_id:
        case "choiceband" | "muscleband" | "hugepower" | "purepower" | "furcoat":
            return fisico
        case "choicespecs" | "wiseglasses" | "icescales":
            return not fisico
        case "assaultvest":
            return not fisico
        case "expertbelt" | "filter" | "solidrock" | "prismarmor":
            return ctx.eficacia > 1
        case "technician":
            return ctx.potencia_base <= 60
        case "multiscale" | "shadowshield":
            return ctx.defensor.ps_al_maximo
        case "thickfat":
            return tipo in ("fire", "ice")
        case "heatproof":
            return tipo == "fire"
        case "hustle":
            return fisico
        case "guts":
            # Sobre el Ataque, así que solo físicos, y con estado, el que sea.
            return fisico and ctx.atacante.estado != "none"
        case "slowstart":
            return fisico and ctx.atacante.inicio_lento
        case "toxicboost":
            return fisico and ctx.atacante.estado in ("psn", "tox")
        case "marvelscale":
            return fisico and ctx.defensor.estado != "none"
        case "solarpower":
            return not fisico and ctx.campo.clima == "sun"
        case "transistor":
            return tipo == "electric"
        case "dragonsmaw":
            return tipo == "dragon"
        case _:
            return True


@dataclass(frozen=True, slots=True)
class _Contexto:
    """Lo que necesitan las condiciones para decidirse."""

    movimiento: Move
    atacante: Combatiente
    defensor: Combatiente
    potencia_base: int
    eficacia: float
    campo: Campo


def calculate(
    atacante: Combatiente,
    defensor: Combatiente,
    movimiento: Move,
    campo: Campo | None = None,
    *,
    critico: bool = False,
    descripciones: dict[str, str] | None = None,
) -> DamageResult:
    """Cuánto daño hace `movimiento` del atacante al defensor.

    `descripciones` son los `short_desc` de objetos y habilidades, para poder
    avisar de lo que no está modelado. Sin ellos el cálculo es el mismo, solo
    que los avisos salen más secos.
    """
    campo = campo or Campo()
    textos = descripciones or {}
    aplicado: list[str] = []
    sin_modelar: list[str] = []

    stats_at = atacante.set.final_stats(atacante.species)
    stats_df = defensor.set.final_stats(defensor.species)
    hp = stats_df.hp

    if movimiento.category == "status" or movimiento.power <= 0:
        return DamageResult((), hp, ("no hace daño: es un movimiento de estado",))

    # --- Tipos e inmunidades ----------------------------------------------
    #
    # Dos eficacias a propósito: la de los tipos a secas decide qué cuenta
    # como "supereficaz" (Cinto Experto, Filtro, bayas), y la que incluye la
    # habilidad es la que multiplica el daño. Si no se separaran, un Fuego
    # contra alguien con Sebo que lo recibe x2 saldría x1 y el Cinto Experto
    # no se aplicaría, cuando el movimiento **sí** es supereficaz.
    habilidad_df = defensor.set.ability or ""
    eficacia_tipos = effectiveness(movimiento.type, defensor.species.types)
    eficacia = effectiveness(movimiento.type, defensor.species.types, ability=habilidad_df)
    if eficacia == 0:
        culpable = (
            f"{habilidad_df} lo hace inmune"
            if DEFENSIVE_ABILITIES.get(habilidad_df, {}).get(movimiento.type) == 0.0
            else f"{defensor.species.name} es inmune por tipo"
        )
        return DamageResult((), hp, (culpable,), immune=True)

    # --- Potencia ---------------------------------------------------------
    potencia = movimiento.power
    ctx = _Contexto(movimiento, atacante, defensor, potencia, eficacia_tipos, campo)
    mods_potencia: list[int] = []

    habilidad_at = atacante.set.ability or ""
    objeto_at = atacante.set.item or ""

    for identificador, tabla in ((habilidad_at, HABILIDADES_ATAQUE), (objeto_at, OBJETOS_ATAQUE)):
        efecto = tabla.get(identificador)
        if efecto and efecto.momento == "power" and _efecto_aplica(identificador, efecto, ctx):
            mods_potencia.append(a_escala(efecto.mult))
            aplicado.append(efecto.razon)

    if TIPO_DE_OBJETO.get(objeto_at) == movimiento.type:
        mods_potencia.append(a_escala(MULT_OBJETO_TIPO))
        aplicado.append(f"objeto de tipo {movimiento.type} x{MULT_OBJETO_TIPO}")

    if mods_potencia:
        potencia = max(1, aplica(potencia, encadena(*mods_potencia)))

    # --- Ataque y defensa -------------------------------------------------
    fisico = movimiento.category == "physical"
    clave_at: Stat = "atk" if fisico else "spa"
    clave_df: Stat = "def" if fisico else "spd"

    etapa_at = atacante.etapas.get(clave_at, 0)
    etapa_df = defensor.etapas.get(clave_df, 0)
    if critico:
        # El crítico ignora lo que le favorece al otro: las subidas del que
        # defiende y las bajadas del que ataca.
        etapa_at = max(0, etapa_at)
        etapa_df = min(0, etapa_df)

    ataque = _stat_con_etapa(stats_at[clave_at], etapa_at)
    defensa = _stat_con_etapa(stats_df[clave_df], etapa_df)

    mods_ataque: list[int] = []
    for identificador, tabla in ((habilidad_at, HABILIDADES_ATAQUE), (objeto_at, OBJETOS_ATAQUE)):
        efecto = tabla.get(identificador)
        if efecto and efecto.momento == "attack" and _efecto_aplica(identificador, efecto, ctx):
            mods_ataque.append(a_escala(efecto.mult))
            aplicado.append(efecto.razon)
    if mods_ataque:
        ataque = max(1, aplica(ataque, encadena(*mods_ataque)))

    mods_defensa: list[int] = []
    objeto_df = defensor.set.item or ""
    for identificador, tabla in ((habilidad_df, HABILIDADES_DEFENSA), (objeto_df, OBJETOS_DEFENSA)):
        efecto = tabla.get(identificador)
        if efecto and efecto.momento == "defense" and _efecto_aplica(identificador, efecto, ctx):
            # Pelaje Recio dobla la defensa: es lo mismo que partir el daño.
            mods_defensa.append(a_escala(1 / efecto.mult if efecto.mult < 1 else efecto.mult))
            aplicado.append(efecto.razon)
    if mods_defensa:
        defensa = max(1, aplica(defensa, encadena(*mods_defensa)))

    # --- Daño base --------------------------------------------------------
    nivel = atacante.set.level
    base = ((2 * nivel) // 5 + 2) * potencia * ataque // defensa // 50 + 2

    # --- Extensión, clima y crítico --------------------------------------
    if campo.dobles and movimiento.target in MOVIMIENTOS_EXTENSION:
        base = aplica(base, a_escala(MULT_EXTENSION))
        aplicado.append(f"pega a varios x{MULT_EXTENSION}")

    clima_mult = _mult_clima(campo.clima, movimiento.type)
    if clima_mult != 1.0:
        base = aplica(base, a_escala(clima_mult))
        aplicado.append(f"{campo.clima} x{clima_mult}")

    if critico:
        base = int(base * MULT_CRITICO)
        aplicado.append(f"crítico x{MULT_CRITICO}")

    # --- STAB, tipos, quemadura y modificadores finales -------------------
    stab = 1.0
    if movimiento.type in atacante.species.types:
        stab = STAB_EXTRA.get(habilidad_at, STAB)
        aplicado.append(f"STAB x{stab}")

    if eficacia != 1.0:
        aplicado.append(f"eficacia x{eficacia:g}")
        if eficacia != eficacia_tipos:
            aplicado.append(
                f"{habilidad_df} cambia la eficacia (por tipos sería x{eficacia_tipos:g})"
            )

    # Agallas se salta el x0.5 de la quemadura: es parte de la habilidad, no
    # un extra. Si no, el Pokémon quemado con Agallas saldría a x0.75.
    quema = atacante.quemado and fisico and habilidad_at != "guts"
    if quema:
        aplicado.append(f"quemado x{MULT_QUEMADURA}")

    primer_golpe: list[str] = []
    mods_finales = _mods_finales(
        ctx, campo, aplicado, primer_golpe, objeto_at, objeto_df, habilidad_df
    )

    rolls = []
    for r in ROLLS:
        d = base * r // 100
        d = aplica(d, a_escala(stab)) if stab != 1.0 else d
        d = int(d * eficacia)
        if quema:
            d = int(d * MULT_QUEMADURA)
        if mods_finales:
            d = aplica(d, encadena(*mods_finales))
        rolls.append(max(1, d))

    # --- Lo que no se ha tenido en cuenta ---------------------------------
    for quien, identificador in (
        ("el que ataca", habilidad_at),
        ("el que ataca", objeto_at),
        ("el que recibe", habilidad_df),
        ("el que recibe", objeto_df),
    ):
        aviso = _aviso_sin_modelar(quien, identificador, textos)
        if aviso:
            sin_modelar.append(aviso)

    return DamageResult(
        tuple(rolls),
        hp,
        tuple(aplicado),
        tuple(dict.fromkeys(sin_modelar)),
        solo_primer_golpe=tuple(primer_golpe),
    )


def _mult_clima(clima: Clima, tipo: str) -> float:
    """Sol y lluvia. Arena y nieve no tocan el daño directo (sí las defensas)."""
    if clima == "sun":
        return 1.5 if tipo == "fire" else 0.5 if tipo == "water" else 1.0
    if clima == "rain":
        return 1.5 if tipo == "water" else 0.5 if tipo == "fire" else 1.0
    return 1.0


def _mods_finales(
    ctx: _Contexto,
    campo: Campo,
    aplicado: list[str],
    primer_golpe: list[str],
    objeto_at: str,
    objeto_df: str,
    habilidad_df: str,
) -> list[int]:
    """Vida Esfera, pantallas, bayas y compañía: lo último de la cadena."""
    mods: list[int] = []

    efecto_at = OBJETOS_ATAQUE.get(objeto_at)
    if efecto_at and efecto_at.momento == "final" and _efecto_aplica(objeto_at, efecto_at, ctx):
        mods.append(a_escala(efecto_at.mult))
        aplicado.append(efecto_at.razon)

    efecto_df = HABILIDADES_DEFENSA.get(habilidad_df)
    if efecto_df and efecto_df.momento == "final" and _efecto_aplica(habilidad_df, efecto_df, ctx):
        mods.append(a_escala(efecto_df.mult))
        aplicado.append(efecto_df.razon)
        if habilidad_df in SOLO_CON_PS_LLENOS:
            primer_golpe.append(efecto_df.razon)

    if campo.pantalla != "none" and _pantalla_tapa(campo.pantalla, ctx.movimiento.category):
        mult = MULT_PANTALLA_DOBLES if campo.dobles else MULT_PANTALLA_INDIVIDUAL
        mods.append(a_escala(mult))
        aplicado.append(f"{campo.pantalla} x{mult:.3g}")

    tipo_baya = BAYAS_RESISTENCIA.get(objeto_df)
    if (tipo_baya == ctx.movimiento.type and ctx.eficacia > 1) or (
        objeto_df == CHILAN and ctx.movimiento.type == "normal"
    ):
        mods.append(a_escala(MULT_BAYA_RESISTENCIA))
        aplicado.append(f"baya de resistencia x{MULT_BAYA_RESISTENCIA}")

    return mods


def _pantalla_tapa(pantalla: Pantalla, categoria: str) -> bool:
    if pantalla == "auroraveil":
        return True
    return (pantalla == "reflect") == (categoria == "physical")


def _aviso_sin_modelar(quien: str, identificador: str, textos: dict[str, str]) -> str:
    """Avisa de un objeto o habilidad que podría cambiar el número."""
    if not identificador:
        return ""
    conocidos = (
        set(OBJETOS_ATAQUE)
        | set(OBJETOS_DEFENSA)
        | set(HABILIDADES_ATAQUE)
        | set(HABILIDADES_DEFENSA)
        | set(TIPO_DE_OBJETO)
        | set(BAYAS_RESISTENCIA)
        | set(STAB_EXTRA)
        | set(DEFENSIVE_ABILITIES)
        | {CHILAN}
    )
    if identificador in conocidos:
        return ""
    descripcion = textos.get(identificador, "")
    if descripcion and not quiza_afecta_al_dano(descripcion):
        return ""
    detalle = f": {descripcion}" if descripcion else ""
    return f"{quien} lleva {identificador} y no está modelado{detalle}"
