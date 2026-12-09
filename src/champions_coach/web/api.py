"""La API. RF-23.

Devuelve los informes **tal cual**, como modelos Pydantic serializados: los
mismos objetos que usa la CLI y que recibe el LLM. La página no recalcula
nada, solo los pinta.

Que los informes ya fueran modelos tipados es lo que hace esto corto. Si
hubieran sido texto, habría que parsearlos aquí.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from champions_coach import __version__
from champions_coach.advisor import POPULARITY_NAMES_ES, CandidateList, find_candidates
from champions_coach.change import Change, ChangeReport, check_change, most_used_set
from champions_coach.config import Config, load_config
from champions_coach.damage import Campo, Combatiente, DamageResult, Estado, calculate
from champions_coach.db import DatabaseError, SqliteDex
from champions_coach.idioma import POR_DEFECTO, Idioma, Nombres
from champions_coach.ids import to_id
from champions_coach.legality import LegalityReport, validate_team
from champions_coach.meta import MetaStats
from champions_coach.models import Move, PokemonSet, Species, Team
from champions_coach.natures import NATURES
from champions_coach.paste import ExportNames, PasteError, export_team, parse_team
from champions_coach.preview import Golpe, team_preview
from champions_coach.regulation import Regulation
from champions_coach.reports.meta import MetaReport, meta_report
from champions_coach.reports.roles import RoleReport, role_report
from champions_coach.reports.synergy import synergy_report
from champions_coach.reports.types import TypeReport, type_report
from champions_coach.session import MAX_CANDIDATOS, MAX_ROLES_CON_CANDIDATOS
from champions_coach.sp import hp_stat, other_stat
from champions_coach.speeds import SpeedOptions, final_speed, speed_caveats, speed_table
from champions_coach.sprites import sprite_url
from champions_coach.typechart import TYPE_NAMES_ES, TYPES

ESTATICOS = Path(__file__).parent / "static"

CAPACIDADES = (
    "rivals",
    "preview-leads",
    "team-guide",
    "learners",
)
"""Lo que esta API sabe hacer, para que la página pueda comprobarlo al abrir.

Los estáticos se leen del disco en cada petición y el Python no: si dejas un
servidor levantado de antes, la página es nueva y la API es vieja. Eso ya ha
pasado tres veces, y las dos primeras se notaban porque faltaba un campo en
`/api/dex`, que la página sí comprobaba. La tercera no: añadir un campo de
*entrada* (`rivals`) no cambia ninguna respuesta, y Pydantic se traga lo que
no conoce sin rechistar, así que el servidor viejo contestaba con el meta
tan tranquilo. De ahí esta lista: un nombre por cosa que la página necesita
que la API entienda, se mire como se mire desde fuera.

Al añadir algo que la página vaya a usar, se añade aquí y en `CAPACIDADES`
de `app.js`.
"""


class ConIdioma(BaseModel):
    """Base de todo lo que la página pide y lleva nombres en la respuesta.

    El idioma viaja en cada petición y no en una sesión ni en un ajuste
    del servidor: el mismo proceso sirve la página en español y exporta
    el paste en inglés, y en el navegador (Pyodide) no hay sesión que
    valga. Por defecto, inglés, que es como está escrita la BD.
    """

    idioma: Idioma = POR_DEFECTO


class PasteIn(ConIdioma):
    """Lo que manda la página: un paste y poco más."""

    paste: str = Field(min_length=1, description="Equipo en formato Showdown")
    top: int = Field(default=15, ge=1, le=50)


class ChangeIn(PasteIn):
    """Un cambio a probar sobre ese equipo."""

    change: Change


class Analysis(BaseModel):
    """Todo lo que la página necesita para pintar el análisis."""

    model_config = ConfigDict(frozen=True)

    regulation: str
    team: Team
    warnings: tuple[str, ...]
    legality: LegalityReport
    types: TypeReport
    roles: RoleReport
    meta: MetaReport
    candidates: tuple[CandidateList, ...]
    popularity_names: dict[str, str]


class SpeciesOut(BaseModel):
    """Una especie, con lo que el editor necesita para pintarla y validarla."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    sprite: str
    types: tuple[str, ...]
    types_es: tuple[str, ...]
    abilities: tuple[str, ...]
    ability_names: tuple[str, ...] = ()
    """Las mismas, con el nombre para mostrar: `intimidate` -> `Intimidate`."""
    base_stats: dict[str, int]
    usage: float | None = None

    required_item: str | None = None
    """La piedra, en las Megas. La página la compara con el objeto del hueco."""

    mega_of: str | None = None
    """De qué forma sale esta Mega, para el botón de Mega del editor."""


class NamedOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str


class MoveOut(NamedOut):
    """Un movimiento del learnset, con su tipo para pintarlo y filtrarlo."""

    type: str
    type_es: str
    category: str
    category_es: str
    power: int = 0
    accuracy: int | None = None
    """`None` es "no falla nunca", que no es lo mismo que 0."""
    pp: int | None = None
    priority: int = 0
    target: str = ""
    target_es: str = ""
    short_desc: str = ""
    usage: float | None = None
    """Cuántos de esos Pokémon lo llevan. `None` = no se ha visto, que no es cero."""


class OptionsOut(BaseModel):
    """Lo elegible para UNA especie, con lo que lleva la gente de verdad.

    Los movimientos van enteros porque el selector los pinta; de lo demás solo
    van las tasas, porque la web ya tiene las listas completas del `/api/dex`
    y no hace falta repetir 583 objetos por especie.

    Una opción que no aparece **no es ilegal, es que no se ha visto**: por eso
    el selector las sigue ofreciendo todas, solo que detrás.
    """

    model_config = ConfigDict(frozen=True)

    moves: tuple[MoveOut, ...]
    items: dict[str, float]
    abilities: dict[str, float]
    natures: dict[str, float]
    spreads_seen: float
    """Suma de los spreads observados. Menos de 1: los más raros no se guardan."""


class NatureOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    up: str | None
    down: str | None


class FormulaOut(BaseModel):
    """Las constantes para calcular la stat final en el navegador.

    A nivel 50 con IV 31 la formula se reduce a `base + offset + sp`, y la
    naturaleza es un x11/10 o x9/10 entero (ver `sp.py`). Se mandan **sacadas
    de las funciones de verdad**, no escritas a mano aqui: asi el dia que
    cambie el calculo, la web cambia con el. Duplicar la formula en
    JavaScript era justo lo que no queriamos.
    """

    model_config = ConfigDict(frozen=True)

    hp_offset: int
    stat_offset: int
    nature_up: tuple[int, int]
    nature_down: tuple[int, int]


