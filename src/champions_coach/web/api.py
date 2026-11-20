"""La API. RF-23.

Devuelve los informes **tal cual**, como modelos Pydantic serializados: los
mismos objetos que usa la CLI y que recibe el LLM. La página no recalcula
nada, solo los pinta.

Que los informes ya fueran modelos tipados es lo que hace esto corto. Si
hubieran sido texto, habría que parsearlos aquí.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from champions_coach import __version__
from champions_coach.advisor import POPULARITY_NAMES_ES, CandidateList, find_candidates
from champions_coach.change import Change, ChangeReport, check_change
from champions_coach.config import Config, load_config
from champions_coach.db import DatabaseError, SqliteDex
from champions_coach.ids import to_id
from champions_coach.legality import LegalityReport, validate_team
from champions_coach.meta import MetaStats
from champions_coach.models import Move, Team
from champions_coach.natures import NATURES
from champions_coach.paste import ExportNames, PasteError, export_team, parse_team
from champions_coach.regulation import Regulation
from champions_coach.reports.meta import MetaReport, meta_report
from champions_coach.reports.roles import RoleReport, role_report
from champions_coach.reports.types import TypeReport, type_report
from champions_coach.session import MAX_CANDIDATOS, MAX_ROLES_CON_CANDIDATOS
from champions_coach.sp import hp_stat, other_stat
from champions_coach.sprites import sprite_url
from champions_coach.typechart import TYPE_NAMES_ES, TYPES

ESTATICOS = Path(__file__).parent / "static"


class PasteIn(BaseModel):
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
    limits: dict[str, int]
    formula: FormulaOut


class TeamIn(BaseModel):
    """Un equipo ya montado en el editor, sin pasar por el paste."""

    team: Team
    top: int = Field(default=15, ge=1, le=50)


class Health(BaseModel):
    version: str
    regulation: str
    species: int
    has_usage: bool
    usage: dict[str, str]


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

    @app.get("/api/health")
    def health() -> Health:
        return Health(
            version=__version__,
            regulation=regulacion.id,
            species=dex.count("species"),
            has_usage=stats.available,
            usage=stats.info(),
        )

    def _analisis(equipo: Team, avisos: tuple[str, ...], top: int) -> Analysis:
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
            legality=validate_team(equipo, regulacion, dex=dex, today=date.today()),
            types=type_report(equipo, dex),
            roles=roles,
            meta=meta_report(equipo, dex, stats, top=top),
            candidates=tuple(candidatos),
            popularity_names={k.value: v for k, v in POPULARITY_NAMES_ES.items()},
        )

    @app.post("/api/analyze")
    def analyze(entrada: PasteIn) -> Analysis:
        equipo, avisos = _parse(entrada.paste, regulacion)
        return _analisis(equipo, avisos, entrada.top)

    @app.get("/api/dex")
    def catalogo() -> DexOut:
        """Lo que el editor carga una vez: todo lo que se puede elegir.

        Si solo se ofrece lo legal, no se puede montar un equipo ilegal. Es
        la misma idea que `find_candidates`, aplicada a la interfaz.
        """
        usos = {e.species_id: e.usage for e in stats.all_entries()} if stats.available else {}
        nombres = dex.display_names("species")
        habilidades = dex.display_names("abilities")
        especies = []
        for especie in dex.all_species():
            especies.append(
                SpeciesOut(
                    id=especie.id,
                    name=nombres.get(especie.id, especie.name),
                    sprite=sprite_url(nombres.get(especie.id, especie.name)),
                    types=especie.types,
                    types_es=tuple(TYPE_NAMES_ES.get(t, t) for t in especie.types),
                    abilities=especie.abilities,
                    ability_names=tuple(habilidades.get(a, a) for a in especie.abilities),
                    base_stats=especie.base_stats.model_dump(by_alias=True),
                    usage=usos.get(especie.id),
                )
            )
        especies.sort(key=lambda e: (-(e.usage or 0.0), e.name))
        objetos = [
            NamedOut(id=i, name=n)
            for i, n in sorted(dex.display_names("items").items(), key=lambda kv: kv[1])
        ]
        naturalezas = [
            NatureOut(id=clave, name=clave.capitalize(), up=sube, down=baja)
            for clave, (sube, baja) in sorted(NATURES.items())
        ]
        return DexOut(
            regulation=regulacion.id,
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
    def opciones(species_id: str) -> OptionsOut:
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

        nombres = dex.display_names("moves")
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

    @app.post("/api/analyze-team")
    def analizar_equipo(entrada: TeamIn) -> Analysis:
        """Analiza un equipo que viene del editor, sin pasar por el paste."""
        return _analisis(entrada.team, (), entrada.top)

    @app.post("/api/export")
    def exportar(entrada: TeamIn) -> dict[str, str]:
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
    def probar_cambio(entrada: ChangeIn) -> ChangeReport:
        equipo, _ = _parse(entrada.paste, regulacion)
        try:
            return check_change(
                equipo,
                entrada.change,
                dex,
                stats,
                regulacion,
                top=entrada.top,
                today=date.today(),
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


def _parse(paste: str, regulacion: Regulation) -> tuple[Team, tuple[str, ...]]:
    """Un paste que no se entiende es un 422 con la línea, no un 500."""
    try:
        resultado = parse_team(paste, regulation=regulacion.id)
    except PasteError as exc:
        detalle: dict[str, Any] = {"mensaje": exc.message, "linea": exc.line_number}
        raise HTTPException(status_code=422, detail=detalle) from exc
    return resultado.team, resultado.warnings


def create_app() -> FastAPI:
    """Fábrica para uvicorn."""
    return get_app()
