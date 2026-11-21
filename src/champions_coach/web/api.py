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
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from champions_coach import __version__
from champions_coach.advisor import POPULARITY_NAMES_ES, CandidateList, find_candidates
from champions_coach.change import Change, ChangeReport, check_change, most_used_set
from champions_coach.config import Config, load_config
from champions_coach.damage import Campo, Combatiente, calculate
from champions_coach.db import DatabaseError, SqliteDex
from champions_coach.ids import to_id
from champions_coach.legality import LegalityReport, validate_team
from champions_coach.meta import MetaStats
from champions_coach.models import Move, PokemonSet, Team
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


class FieldIn(BaseModel):
    """Las condiciones de la mesa, tal y como las marca la página."""

    model_config = ConfigDict(frozen=True)

    weather: Literal["none", "sun", "rain", "sand", "snow"] = "none"
    screen: Literal["none", "reflect", "lightscreen", "auroraveil"] = "none"
    """La pantalla es la del que recibe el golpe, sea quien sea."""

    doubles: bool = True
    critical: bool = False


class MatchupIn(BaseModel):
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


class MetaDamageIn(BaseModel):
    """Un ataque concreto contra lo que más se juega."""

    member: PokemonSet
    move: str
    field: FieldIn = FieldIn()
    top: int = Field(default=12, ge=1, le=300)
    """Cuántos del meta mirar. El tope da para todos los que tienen partidas
    (287 en M-C), porque el coste es lineal y pequeño: son consultas a una
    SQLite local y aritmética entera, no una llamada por Pokémon a ningún
    sitio."""


class MetaHitOut(BaseModel):
    """Lo que ese ataque le hace a un Pokémon del meta."""

    model_config = ConfigDict(frozen=True)

    species: str
    name: str
    sprite: str
    types: tuple[str, ...]
    types_es: tuple[str, ...]
    usage: float | None
    has_stats: bool
    min: int
    max: int
    min_percent: float
    max_percent: float
    summary: str
    immune: bool


class MetaDamageOut(BaseModel):
    """El mismo golpe contra varios a la vez, para comparar de un vistazo."""

    model_config = ConfigDict(frozen=True)

    move: str
    move_name: str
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
    unmodelled: tuple[str, ...]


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

    @app.get("/api/species/{species_id}/common-set")
    def set_comun(species_id: str) -> PokemonSet:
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
    def cruce(entrada: MatchupIn) -> MatchupOut:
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
        yo = Combatiente(set=entrada.member, species=mia)
        el = Combatiente(set=set_rival, species=suya)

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

        nombres_mov = dex.display_names("moves")
        etiquetas = {
            **dex.display_names("items"),
            **dex.display_names("abilities"),
            **{clave: clave.capitalize() for clave in NATURES},
        }
        resumen = " · ".join(
            etiquetas.get(x, x) for x in (set_rival.item, set_rival.ability, set_rival.nature) if x
        )
        return MatchupOut(
            rival=rival_id,
            rival_name=dex.display_names("species").get(rival_id, suya.name),
            rival_set=set_rival,
            rival_has_stats=bool(del_meta.moves),
            using_meta_set=entrada.rival_set is None,
            rival_summary=resumen,
            outgoing=golpes(yo, el),
            incoming=golpes(el, yo),
            unmodelled=tuple(dict.fromkeys(avisos)),
        )

    @app.post("/api/meta-damage")
    def dano_contra_el_meta(entrada: MetaDamageIn) -> MetaDamageOut:
        """Un ataque concreto contra los que más se juegan, de golpe.

        Es la pregunta de verdad al montar un equipo: no "cuánto le hago a
        este", sino "a cuántos del meta los tumbo con esto". Cada rival va
        con su set más jugado, igual que en el cruce de uno contra uno.
        """
        mia = dex.get_species(entrada.member.species)
        movimiento = dex.get_move(entrada.move)
        if mia is None:
            raise HTTPException(status_code=404, detail=f"no conozco {entrada.member.species!r}")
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
        nombres = dex.display_names("species")
        yo = Combatiente(set=entrada.member, species=mia)

        avisos: list[str] = []
        objetivos = []
        for entrada_meta in stats.top(entrada.top):
            especie = dex.get_species(entrada_meta.species_id)
            if especie is None:
                # Está en las estadísticas pero no en esta regulación.
                continue
            suyo = most_used_set(entrada_meta.species_id, stats)
            r = calculate(
                yo,
                Combatiente(set=suyo, species=especie),
                movimiento,
                campo,
                critico=entrada.field.critical,
                descripciones=textos,
            )
            avisos.extend(r.unmodelled)
            nombre = nombres.get(especie.id, especie.name)
            objetivos.append(
                MetaHitOut(
                    species=especie.id,
                    name=nombre,
                    sprite=sprite_url(nombre),
                    types=especie.types,
                    types_es=tuple(TYPE_NAMES_ES.get(x, x) for x in especie.types),
                    usage=entrada_meta.usage,
                    has_stats=bool(suyo.moves),
                    min=r.min,
                    max=r.max,
                    min_percent=r.min_percent,
                    max_percent=r.max_percent,
                    summary=r.resumen_ko,
                    immune=r.immune,
                )
            )
        # Del que peor lo pasa al que mejor: así se ve de un vistazo a quién
        # tumbas y quién se te queda.
        objetivos.sort(key=lambda o: -o.max_percent)
        return MetaDamageOut(
            move=movimiento.id,
            move_name=dex.display_names("moves").get(movimiento.id, movimiento.name),
            type=movimiento.type,
            type_es=TYPE_NAMES_ES.get(movimiento.type, movimiento.type),
            category=movimiento.category,
            targets=tuple(objetivos),
            unmodelled=tuple(dict.fromkeys(avisos)),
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