class DexOut(BaseModel):
    """Todo lo que el editor carga una vez al abrirse."""

    model_config = ConfigDict(frozen=True)

    regulation: str
    species: tuple[SpeciesOut, ...]
    items: tuple[NamedOut, ...]
    # Los 18 tipos, en el orden de `typechart.TYPES` y con el nombre en
    # español de `TYPE_NAMES_ES`: la web no se inventa ninguna lista propia.
    types: tuple[NamedOut, ...]
    categories: tuple[NamedOut, ...]
    natures: tuple[NatureOut, ...]
    move_names: dict[str, str]
    """Identificador -> nombre de **todos** los movimientos, no solo los que
    aprende alguien en concreto.

    El editor pide los movimientos de cada especie por separado, así que
    un movimiento que la especie no aprende —uno que venga de un paste y
    sea ilegal, por ejemplo— no tenía nombre que enseñar y salía el
    identificador pelado (`knockoff`). Son 520 pares, unos 13 KB.
    """

    limits: dict[str, int]
    formula: FormulaOut
    features: tuple[str, ...] = CAPACIDADES


class LearnersOut(BaseModel):
    """Quién aprende un movimiento. La pregunta al revés del learnset."""

    model_config = ConfigDict(frozen=True)

    move: str
    """El identificador al que se ha resuelto lo que se pidió."""

    move_name: str
    species: tuple[str, ...]
    """Identificadores, de más jugado a menos. La página ya tiene la ficha
    de cada especie del `/api/dex`, así que mandarlas enteras sería
    repetir 377 fichas para filtrar una tabla que ya está pintada.
    """


class TeamIn(ConIdioma):
    """Un equipo ya montado en el editor, sin pasar por el paste."""

    team: Team
    top: int = Field(default=15, ge=1, le=50)


class BoostsIn(BaseModel):
    """Subidas y bajadas de stats, de -6 a +6, tal y como las marca la página.

    Lo que cambia el número y no está en el set: Intimidación, una Danza
    Espada, un Chirrido. El motor ya sabía aplicarlas (incluido el trato que
    les da un crítico); hasta ahora nadie se las pasaba.
    """

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    atk: int = Field(default=0, ge=-6, le=6)
    def_: int = Field(default=0, ge=-6, le=6, alias="def")
    spa: int = Field(default=0, ge=-6, le=6)
    spd: int = Field(default=0, ge=-6, le=6)

    def etapas(self) -> dict[str, int]:
        """Lo que espera `Combatiente.etapas`."""
        return {"atk": self.atk, "def": self.def_, "spa": self.spa, "spd": self.spd}


class FieldIn(BaseModel):
    """Las condiciones de la mesa, tal y como las marca la página."""

    model_config = ConfigDict(frozen=True)

    weather: Literal["none", "sun", "rain", "sand", "snow"] = "none"
    screen: Literal["none", "reflect", "lightscreen", "auroraveil"] = "none"
    """La pantalla es la del que recibe el golpe, sea quien sea."""

    doubles: bool = True
    critical: bool = False


class MatchupIn(ConIdioma):
    """Un miembro del equipo contra un rival."""

    member: PokemonSet
    rival: str
    """Especie del rival."""

    rival_set: PokemonSet | None = None
    """El set del rival, si se quiere uno concreto.

    Sin esto manda el más jugado, que es el buen valor por defecto: nadie
    quiere rellenar un set entero para ver un número. Pero el que sabe contra
    qué quiere calcular tiene que poder decirlo, porque el rival de verdad
    casi nunca es la media.
    """

    field: FieldIn = FieldIn()
    boosts: BoostsIn = BoostsIn()
    """Las tuyas."""
    rival_boosts: BoostsIn = BoostsIn()
    """Las suyas. Un -1 en `atk` es la Intimidación que le has metido."""

    status: Estado = "none"
    """Tu estado. Dispara Agallas, Ímpetu Tóxico y Escama Especial, y es el
    único sitio desde el que se puede pedir el x0.5 de la quemadura."""
    rival_status: Estado = "none"
    """El suyo."""

    slow_start: bool = True
    """Si Inicio Lento sigue contando. Uno para los dos: lo lleva Regigigas y
    nadie más, así que un Regigigas contra otro es el único caso en que
    separarlo cambiaría algo."""


class MetaDamageIn(ConIdioma):
    """Un ataque contra lo que más se juega, o lo que el meta te hace a ti."""

    member: PokemonSet
    direction: Literal["outgoing", "incoming"] = "outgoing"
    """`outgoing`: un ataque tuyo contra cada uno. `incoming`: el mejor golpe
    de cada uno contra ti.

    En la que entra no se elige movimiento: lo que quieres saber es **con qué
    te pega más fuerte cada uno**, no qué pasa si usa el que tú elijas.
    """

    move: str | None = None
    """El ataque tuyo. Solo hace falta en `outgoing`."""
    field: FieldIn = FieldIn()
    boosts: BoostsIn = BoostsIn()
    """Las tuyas."""
    rival_boosts: BoostsIn = BoostsIn()
    """Las suyas. Un -1 en `atk` es la Intimidación que le has metido."""

    status: Estado = "none"
    """Tu estado. Dispara Agallas, Ímpetu Tóxico y Escama Especial, y es el
    único sitio desde el que se puede pedir el x0.5 de la quemadura."""
    rival_status: Estado = "none"
    """El suyo."""

    slow_start: bool = True
    """Si Inicio Lento sigue contando. Uno para los dos: lo lleva Regigigas y
    nadie más, así que un Regigigas contra otro es el único caso en que
    separarlo cambiaría algo."""
    top: int = Field(default=12, ge=1, le=300)
    """Cuántos del meta mirar. El tope da para todos los que tienen partidas
    (287 en M-C), porque el coste es lineal y pequeño: son consultas a una
    SQLite local y aritmética entera, no una llamada por Pokémon a ningún
    sitio."""

    rivals: tuple[str, ...] | None = Field(default=None, max_length=6)
    """Rivales concretos en vez del meta. Es lo que usa el team preview:
    allí ya has puesto sus seis y la pregunta no es "¿a cuántos del meta?"
    sino "¿a cuántos de **estos**?". Si viene, `top` se ignora."""


class MetaHitOut(BaseModel):
    """Lo que ese ataque le hace a un Pokémon del meta."""

    model_config = ConfigDict(frozen=True)

    species: str
    name: str
    sprite: str
    move: str
    move_name: str
    """El movimiento del golpe. En `incoming` es el que más le pega a tu
    Pokémon de los que ese rival lleva de verdad."""

    move_type: str
    move_type_es: str
    types: tuple[str, ...]
    types_es: tuple[str, ...]
    usage: float | None
    has_stats: bool
    min: int
    max: int
    min_percent: float
    max_percent: float
    summary: str
    hits: int
    """Golpes para tumbar en el peor caso. 0 si no mata nunca."""

    ohko_chance: float
    """Qué parte de las 16 tiradas lo tumba de un golpe, en tanto por ciento."""

    immune: bool


class MetaDamageOut(BaseModel):
    """Varios golpes a la vez, para comparar de un vistazo."""

    model_config = ConfigDict(frozen=True)

    direction: Literal["outgoing", "incoming"]
    move: str
    move_name: str
    """En `incoming` queda vacío: cada fila lleva el suyo."""

    type: str
    type_es: str
    category: str
    targets: tuple[MetaHitOut, ...]
    unmodelled: tuple[str, ...]


class HitOut(BaseModel):
    """Un golpe concreto, ya calculado."""

    model_config = ConfigDict(frozen=True)

    move: str
    move_name: str
    type: str
    type_es: str
    category: str
    min: int
    max: int
    min_percent: float
    max_percent: float
    summary: str
    applied: tuple[str, ...]
    immune: bool


class SpeedSideOut(BaseModel):
    """La Velocidad de uno de los dos, y de dónde sale."""

    model_config = ConfigDict(frozen=True)

    speed: int
    base_speed: int
    applied: tuple[str, ...]
    caveats: tuple[str, ...]


class SpeedDuelOut(BaseModel):
    """Quién mueve antes de los dos. En dobles, media pelea."""

    model_config = ConfigDict(frozen=True)

    mine: SpeedSideOut
    rival: SpeedSideOut
    faster: Literal["mine", "rival", "tie"]
    difference: int
    """Lo que te saca o le sacas. 0 si empatáis."""


class MatchupOut(BaseModel):
    """El cruce entero: lo que haces y lo que te hacen.

    En dobles las dos direcciones importan igual, así que van juntas y con el
    mismo formato: comparar "le quito el 80 %" con "me quita el 95 %" es
    media decisión de equipo.
    """

    model_config = ConfigDict(frozen=True)

    rival: str
    rival_name: str
    rival_set: PokemonSet
    """El set con el que se ha calculado. Si no se enseña, el número engaña."""

    rival_has_stats: bool
    """`False` si de ese rival no hay partidas: el set es el vacío."""

    using_meta_set: bool
    """`True` si el set lo ha puesto el servidor; `False` si lo mandó la página."""

    rival_summary: str
    """El set del rival en una línea y con nombres de verdad.

    Lo arma el servidor porque es quien tiene `display_names`: que la página
    tradujera identificadores a mano es justo la duplicación que ya mordió en
    RF-02 con los nombres de especie.
    """

    outgoing: tuple[HitOut, ...]
    incoming: tuple[HitOut, ...]
    speed: SpeedDuelOut
    unmodelled: tuple[str, ...]


class SpeedsIn(ConIdioma):
    """Tu equipo contra el meta, por velocidad."""

    team: Team
    top: int = Field(default=20, ge=0, le=300)
    """Cuántos del meta meter en la tabla. 0 = solo tu equipo."""

    rivals: tuple[str, ...] | None = Field(default=None, max_length=6)
    """Rivales concretos en vez del meta, para el team preview. Si viene,
    `top` se ignora: ahí la lista ya la has puesto tú."""

    stage: int = Field(default=0, ge=-6, le=6)
    tailwind: bool = False
    paralysed: bool = False
    trick_room: bool = False


class SpeedRowOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    species: str
    name: str
    sprite: str
    speed: int
    base_speed: int
    mine: bool
    applied: tuple[str, ...]
    caveats: tuple[str, ...]
    usage: float | None
    tied_with: tuple[str, ...]


class SpeedsOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    rows: tuple[SpeedRowOut, ...]
    trick_room: bool


class PreviewIn(ConIdioma):
    """Tus seis contra los seis del rival, para el team preview."""

    team: Team
    rivals: tuple[str, ...] = Field(min_length=1, max_length=6)
    """Especies del rival. Cada una se calcula con su set más jugado."""

    field: FieldIn = FieldIn()
    bring: int = Field(default=4, ge=1, le=6)


class PreviewHitOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    move_name: str
    move_type: str
    move_type_es: str
    percent: float
    hits: int


class PreviewPairOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    mine: str
    theirs: str
    verdict: Literal["gano", "pierdo", "justo"]
    outgoing: PreviewHitOut | None
    incoming: PreviewHitOut | None
    my_speed: int
    their_speed: int


class PreviewSlotOut(BaseModel):
    """Uno de los tuyos, con su cuenta de cruces."""

    model_config = ConfigDict(frozen=True)

    species: str
    name: str
    sprite: str
    wins: int
    losses: int
    evens: int
    score: int
    bring: bool


class GuideMemberOut(BaseModel):
    """Un miembro en la guía de uso. Los tipos van como identificador.

    La página ya tiene la tabla de nombres en `/api/dex`, así que mandar
    "fire" y que ella escriba "Fuego" evita tener dos listas de nombres que
    se puedan desincronizar.
    """

    model_config = ConfigDict(frozen=True)

    member: int
    species: str
    name: str
    sprite: str
    types: tuple[str, ...]
    roles_es: tuple[str, ...]
    speed: int
    switch_into: tuple[str, ...]
    immune_to: tuple[str, ...]
    weak_to: tuple[str, ...]
    quad_to: tuple[str, ...]
    threatens: tuple[str, ...]


class GuidePairOut(BaseModel):
    """Dos del equipo y qué se aportan."""

    model_config = ConfigDict(frozen=True)

    a: int
    b: int
    name_a: str
    name_b: str
    sprite_a: str
    sprite_b: str
    a_covers_b: tuple[str, ...]
    b_covers_a: tuple[str, ...]
    shared: tuple[str, ...]
    shared_quad: tuple[str, ...]
    together: float | None
    speed_a: int
    speed_b: int
    score: int


class GuideOut(BaseModel):
    """Guía de uso del equipo (RF-26)."""

    model_config = ConfigDict(frozen=True)

    members: tuple[GuideMemberOut, ...]
    pairs: tuple[GuidePairOut, ...]
    core: tuple[int, int] | None
    speed_order: tuple[int, ...]
    missing_roles: tuple[str, ...]
    """Roles que no cubre nadie, del informe de roles. Lo que te falta jugar."""

    uncovered: tuple[str, ...]
    """Tipos a los que nadie pega súper eficaz."""

    unchecked: tuple[str, ...]


class PreviewLeadOut(BaseModel):
    """Una pareja de salida. Las listas son especies **suyas**."""

    model_config = ConfigDict(frozen=True)

    pair: tuple[str, str]
    covered: tuple[str, ...]
    threats: tuple[str, ...]
    faster: tuple[str, ...]
    outsped: tuple[str, ...]
    danger: tuple[str, ...]
    score: int


class PreviewOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    mine: tuple[PreviewSlotOut, ...]
    theirs: tuple[SpeciesOut, ...]
    pairs: tuple[PreviewPairOut, ...]
    bring: tuple[str, ...]
    leads: tuple[PreviewLeadOut, ...]


class Health(BaseModel):
    version: str
    regulation: str
    species: int
    has_usage: bool
    usage: dict[str, str]
    valid_until: date | None = None

    roster_regulation: str = ""
    """Con qué regulación se construyó de verdad la BD.

    Normalmente es la misma que `regulation`. Cuando no lo es, es que la
    regulación de `config.toml` todavía no tiene delta publicado y el `pull`
    tiró del anterior (ver `ingest/pull.py`). La página lo enseña: las reglas
    son las nuevas, pero el roster todavía no.
    """

    roster_source: str = ""
    """De dónde salió el roster, si no fue de la cadena de deltas.

    La página lo enseña: es de donde salen hoy las especies nuevas, y quien
    mira tiene derecho a saber con qué lista está jugando.
    """

    expired: bool = False
    """Si la regulacion ya no esta vigente hoy.

    Lo decide el servidor, no la pagina: `expired_on` es el unico sitio
    donde vive esa comparacion (RF-08) y asi no hay dos.
    """


def _config() -> Config:
    return load_config(Path("config.toml"))


def get_app(config: Config | None = None) -> FastAPI:
    """Monta la aplicación. `config` se inyecta en los tests."""
    ajustes = config or _config()
    app = FastAPI(
        title="Champions Coach",
        version=__version__,
        description="Analiza equipos de VGC dobles de Pokémon Champions.",
    )

    try:
        dex = SqliteDex(ajustes.sqlite_path)
    except DatabaseError as exc:  # pragma: no cover - se ve al arrancar
        raise RuntimeError(
            f"{exc}\nGenera la BD con: python -m champions_coach.ingest.pull"
        ) from exc
    stats = MetaStats(ajustes.sqlite_path)
    regulacion = ajustes.active_regulation()

    # Sin `Depends`: la BD y la regulación viven en el cierre.
    #
    # Lo intenté con inyección de dependencias y FastAPI devolvía 422 pidiendo
    # un parámetro `deps` de query. El motivo es `from __future__ import
    # annotations`: las anotaciones son cadenas y FastAPI las resuelve en el
    # espacio de nombres del módulo, donde un alias definido aquí dentro no
    # existe. Con un solo usuario y una sola BD, el cierre sobra y basta.
    #
    # Y todos los endpoints son `async def` por una razon que no se ve desde
    # aqui: asi es como esta misma app corre dentro del navegador.
    #
    # Un endpoint `def` normal lo manda Starlette a un hilo aparte. En el
    # navegador (Pyodide) no hay hilos, y lo unico que sacas es
    # `RuntimeError: can't start new thread`. Siendo `async def` se llaman
    # directamente, y la app entera —rutas, validacion, Pydantic— funciona
    # igual servida por uvicorn que llamada a mano desde la pagina. Eso es
    # lo que evita tener dos implementaciones del mismo calculo.
    #
    # Lo que se paga: cada peticion ocupa el bucle de eventos mientras
    # calcula, en vez de irse a un hilo. Aqui da igual, que es de un usuario
    # (RNF-08) y no hay dos peticiones a la vez estorbandose.

    @app.get("/api/health")
    async def health() -> Health:
        return Health(
            version=__version__,
            regulation=regulacion.id,
            species=dex.count("species"),
            has_usage=stats.available,
            usage=stats.info(),
            valid_until=regulacion.valid_until,
            roster_regulation=dex.roster_regulation(),
            roster_source=dex.roster_source(),
            expired=regulacion.expired_on(date.today()),
        )

    def _rivales(
        nombres: Sequence[str] | None, top: int
    ) -> list[tuple[PokemonSet, Species, float | None]]:
        """Los rivales de una tabla: los que pidas, o los más jugados.

        Cada uno con su set más usado, igual que en todas las comparaciones
        contra el meta. Lo comparten velocidades y daño para que la misma
        lista de nombres dé las mismas filas en las dos pestañas.
        """
        if nombres is None:
            salida: list[tuple[PokemonSet, Species, float | None]] = []
            for fila in stats.top(top) if top else []:
                especie = dex.get_species(fila.species_id)
                if especie is None:
                    # Está en las estadísticas pero no en esta regulación.
                    continue
                salida.append((most_used_set(fila.species_id, stats), especie, fila.usage))
            return salida

        elegidos = []
        for nombre in nombres:
            identificador = dex.resolve_species(nombre)
            especie = dex.get_species(identificador) if identificador else None
            if especie is None:
                raise HTTPException(status_code=404, detail=f"no conozco {nombre!r}")
            entrada = stats.entry(especie.id)
            elegidos.append(
                (
                    most_used_set(especie.id, stats),
                    especie,
                    entrada.usage if entrada else None,
                )
            )
        return elegidos

    def _nombres(idioma: Idioma) -> Nombres:
        """Los cuatro mapas de nombres, para los textos que se leen."""
        return Nombres(
            species=dex.display_names("species", idioma),
            moves=dex.display_names("moves", idioma),
            items=dex.display_names("items", idioma),
            abilities=dex.display_names("abilities", idioma),
        )

    def _analisis(
        equipo: Team, avisos: tuple[str, ...], top: int, idioma: Idioma = POR_DEFECTO
    ) -> Analysis:
        roles = role_report(equipo, dex=dex)
        candidatos = []
        for hueco in roles.missing[:MAX_ROLES_CON_CANDIDATOS]:
            try:
                candidatos.append(find_candidates(dex, stats, hueco, limit=MAX_CANDIDATOS))
            except ValueError:  # pragma: no cover
                continue
        return Analysis(
            regulation=regulacion.id,
            team=equipo,
            warnings=avisos,
            legality=validate_team(
                equipo,
                regulacion,
                dex=dex,
                today=date.today(),
                roster_regulation=dex.roster_regulation(),
                names=_nombres(idioma),
            ),
            types=type_report(equipo, dex),
            roles=roles,
            meta=meta_report(equipo, dex, stats, top=top),
            candidates=tuple(candidatos),
            popularity_names={k.value: v for k, v in POPULARITY_NAMES_ES.items()},
        )

    @app.post("/api/analyze")
    async def analyze(entrada: PasteIn) -> Analysis:
        equipo, avisos = _parse(entrada.paste, regulacion, dex)
        return _analisis(equipo, avisos, entrada.top, entrada.idioma)

    @app.get("/api/dex")
    async def catalogo(idioma: Idioma = POR_DEFECTO) -> DexOut:
        """Lo que el editor carga una vez: todo lo que se puede elegir.

        Si solo se ofrece lo legal, no se puede montar un equipo ilegal. Es
        la misma idea que `find_candidates`, aplicada a la interfaz.

        El sprite se pide con el nombre **inglés** aunque la página vaya en
        español: los ficheros de Showdown se llaman `charizard-megay.png`,
        y con el nombre traducido no habría imagen. Por eso hay dos mapas,
        y por eso los hay en todos los sitios que pintan un sprite.
        """
        usos = {e.species_id: e.usage for e in stats.all_entries()} if stats.available else {}
        nombres_en = dex.display_names("species")
        nombres = dex.display_names("species", idioma)
        habilidades = dex.display_names("abilities", idioma)
        especies = []
        for especie in dex.all_species():
            especies.append(
                SpeciesOut(
                    id=especie.id,
                    name=nombres.get(especie.id, especie.name),
                    sprite=sprite_url(nombres_en.get(especie.id, especie.name)),
                    types=especie.types,
                    types_es=tuple(TYPE_NAMES_ES.get(t, t) for t in especie.types),
                    abilities=especie.abilities,
                    ability_names=tuple(habilidades.get(a, a) for a in especie.abilities),
                    base_stats=especie.base_stats.model_dump(by_alias=True),
                    usage=usos.get(especie.id),
                    required_item=especie.required_item,
                    mega_of=especie.mega_of,
                )
            )
        especies.sort(key=lambda e: (-(e.usage or 0.0), e.name))
        objetos = [
            NamedOut(id=i, name=n)
            for i, n in sorted(dex.display_names("items", idioma).items(), key=lambda kv: kv[1])
        ]
        nombres_nat = dex.display_names("natures", idioma)
        naturalezas = [
            NatureOut(
                id=clave,
                name=nombres_nat.get(clave, clave.capitalize()),
                up=sube,
                down=baja,
            )
            for clave, (sube, baja) in sorted(NATURES.items())
        ]
        return DexOut(
            regulation=regulacion.id,
            move_names=dex.display_names("moves", idioma),
            species=tuple(especies),
            items=tuple(objetos),
            types=tuple(NamedOut(id=t, name=TYPE_NAMES_ES[t]) for t in TYPES),
            categories=tuple(NamedOut(id=c, name=n) for c, n in Move.CATEGORY_NAMES_ES.items()),
            natures=tuple(naturalezas),
            limits={
                "sp_total": regulacion.limits.sp_total_max,
                "sp_stat": regulacion.limits.sp_stat_max,
                "moves": regulacion.limits.moves_max,
                "team": regulacion.limits.team_size_max,
            },
            formula=FormulaOut(
                # Derivadas llamando a las funciones, no copiadas.
                hp_offset=hp_stat(0, 0),
                stat_offset=other_stat(0, 0, 0),
                nature_up=(11, 10),
                nature_down=(9, 10),
            ),
        )

    @app.get("/api/species/{species_id}/options")
    async def opciones(species_id: str, idioma: Idioma = POR_DEFECTO) -> OptionsOut:
        """Lo que esa especie puede llevar, con lo que lleva la gente.

        Lo *puede* lo dice el dex (learnset, habilidades); lo *lleva* lo dicen
        las estadísticas de uso. Son dos cosas distintas y se mandan por
        separado a propósito: ordenar por uso no puede acabar escondiendo una
        opción legal, solo ponerla más abajo.
        """
        resuelto = dex.resolve_species(species_id)
        if resuelto is None:
            raise HTTPException(status_code=404, detail=f"no conozco {species_id!r}")

        tasas = {
            clase: {o.value: o.rate for o in stats.options(resuelto, clase)}
            for clase in ("move", "item", "ability")
        }

        # Los spreads vienen como `Adamant:31/0/15/0/20/0`: para la naturaleza
        # se suman todos los de cada una. No llegan a 1 porque la ingesta tira
        # los spreads por debajo del 0,1 %, así que es un suelo, no el total.
        naturalezas: dict[str, float] = {}
        vistos = 0.0
        for opcion in stats.options(resuelto, "spread"):
            nombre, _, _ = opcion.value.partition(":")
            clave = to_id(nombre)
            if clave in NATURES:
                naturalezas[clave] = naturalezas.get(clave, 0.0) + opcion.rate
                vistos += opcion.rate

        nombres = dex.display_names("moves", idioma)
        aprendidos = []
        for fila in dex.learnset_details(resuelto):
            identificador = str(fila["id"])
            tipo = str(fila["type"])
            categoria = str(fila["category"])
            objetivo = str(fila["target"] or "")
            aprendidos.append(
                MoveOut(
                    id=identificador,
                    name=nombres.get(identificador, str(fila["name"])),
                    type=tipo,
                    type_es=TYPE_NAMES_ES.get(tipo, tipo),
                    category=categoria,
                    category_es=Move.CATEGORY_NAMES_ES.get(categoria, categoria),
                    power=int(fila["power"] or 0),
                    accuracy=fila["accuracy"],
                    pp=fila["pp"],
                    priority=int(fila["priority"] or 0),
                    target=objetivo,
                    target_es=Move.TARGET_NAMES_ES.get(objetivo, objetivo),
                    short_desc=str(fila["short_desc"] or ""),
                    usage=tasas["move"].get(identificador),
                )
            )
        # De más llevado a menos, y por nombre lo que nadie ha usado.
        aprendidos.sort(key=lambda m: (-(m.usage or 0.0), m.name))
        return OptionsOut(
            moves=tuple(aprendidos),
            items=tasas["item"],
            abilities=tasas["ability"],
            natures=naturalezas,
            spreads_seen=vistos,
        )

    @app.get("/api/learners/{movimiento}")
    async def quien_lo_aprende(movimiento: str, idioma: Idioma = POR_DEFECTO) -> LearnersOut:
        """Qué especies aprenden ese movimiento.

        `movimiento` vale como identificador o como nombre escrito, en
        español o en inglés: `fakeout`, `Fake Out` y `Sorpresa` son el
        mismo sitio. Lo resuelve el dex, que es quien tiene las dos
        listas de nombres.
        """
        resuelto = dex.resolve_name("moves", movimiento)
        if resuelto is None:
            raise HTTPException(status_code=404, detail=f"no conozco el movimiento {movimiento!r}")
        nombres = dex.display_names("moves", idioma)
        return LearnersOut(
            move=resuelto,
            move_name=nombres.get(resuelto, resuelto),
            species=dex.learners(resuelto),
        )

    @app.get("/api/species/{species_id}/common-set")
    async def set_comun(species_id: str) -> PokemonSet:
        """El set más jugado de esa especie, para el botón de rellenar.

        Lo calcula `most_used_set`, el mismo que usa `apply_change` cuando el
        consejero sustituye una especie: el botón de la web y lo que te
        propone el agente no pueden decir cosas distintas.

        Si de esa especie no hay estadísticas, devuelve el set vacío. La web
        lo nota porque no trae movimientos.
        """
        resuelto = dex.resolve_species(species_id)
        if resuelto is None:
            raise HTTPException(status_code=404, detail=f"no conozco {species_id!r}")
        return most_used_set(resuelto, stats)

    @app.post("/api/matchup")
    async def cruce(entrada: MatchupIn) -> MatchupOut:
        """Cuánto daño os hacéis este miembro y un rival del meta.

        El set del rival **no lo manda la página**: lo pone `most_used_set`,
        el mismo que usa el consejero. Así el número no depende de lo que
        alguien se imagine que lleva el rival, y además se devuelve entero
        para que se vea con qué se ha calculado.
        """
        rival_id = dex.resolve_species(entrada.rival)
        if rival_id is None:
            raise HTTPException(status_code=404, detail=f"no conozco {entrada.rival!r}")
        mia = dex.get_species(entrada.member.species)
        suya = dex.get_species(rival_id)
        if mia is None or suya is None:
            raise HTTPException(status_code=404, detail="esa especie no está en la regulación")

        del_meta = most_used_set(rival_id, stats)
        set_rival = entrada.rival_set or del_meta
        if entrada.rival_set is not None and entrada.rival_set.species != rival_id:
            raise HTTPException(status_code=422, detail="el set del rival no es de esa especie")
        campo = Campo(
            clima=entrada.field.weather,
            pantalla=entrada.field.screen,
            dobles=entrada.field.doubles,
        )
        textos = {**dex.short_descs("items"), **dex.short_descs("abilities")}
        yo = Combatiente(
            set=entrada.member,
            species=mia,
            etapas=entrada.boosts.etapas(),
            estado=entrada.status,
            inicio_lento=entrada.slow_start,
        )
        el = Combatiente(
            set=set_rival,
            species=suya,
            etapas=entrada.rival_boosts.etapas(),
            estado=entrada.rival_status,
            inicio_lento=entrada.slow_start,
        )

        avisos: list[str] = []

        def golpes(atacante: Combatiente, defensor: Combatiente) -> tuple[HitOut, ...]:
            salida = []
            for move_id in atacante.set.moves:
                movimiento = dex.get_move(move_id)
                if movimiento is None or movimiento.category == "status":
                    continue
                r = calculate(
                    atacante,
                    defensor,
                    movimiento,
                    campo,
                    critico=entrada.field.critical,
                    descripciones=textos,
                )
                avisos.extend(r.unmodelled)
                salida.append(
                    HitOut(
                        move=movimiento.id,
                        move_name=nombres_mov.get(movimiento.id, movimiento.name),
                        type=movimiento.type,
                        type_es=TYPE_NAMES_ES.get(movimiento.type, movimiento.type),
                        category=movimiento.category,
                        min=r.min,
                        max=r.max,
                        min_percent=r.min_percent,
                        max_percent=r.max_percent,
                        summary=r.resumen_ko,
                        applied=r.applied,
                        immune=r.immune,
                    )
                )
            # De lo que más quita a lo que menos: es el orden en que se mira.
            return tuple(sorted(salida, key=lambda h: -h.max))

        nombres_mov = dex.display_names("moves", entrada.idioma)
        etiquetas = {
            **dex.display_names("items", entrada.idioma),
            **dex.display_names("abilities", entrada.idioma),
            **dex.display_names("natures", entrada.idioma),
        }
        resumen = " · ".join(
            etiquetas.get(x, x) for x in (set_rival.item, set_rival.ability, set_rival.nature) if x
        )
        mi_velocidad, mis_mods = final_speed(entrada.member, mia, weather=entrada.field.weather)
        su_velocidad, sus_mods = final_speed(set_rival, suya, weather=entrada.field.weather)
        return MatchupOut(
            rival=rival_id,
            rival_name=dex.display_names("species", entrada.idioma).get(rival_id, suya.name),
            rival_set=set_rival,
            rival_has_stats=bool(del_meta.moves),
            using_meta_set=entrada.rival_set is None,
            rival_summary=resumen,
            outgoing=golpes(yo, el),
            incoming=golpes(el, yo),
            speed=SpeedDuelOut(
                mine=SpeedSideOut(
                    speed=mi_velocidad,
                    base_speed=entrada.member.final_stats(mia)["spe"],
                    applied=mis_mods,
                    caveats=speed_caveats(entrada.member, entrada.field.weather),
                ),
                rival=SpeedSideOut(
                    speed=su_velocidad,
                    base_speed=set_rival.final_stats(suya)["spe"],
                    applied=sus_mods,
                    caveats=speed_caveats(set_rival, entrada.field.weather),
                ),
                faster=(
                    "mine"
                    if mi_velocidad > su_velocidad
                    else "rival"
                    if su_velocidad > mi_velocidad
                    else "tie"
                ),
                difference=abs(mi_velocidad - su_velocidad),
            ),
            unmodelled=tuple(dict.fromkeys(avisos)),
        )

    @app.post("/api/meta-damage")
    async def dano_contra_el_meta(entrada: MetaDamageIn) -> MetaDamageOut:
        """El mismo golpe contra muchos, en la dirección que se pida.

        Son las dos preguntas de verdad al montar un equipo: "¿a cuántos del
        meta los tumbo con esto?" y "¿quién me tumba a mí?". La segunda no
        pide movimiento: se mira **el que más pega de los que ese rival lleva
        de verdad**, que es el que te va a caer.

        Cada rival va con su set más jugado, igual que el cruce de uno contra
        uno.
        """
        mia = dex.get_species(entrada.member.species)
        if mia is None:
            raise HTTPException(status_code=404, detail=f"no conozco {entrada.member.species!r}")

        saliente = entrada.direction == "outgoing"
        movimiento = dex.get_move(entrada.move) if entrada.move else None
        if saliente:
            if movimiento is None:
                raise HTTPException(status_code=404, detail=f"no conozco {entrada.move!r}")
            if movimiento.category == "status":
                raise HTTPException(status_code=422, detail=f"{movimiento.name} no hace daño")

        campo = Campo(
            clima=entrada.field.weather,
            pantalla=entrada.field.screen,
            dobles=entrada.field.doubles,
        )
        textos = {**dex.short_descs("items"), **dex.short_descs("abilities")}
        nombres_en = dex.display_names("species")
        nombres = dex.display_names("species", entrada.idioma)
        nombres_mov = dex.display_names("moves", entrada.idioma)
        yo = Combatiente(
            set=entrada.member,
            species=mia,
            etapas=entrada.boosts.etapas(),
            estado=entrada.status,
            inicio_lento=entrada.slow_start,
        )

        avisos: list[str] = []
        objetivos = []
        for suyo, especie, _uso in _rivales(entrada.rivals, entrada.top):
            el = Combatiente(
                set=suyo,
                species=especie,
                etapas=entrada.rival_boosts.etapas(),
                estado=entrada.rival_status,
                inicio_lento=entrada.slow_start,
            )

            if saliente:
                assert movimiento is not None
                usado, r = (
                    movimiento,
                    calculate(
                        yo,
                        el,
                        movimiento,
                        campo,
                        critico=entrada.field.critical,
                        descripciones=textos,
                    ),
                )
            else:
                mejor = _peor_golpe(el, yo, campo, entrada.field.critical, textos, dex)
                if mejor is None:
                    # No lleva nada que haga daño: no es un cero, es que no
                    # te pega. Se deja fuera en vez de pintar una fila vacía.
                    continue
                usado, r = mejor
            avisos.extend(r.unmodelled)

            nombre = nombres.get(especie.id, especie.name)
            objetivos.append(
                MetaHitOut(
                    species=especie.id,
                    name=nombre,
                    sprite=sprite_url(nombres_en.get(especie.id, especie.name)),
                    move=usado.id,
                    move_name=nombres_mov.get(usado.id, usado.name),
                    move_type=usado.type,
                    move_type_es=TYPE_NAMES_ES.get(usado.type, usado.type),
                    types=especie.types,
                    types_es=tuple(TYPE_NAMES_ES.get(x, x) for x in especie.types),
                    usage=_uso,
                    has_stats=bool(suyo.moves),
                    min=r.min,
                    max=r.max,
                    min_percent=r.min_percent,
                    max_percent=r.max_percent,
                    summary=r.resumen_ko,
                    hits=r.golpes_para_tumbar,
                    ohko_chance=r.probabilidad_ohko,
                    immune=r.immune,
                )
            )
        # Del que peor lo pasa al que mejor; en la que entra, del que más te
        # pega al que menos. En las dos, lo importante arriba.
        objetivos.sort(key=lambda o: -o.max_percent)
        return MetaDamageOut(
            direction=entrada.direction,
            move=movimiento.id if saliente and movimiento else "",
            move_name=nombres_mov.get(movimiento.id, movimiento.name)
            if saliente and movimiento
            else "",
            type=movimiento.type if saliente and movimiento else "",
            type_es=TYPE_NAMES_ES.get(movimiento.type, movimiento.type)
            if saliente and movimiento
            else "",
            category=movimiento.category if saliente and movimiento else "",
            targets=tuple(objetivos),
            unmodelled=tuple(dict.fromkeys(avisos)),
        )

    @app.post("/api/speeds")
    async def velocidades(entrada: SpeedsIn) -> SpeedsOut:
        """Quién mueve antes: tu equipo y el meta en la misma lista (RF-19).

        Los modificadores que se piden son **tuyos** (el Viento Afín es de tu
        lado, la parálisis la sufres tú). Al rival solo se le aplica lo que
        lleva en su set, el Pañuelo, porque de lo demás no sabemos nada.
        """
        nombres_en = dex.display_names("species")
        nombres = dex.display_names("species", entrada.idioma)
        mios = []
        for miembro in entrada.team.members:
            especie = dex.get_species(miembro.species)
            if especie is not None:
                mios.append((miembro, especie))

        tabla = speed_table(
            mios,
            _rivales(entrada.rivals, entrada.top),
            SpeedOptions(
                stage=entrada.stage,
                tailwind=entrada.tailwind,
                paralysed=entrada.paralysed,
                trick_room=entrada.trick_room,
            ),
            names=nombres,
        )
        return SpeedsOut(
            rows=tuple(
                SpeedRowOut(
                    species=linea.species,
                    name=linea.name,
                    sprite=sprite_url(nombres_en.get(linea.species, linea.name)),
                    speed=linea.speed,
                    base_speed=linea.base_speed,
                    mine=linea.mine,
                    applied=linea.applied,
                    caveats=linea.caveats,
                    usage=linea.usage,
                    tied_with=linea.tied_with,
                )
                for linea in tabla
            ),
            trick_room=entrada.trick_room,
        )

    @app.post("/api/team-preview")
    async def team_preview_endpoint(entrada: PreviewIn) -> PreviewOut:
        """Qué cuatro llevar contra ese equipo (RF-21).

        Cuenta golpes y Velocidad, nada más: **no simula el combate**. Sirve
        para descartar lo que claramente no funciona y ver de dónde viene el
        peligro. Por eso se devuelve la rejilla entera y no solo los cuatro:
        el resumen es un resumen de algo que se puede mirar.
        """
        mios = []
        for miembro in entrada.team.members:
            especie = dex.get_species(miembro.species)
            if especie is not None:
                mios.append((miembro, especie))
        if not mios:
            raise HTTPException(status_code=422, detail="tu equipo está vacío")

        suyos = []
        for nombre in entrada.rivals:
            identificador = dex.resolve_species(nombre)
            especie = dex.get_species(identificador) if identificador else None
            if especie is None:
                raise HTTPException(status_code=404, detail=f"no conozco {nombre!r}")
            suyos.append((most_used_set(especie.id, stats), especie))

        informe = team_preview(
            mios,
            suyos,
            dex,
            Campo(
                clima=entrada.field.weather,
                pantalla=entrada.field.screen,
                dobles=entrada.field.doubles,
            ),
            bring=entrada.bring,
        )

        nombres_en = dex.display_names("species")
        nombres = dex.display_names("species", entrada.idioma)
        nombres_mov = dex.display_names("moves", entrada.idioma)

        def golpe(g: Golpe | None) -> PreviewHitOut | None:
            if g is None:
                return None
            return PreviewHitOut(
                move_name=nombres_mov.get(g.move, g.move_name),
                move_type=g.move_type,
                move_type_es=TYPE_NAMES_ES.get(g.move_type, g.move_type),
                percent=g.percent,
                hits=g.hits,
            )

        por_id = {especie.id: especie for _, especie in mios}
        return PreviewOut(
            mine=tuple(
                PreviewSlotOut(
                    species=p.species,
                    name=nombres.get(p.species, por_id[p.species].name),
                    sprite=sprite_url(nombres_en.get(p.species, por_id[p.species].name)),
                    wins=p.wins,
                    losses=p.losses,
                    evens=p.evens,
                    score=p.score,
                    bring=p.species in informe.bring,
                )
                for p in informe.ranking
            ),
            theirs=tuple(
                SpeciesOut(
                    id=especie.id,
                    name=nombres.get(especie.id, especie.name),
                    sprite=sprite_url(nombres_en.get(especie.id, especie.name)),
                    types=especie.types,
                    types_es=tuple(TYPE_NAMES_ES.get(x, x) for x in especie.types),
                    abilities=especie.abilities,
                    base_stats=especie.base_stats.model_dump(by_alias=True),
                    usage=(lambda e: e.usage if e else None)(stats.entry(especie.id)),
                )
                for _, especie in suyos
            ),
            pairs=tuple(
                PreviewPairOut(
                    mine=c.mine,
                    theirs=c.theirs,
                    verdict=c.verdict,
                    outgoing=golpe(c.outgoing),
                    incoming=golpe(c.incoming),
                    my_speed=c.my_speed,
                    their_speed=c.their_speed,
                )
                for c in informe.pairs
            ),
            bring=informe.bring,
            leads=tuple(
                PreviewLeadOut(
                    pair=a.pair,
                    covered=a.covered,
                    threats=a.threats,
                    faster=a.faster,
                    outsped=a.outsped,
                    danger=a.danger,
                    score=a.score,
                )
                for a in informe.leads
            ),
        )

    @app.post("/api/analyze-team")
    async def analizar_equipo(entrada: TeamIn) -> Analysis:
        """Analiza un equipo que viene del editor, sin pasar por el paste."""
        return _analisis(entrada.team, (), entrada.top, entrada.idioma)

    @app.post("/api/team-guide")
    async def guia_del_equipo(entrada: TeamIn) -> GuideOut:
        """Cómo se usa este equipo: cada uno por separado y de dos en dos.

        Los otros informes miran el equipo entero; este mira parejas, que es
        como se juega. No es un plan de partida: no sabe de secuencias ni de
        lo que vaya a hacer el rival.
        """
        roles = role_report(entrada.team, dex=dex)
        tipos = type_report(entrada.team, dex)
        informe = synergy_report(entrada.team, dex, stats, roles=roles)

        nombres_en = dex.display_names("species")
        nombres = dex.display_names("species", entrada.idioma)

        def nombre(species: str) -> str:
            return nombres.get(species, species)

        def sprite(species: str) -> str:
            """El sprite va con el nombre inglés; ver `catalogo`."""
            return sprite_url(nombres_en.get(species, species))

        def tipos_de(species: str) -> tuple[str, ...]:
            especie = dex.get_species(species)
            return especie.types if especie else ()

        en_espanol = {c.role: c.name_es for c in roles.coverage}

        return GuideOut(
            members=tuple(
                GuideMemberOut(
                    member=m.member,
                    species=m.species,
                    name=nombre(m.species),
                    sprite=sprite(m.species),
                    types=tipos_de(m.species),
                    roles_es=m.roles_es,
                    speed=m.speed,
                    switch_into=m.switch_into,
                    immune_to=m.immune_to,
                    weak_to=m.weak_to,
                    quad_to=m.quad_to,
                    threatens=m.threatens,
                )
                for m in informe.members
            ),
            pairs=tuple(
                GuidePairOut(
                    a=p.a,
                    b=p.b,
                    name_a=nombre(p.species_a),
                    name_b=nombre(p.species_b),
                    sprite_a=sprite(p.species_a),
                    sprite_b=sprite(p.species_b),
                    a_covers_b=p.a_covers_b,
                    b_covers_a=p.b_covers_a,
                    shared=p.shared,
                    shared_quad=p.shared_quad,
                    together=p.together,
                    speed_a=p.speed_a,
                    speed_b=p.speed_b,
                    score=p.score,
                )
                for p in informe.pairs
            ),
            core=informe.core,
            speed_order=informe.speed_order,
            missing_roles=tuple(en_espanol.get(r, r) for r in roles.missing),
            uncovered=tipos.uncovered,
            # Solo los avisos de la guía. Los del informe de roles hablan del
            # etiquetado de stats ("rápido", "duro"), que aquí no se enseña:
            # avisar de algo que no está en pantalla confunde más que ayuda.
            unchecked=informe.unchecked,
        )

    @app.post("/api/export")
    async def exportar(entrada: TeamIn) -> dict[str, str]:
        """El paste del equipo, con nombres para mostrar.

        Lo hace el servidor y no el navegador para no tener dos sitios
        generando pastes: con identificadores, VGC Multi Calc no importa nada
        (RF-02), y esa lección no va a vivir duplicada en JavaScript.
        """
        nombres = ExportNames(
            species=dex.display_names("species"),
            moves=dex.display_names("moves"),
            items=dex.display_names("items"),
            abilities=dex.display_names("abilities"),
        )
        return {"paste": export_team(entrada.team, names=nombres)}

    @app.post("/api/check-change")
    async def probar_cambio(entrada: ChangeIn) -> ChangeReport:
        equipo, _ = _parse(entrada.paste, regulacion, dex)
        try:
            return check_change(
                equipo,
                entrada.change,
                dex,
                stats,
                regulacion,
                top=entrada.top,
                today=date.today(),
                names=_nombres(entrada.idioma),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Esto se sirve a uno mismo en local, así que no se cachea nada: el
    # navegador se quedaba con el HTML y el JS de antes y la página parecía
    # rota (faltaban movimientos, faltaba un script) sin que nada fallara.
    SIN_CACHE = {"Cache-Control": "no-store"}

    @app.get("/")
    def inicio() -> FileResponse:  # pragma: no cover - sirve un fichero
        return FileResponse(ESTATICOS / "index.html", headers=SIN_CACHE)

    @app.get("/sw.js")
    def service_worker() -> FileResponse:  # pragma: no cover - sirve un fichero
        """El service worker, servido desde la raiz.

        Tiene que salir de `/` y no de `/static/`: un service worker solo
        manda sobre su propio directorio hacia abajo, asi que desde
        `/static/` no vería la página.

        Es el único fichero que lleva `no-cache` en vez de `no-store`. Hace
        lo mismo que queríamos —se revalida siempre, nunca se sirve uno
        viejo— pero el navegador sí puede guardarlo, que es lo que necesita
        para registrarlo. Chrome, además, se salta la caché HTTP al buscar
        versiones nuevas del script, así que la cabecera casi ni pinta.
        """
        return FileResponse(
            ESTATICOS / "sw.js",
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    if ESTATICOS.is_dir():

        class EstaticosSinCache(StaticFiles):
            def file_response(self, *args: Any, **kwargs: Any) -> Any:
                respuesta = super().file_response(*args, **kwargs)
                respuesta.headers.update(SIN_CACHE)
                return respuesta

        app.mount("/static", EstaticosSinCache(directory=ESTATICOS), name="static")

    app.state.dex = dex
    app.state.stats = stats
    return app


def _parse(paste: str, regulacion: Regulation, dex: SqliteDex) -> tuple[Team, tuple[str, ...]]:
    """Un paste que no se entiende es un 422 con la línea, no un 500."""
    try:
        resultado = parse_team(paste, regulation=regulacion.id, dex=dex)
    except PasteError as exc:
        detalle: dict[str, Any] = {"mensaje": exc.message, "linea": exc.line_number}
        raise HTTPException(status_code=422, detail=detalle) from exc
    return resultado.team, resultado.warnings


def _peor_golpe(
    atacante: Combatiente,
    defensor: Combatiente,
    campo: Campo,
    critico: bool,
    textos: dict[str, str],
    dex: SqliteDex,
) -> tuple[Move, DamageResult] | None:
    """El movimiento del atacante que más daño te hace, y su resultado.

    Solo se miran **los que lleva de verdad** en su set más jugado, no todo
    lo que podría aprender: lo segundo contestaría a una pregunta que nadie
    tiene ("¿y si llevara esto?") y pintaría un meta más aterrador que el
    real.
    """
    mejor: tuple[Move, DamageResult] | None = None
    for move_id in atacante.set.moves:
        movimiento = dex.get_move(move_id)
        if movimiento is None or movimiento.category == "status":
            continue
        r = calculate(atacante, defensor, movimiento, campo, critico=critico, descripciones=textos)
        if mejor is None or r.max > mejor[1].max:
            mejor = (movimiento, r)
    return mejor


def create_app() -> FastAPI:
    """Fábrica para uvicorn."""
    return get_app()
